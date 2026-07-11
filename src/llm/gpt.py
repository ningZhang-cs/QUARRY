import json
import math
import datetime
import typing as t
import openai
import time
import os
import openai.error
from datetime import datetime
import traceback
from concurrent.futures import ThreadPoolExecutor, as_completed

from src.llm.model_names import is_deepseek_model, is_openrouter_model
from src.config import CONFIG
from src.utils import get_logger
from src.llm.types import (
    ChatMessage,
    AssistantMessage,
    OPENAI_MAX_TOKENS,
    OpenaiChatPromptConfig,
    OpenaiToolConfig,
    OpenaiToolCall,
)
from src.llm.utils import fix_llm_json_errors, estimate_num_tokens
from src.llm.usage import Usage

LOGGER = get_logger("llm.gpt")
TIMEOUT_SEC = int(os.environ.get("LLM_TIMEOUT_SEC", os.environ.get("OPENAI_TIMEOUT_SEC", "90")))
NON_RETRIABLE_STATUS_CODES = {400, 401, 403, 404}


def _is_per_example_timeout(exc: BaseException) -> bool:
    seen: set[int] = set()
    current: t.Optional[BaseException] = exc
    while current is not None and id(current) not in seen:
        seen.add(id(current))
        if isinstance(current, TimeoutError) and current.__class__.__name__ == "PerExampleTimeoutError":
            return True
        current = t.cast(
            t.Optional[BaseException],
            getattr(current, "__cause__", None) or getattr(current, "__context__", None),
        )
    return False


def _extract_error_status_code(error: BaseException) -> t.Optional[int]:
    for attr in ("http_status", "status_code", "status"):
        value = getattr(error, attr, None)
        if isinstance(value, int):
            return value
        if isinstance(value, str) and value.isdigit():
            return int(value)

    lowered = f"{error}\n{repr(error)}".lower()
    for marker in ("error_code=", "response_code=", "status code ", "status code:", "http "):
        idx = lowered.find(marker)
        if idx == -1:
            continue
        tail = lowered[idx + len(marker):]
        digits = "".join(ch for ch in tail[:5] if ch.isdigit())
        if len(digits) >= 3:
            return int(digits[:3])
    return None


def _is_non_retriable_openai_error(error: BaseException) -> bool:
    status_code = _extract_error_status_code(error)
    if status_code in NON_RETRIABLE_STATUS_CODES:
        return True

    lowered = f"{error}\n{repr(error)}".lower()
    return any(
        phrase in lowered
        for phrase in [
            "not available in your region",
            "invalid api key",
            "incorrect api key",
            "authentication",
            "permission",
            "forbidden",
        ]
    )


SUPPORTS_N_PARAMETER = os.environ.get("OPENAI_API_SUPPORTS_N", "true").lower() == "true"
MAX_CONCURRENT_WORKERS = int(os.environ.get("OPENAI_MAX_WORKERS", "8"))
SINGLE_REQUEST_RETRIES = int(os.environ.get("OPENAI_SINGLE_REQUEST_RETRIES", "2"))


OPENAI_API_MAX_N = int(os.environ.get("OPENAI_API_MAX_N", "16"))


def _validated_response_choices(response: t.Any) -> list[t.Any]:

    choices = None
    try:
        choices = response.choices
    except (AttributeError, KeyError):
        if isinstance(response, dict):
            choices = response.get("choices")

    if choices:
        return list(choices)

    error = response.get("error") if isinstance(response, dict) else None
    if isinstance(error, dict):
        code = error.get("code") or error.get("status") or "unknown"
        message = str(error.get("message") or "missing choices")[:300]
        raise RuntimeError(f"completion response missing choices ({code}): {message}")
    raise RuntimeError("completion response missing choices")


def _load_model_max_n_overrides() -> dict[str, int]:
    raw = os.environ.get("OPENAI_MODEL_MAX_N_JSON") or os.environ.get("OPENAI_MODEL_MAX_N")
    if not raw:
        return {}
    try:
        data = json.loads(raw)
        if not isinstance(data, dict):
            return {}
        out: dict[str, int] = {}
        for k, v in data.items():
            try:
                out[str(k)] = int(v)
            except Exception:
                continue
        return out
    except Exception:
        return {}


_MODEL_MAX_N_OVERRIDES: dict[str, int] = _load_model_max_n_overrides()


_DEFAULT_MODEL_MAX_N: dict[str, int] = {

    "deepseek-v3-2-251201": 5,


    "z-ai/glm-5.2": 1,


    "openai/gpt-5.6-luna": 1,


    "deepseek/deepseek-v4-pro": 1,
    "deepseek/deepseek-v4-flash": 1,
}


def _get_api_max_n(model: str) -> int:
    if model in _MODEL_MAX_N_OVERRIDES:
        return max(1, int(_MODEL_MAX_N_OVERRIDES[model]))
    if model in _DEFAULT_MODEL_MAX_N:
        return max(1, int(_DEFAULT_MODEL_MAX_N[model]))
    return max(1, int(OPENAI_API_MAX_N))


def _openrouter_reasoning_max_tokens() -> int:
    raw = os.environ.get("OPENROUTER_REASONING_MAX_TOKENS", "1024")
    try:
        return max(1, int(raw))
    except Exception:
        return 1024


def _is_openrouter_anthropic_model(model: str) -> bool:
    return is_openrouter_model(model) and model.startswith("anthropic/")


def _openrouter_reasoning_extra_kwargs(model: str) -> dict[str, t.Any]:

    if not is_openrouter_model(model):
        return {}

    raw = os.environ.get("OPENROUTER_REASONING")
    if raw is None:
        return {}

    raw_s = str(raw).strip()
    if raw_s == "":
        return {}

    low = raw_s.lower()
    is_anthropic_openrouter = _is_openrouter_anthropic_model(model)

    if low in {"0", "false", "no", "off", "disable", "disabled", "none"}:
        if is_anthropic_openrouter:
            return {"reasoning": {"enabled": False}}
        return {"reasoning": {"effort": "none"}}

    effort_levels = {"xhigh", "high", "medium", "low", "minimal"}
    if low in effort_levels:
        if is_anthropic_openrouter:
            return {"reasoning": {"enabled": True, "max_tokens": _openrouter_reasoning_max_tokens()}}
        return {"reasoning": {"effort": low}}

    if low in {"1", "true", "yes", "on", "enable", "enabled"}:
        if is_anthropic_openrouter:
            return {"reasoning": {"enabled": True, "max_tokens": _openrouter_reasoning_max_tokens()}}
        return {"reasoning": {"enabled": True}}

    try:
        parsed = json.loads(raw_s)
    except Exception:
        if is_anthropic_openrouter:
            return {"reasoning": {"enabled": True, "max_tokens": _openrouter_reasoning_max_tokens()}}
        return {"reasoning": {"enabled": True}}

    if isinstance(parsed, bool):
        if parsed is False:
            if is_anthropic_openrouter:
                return {"reasoning": {"enabled": False}}
            return {"reasoning": {"effort": "none"}}
        if is_anthropic_openrouter:
            return {"reasoning": {"enabled": True, "max_tokens": _openrouter_reasoning_max_tokens()}}
        return {"reasoning": {"enabled": True}}

    if isinstance(parsed, dict):
        if is_anthropic_openrouter:
            parsed = dict(parsed)
            if parsed.get("enabled") is True and "max_tokens" not in parsed:
                parsed["max_tokens"] = _openrouter_reasoning_max_tokens()
            return {"reasoning": parsed}

        effort = parsed.get("effort")
        if isinstance(effort, str) and effort.strip().lower() == "none":
            return {"reasoning": {"effort": "none"}}

        enabled = parsed.get("enabled")
        if enabled is False and "effort" not in parsed:
            return {"reasoning": {"effort": "none"}}

        return {"reasoning": parsed}

    return {}


def _openrouter_create_kwargs(config: OpenaiChatPromptConfig) -> dict[str, t.Any]:
    create_kwargs = dict(config.__dict__)
    if is_openrouter_model(config.model):
        raw_max_tokens = os.environ.get("OPENROUTER_MAX_TOKENS") or os.environ.get("LLM_MAX_TOKENS")
        if raw_max_tokens:
            try:
                create_kwargs["max_tokens"] = max(1, int(raw_max_tokens))
            except Exception:
                LOGGER.warning(f"Ignoring invalid OPENROUTER_MAX_TOKENS/LLM_MAX_TOKENS={raw_max_tokens!r}")
        create_kwargs.update(_openrouter_reasoning_extra_kwargs(config.model))
        raw_provider = os.environ.get("OPENROUTER_PROVIDER_JSON")
        if raw_provider:
            try:
                provider = json.loads(raw_provider)
                if isinstance(provider, dict):
                    create_kwargs["provider"] = provider
                else:
                    LOGGER.warning("Ignoring non-object OPENROUTER_PROVIDER_JSON")
            except Exception:
                LOGGER.warning("Ignoring invalid OPENROUTER_PROVIDER_JSON")
        if config.model.startswith("openai/gpt-5.6-"):
            create_kwargs.pop("n", None)
            create_kwargs.pop("temperature", None)
            create_kwargs.pop("top_p", None)
    return create_kwargs


def _message_field(message: t.Any, key: str) -> t.Any:
    try:
        if isinstance(message, dict):
            return message.get(key)
        if hasattr(message, "get"):
            return message.get(key)
    except Exception:
        pass
    return getattr(message, key, None)


def _message_content_with_structured_reasoning_fallback(
    message: t.Any,
) -> t.Tuple[str, bool]:


    content = str(_message_field(message, "content") or "")
    if content.strip():
        return content, False

    reasoning = _message_field(message, "reasoning")
    if not isinstance(reasoning, str) or "[TARGET]" not in reasoning:
        return content, False

    lemma_start = reasoning.find("[LEMMA]")
    target_start = reasoning.find("[TARGET]")
    starts = [idx for idx in (lemma_start, target_start) if idx >= 0]
    if not starts:
        return content, False

    recovered = reasoning[min(starts) :].strip()
    if "[END]" not in recovered:
        return content, False
    return recovered, True


def _chat_single(
    messages: t.List[ChatMessage],
    config: OpenaiChatPromptConfig,
) -> t.Tuple[AssistantMessage, Usage]:

    setup_endpoints(config)


    single_config = OpenaiChatPromptConfig(
        model=config.model,
        n=1,
        max_tokens=config.max_tokens,
        temperature=config.temperature,
        top_p=config.top_p,
    )

    num_tokens = estimate_num_tokens(messages, config.model)
    max_tokens = OPENAI_MAX_TOKENS[config.model]

    start_time = datetime.now()

    create_kwargs = _openrouter_create_kwargs(single_config)

    response: t.Any = None
    choices: list[t.Any] = []
    for retry_idx in range(SINGLE_REQUEST_RETRIES + 1):
        try:
            response = openai.ChatCompletion.create(
                messages=[message.openai_dict() for message in messages],
                timeout=TIMEOUT_SEC,
                **create_kwargs,
            )
            choices = _validated_response_choices(response)
            break
        except Exception as error:
            if _is_per_example_timeout(error):
                raise
            if (
                retry_idx >= SINGLE_REQUEST_RETRIES
                or _is_non_retriable_openai_error(error)
            ):
                raise
            backoff_seconds = 2**retry_idx
            LOGGER.warning(
                "Transient completion response; retrying single rollout",
                extra={
                    "model": single_config.model,
                    "retry": retry_idx + 1,
                    "max_retries": SINGLE_REQUEST_RETRIES,
                    "backoff_seconds": backoff_seconds,
                    "status_code": _extract_error_status_code(error),
                    "error": str(error)[:300],
                },
            )
            time.sleep(backoff_seconds)
    end_time = datetime.now()

    msg0 = choices[0].message
    reasoning_details = None
    try:
        if hasattr(msg0, "reasoning_details"):
            reasoning_details = msg0.reasoning_details
        elif isinstance(msg0, dict) and "reasoning_details" in msg0:
            reasoning_details = msg0.get("reasoning_details")
    except Exception:
        reasoning_details = None

    content0, recovered_from_reasoning = (
        _message_content_with_structured_reasoning_fallback(msg0)
    )
    if recovered_from_reasoning:
        LOGGER.warning(
            "Recovered structured Coq blocks from reasoning because assistant content was empty",
            extra={"model": single_config.model},
        )
    if content0.strip() == "":
        try:
            choice0 = response.choices[0]
            finish_reason = None
            try:
                finish_reason = choice0.get("finish_reason") if hasattr(choice0, "get") else getattr(choice0, "finish_reason", None)
            except Exception:
                finish_reason = getattr(choice0, "finish_reason", None)

            msg_keys = None
            if isinstance(msg0, dict):
                msg_keys = list(msg0.keys())
            else:
                try:
                    msg_keys = list(msg0.to_dict_recursive().keys())
                except Exception:
                    msg_keys = None

            extra = {
                "model": single_config.model,
                "finish_reason": finish_reason,
                "max_tokens": int(
                    create_kwargs.get(
                        "max_tokens", getattr(single_config, "max_tokens", 0)
                    )
                ),
                "temperature": float(getattr(single_config, "temperature", 0.0)),
                "top_p": float(getattr(single_config, "top_p", 1.0)),
                "msg_keys": msg_keys,
                "has_reasoning_details": bool(reasoning_details),
                "has_refusal": bool(getattr(msg0, "refusal", None) if not isinstance(msg0, dict) else msg0.get("refusal")),
                "has_tool_calls": bool(getattr(msg0, "tool_calls", None) if not isinstance(msg0, dict) else msg0.get("tool_calls")),
                "has_function_call": bool(getattr(msg0, "function_call", None) if not isinstance(msg0, dict) else msg0.get("function_call")),
            }
            LOGGER.warning("Empty assistant content from chat_single()", extra=extra)
        except Exception:
            pass

    assistant_message = AssistantMessage(
        content=content0,
        reasoning_details=reasoning_details,
    )
    usage = Usage.from_openai_response(
        name="chat_single",
        config=single_config,
        response=response,
        start_time=start_time,
        end_time=end_time,
    )

    return assistant_message, usage


def setup_endpoints(config: OpenaiChatPromptConfig):
    if is_deepseek_model(config.model):
        openai.api_base = CONFIG.DEEPSEEK_BASE_URL
        openai.organization = ""
        openai.api_key = CONFIG.DEEPSEEK_API_KEY
    elif is_openrouter_model(config.model):
        if not CONFIG.OPENROUTER_API_KEY or CONFIG.OPENROUTER_API_KEY == "dummy":
            raise Exception(
                "Using an OpenRouter model requires OPENROUTER_API_KEY (env) to be set."
            )
        openai.api_base = CONFIG.OPENROUTER_BASE_URL
        openai.organization = ""
        openai.api_key = CONFIG.OPENROUTER_API_KEY
    else:
        openai.api_base = "https://api.openai.com/v1"
        openai.organization = CONFIG.OPENAI_ORG
        openai.api_key = CONFIG.OPENAI_SECRET


def chat(
    messages: t.List[ChatMessage],
    config: OpenaiChatPromptConfig,
) -> t.Tuple[t.List[AssistantMessage], Usage]:

    setup_endpoints(config)
    num_tokens = estimate_num_tokens(messages, config.model)
    LOGGER.debug(
        f"making chat request for num_tokens: {num_tokens}",
        extra={"num_tokens": num_tokens},
    )
    max_tokens = OPENAI_MAX_TOKENS[config.model]
    if num_tokens > max_tokens:
        LOGGER.warn(
            f"Warning: num tokens {num_tokens} exceeds "
            + f"max tokens {max_tokens} for model {config.model}.",
            extra={
                "num_tokens": num_tokens,
                "max_tokens": max_tokens,
                "model": config.model,
            },
        )


    supports_n = SUPPORTS_N_PARAMETER

    if config.n <= 1:
        start_time = datetime.now()

        create_kwargs = _openrouter_create_kwargs(config)
        if not supports_n:
            create_kwargs.pop("n", None)

        response: t.Any = openai.ChatCompletion.create(
            messages=[message.openai_dict() for message in messages],
            timeout=TIMEOUT_SEC,
            **create_kwargs,
        )
        end_time = datetime.now()

        assistant_messages = []
        for choice in response.choices:
            msg = choice.message
            reasoning_details = None
            try:
                if hasattr(msg, "reasoning_details"):
                    reasoning_details = msg.reasoning_details
                elif isinstance(msg, dict) and "reasoning_details" in msg:
                    reasoning_details = msg.get("reasoning_details")
            except Exception:
                reasoning_details = None

            content, recovered_from_reasoning = (
                _message_content_with_structured_reasoning_fallback(msg)
            )
            if recovered_from_reasoning:
                LOGGER.warning(
                    "Recovered structured Coq blocks from reasoning because assistant content was empty",
                    extra={"model": config.model},
                )

            if content.strip() == "":


                try:
                    finish_reason = None
                    try:
                        finish_reason = choice.get("finish_reason") if hasattr(choice, "get") else getattr(choice, "finish_reason", None)
                    except Exception:
                        finish_reason = getattr(choice, "finish_reason", None)

                    msg_keys = None
                    if isinstance(msg, dict):
                        msg_keys = list(msg.keys())
                    else:
                        try:
                            msg_keys = list(msg.to_dict_recursive().keys())
                        except Exception:
                            msg_keys = None

                    extra = {
                        "model": config.model,
                        "finish_reason": finish_reason,
                        "max_tokens": int(
                            create_kwargs.get(
                                "max_tokens", getattr(config, "max_tokens", 0)
                            )
                        ),
                        "temperature": float(getattr(config, "temperature", 0.0)),
                        "top_p": float(getattr(config, "top_p", 1.0)),
                        "msg_keys": msg_keys,
                        "has_reasoning_details": bool(reasoning_details),
                        "has_refusal": bool(getattr(msg, "refusal", None) if not isinstance(msg, dict) else msg.get("refusal")),
                        "has_tool_calls": bool(getattr(msg, "tool_calls", None) if not isinstance(msg, dict) else msg.get("tool_calls")),
                        "has_function_call": bool(getattr(msg, "function_call", None) if not isinstance(msg, dict) else msg.get("function_call")),
                    }
                    LOGGER.warning("Empty assistant content from chat()", extra=extra)
                except Exception:

                    pass

            assistant_messages.append(
                AssistantMessage(content=content, reasoning_details=reasoning_details)
            )

        usage = Usage.from_openai_response(
            name="chat",
            config=config,
            response=response,
            start_time=start_time,
            end_time=end_time,
        )

        LOGGER.debug(
            "chat() usage",
            extra={
                "usage": usage,
            },
        )

        return assistant_messages, usage


    if not supports_n:

        LOGGER.info(
            f"Using ThreadPoolExecutor for {config.n} concurrent API calls (API does not support n parameter)"
        )

        assistant_messages = []
        usage = Usage(name="chat", model=config.model)

        max_workers = min(config.n, MAX_CONCURRENT_WORKERS)
        with ThreadPoolExecutor(max_workers=max_workers) as executor:
            futures = [executor.submit(_chat_single, messages, config) for _ in range(config.n)]

            for future in as_completed(futures):
                try:
                    assistant_msg, single_usage = future.result(timeout=TIMEOUT_SEC)
                    assistant_messages.append(assistant_msg)
                    usage.add_child(single_usage)
                except Exception as e:
                    LOGGER.error(f"Concurrent API call failed: {e}")
                    LOGGER.error(traceback.format_exc())

        LOGGER.debug(
            f"chat() parallel usage: {len(assistant_messages)} responses",
            extra={
                "usage": usage,
                "num_responses": len(assistant_messages),
            },
        )

        return assistant_messages, usage


    max_n = _get_api_max_n(config.model)
    if config.n <= max_n:

        start_time = datetime.now()

        create_kwargs = _openrouter_create_kwargs(config)

        response: t.Any = openai.ChatCompletion.create(
            messages=[message.openai_dict() for message in messages],
            timeout=TIMEOUT_SEC,
            **create_kwargs,
        )
        end_time = datetime.now()

        assistant_messages: list[AssistantMessage] = []
        for choice in response.choices:
            msg = choice.message
            reasoning_details = None
            try:
                if hasattr(msg, "reasoning_details"):
                    reasoning_details = msg.reasoning_details
                elif isinstance(msg, dict) and "reasoning_details" in msg:
                    reasoning_details = msg.get("reasoning_details")
            except Exception:
                reasoning_details = None

            content, recovered_from_reasoning = (
                _message_content_with_structured_reasoning_fallback(msg)
            )
            if recovered_from_reasoning:
                LOGGER.warning(
                    "Recovered structured Coq blocks from reasoning because assistant content was empty",
                    extra={"model": config.model},
                )

            if content.strip() == "":
                try:
                    finish_reason = None
                    try:
                        finish_reason = choice.get("finish_reason") if hasattr(choice, "get") else getattr(choice, "finish_reason", None)
                    except Exception:
                        finish_reason = getattr(choice, "finish_reason", None)

                    msg_keys = None
                    if isinstance(msg, dict):
                        msg_keys = list(msg.keys())
                    else:
                        try:
                            msg_keys = list(msg.to_dict_recursive().keys())
                        except Exception:
                            msg_keys = None

                    extra = {
                        "model": config.model,
                        "finish_reason": finish_reason,
                        "max_tokens": int(
                            create_kwargs.get(
                                "max_tokens", getattr(config, "max_tokens", 0)
                            )
                        ),
                        "temperature": float(getattr(config, "temperature", 0.0)),
                        "top_p": float(getattr(config, "top_p", 1.0)),
                        "msg_keys": msg_keys,
                        "has_reasoning_details": bool(reasoning_details),
                        "has_refusal": bool(getattr(msg, "refusal", None) if not isinstance(msg, dict) else msg.get("refusal")),
                        "has_tool_calls": bool(getattr(msg, "tool_calls", None) if not isinstance(msg, dict) else msg.get("tool_calls")),
                        "has_function_call": bool(getattr(msg, "function_call", None) if not isinstance(msg, dict) else msg.get("function_call")),
                    }
                    LOGGER.warning("Empty assistant content from chat()", extra=extra)
                except Exception:
                    pass

            assistant_messages.append(
                AssistantMessage(content=content, reasoning_details=reasoning_details)
            )

        usage_first = Usage.from_openai_response(
            name="chat",
            config=config,
            response=response,
            start_time=start_time,
            end_time=end_time,
        )


        expected_n = int(getattr(config, "n", 1) or 1)
        got_n = len(assistant_messages)
        if expected_n > 1 and got_n < expected_n:
            LOGGER.warning(
                "Model ignored n; falling back to concurrent single calls to fill rollouts",
                extra={
                    "model": config.model,
                    "requested_n": expected_n,
                    "choices_len": got_n,
                },
            )

            total_usage = Usage(name="chat", model=config.model)
            total_usage.add_child(usage_first)

            remaining = expected_n - got_n
            max_workers = min(remaining, MAX_CONCURRENT_WORKERS)
            with ThreadPoolExecutor(max_workers=max_workers) as executor:
                futures = [executor.submit(_chat_single, messages, config) for _ in range(remaining)]
                for future in as_completed(futures):
                    assistant_msg, single_usage = future.result(timeout=TIMEOUT_SEC)
                    assistant_messages.append(assistant_msg)
                    total_usage.add_child(single_usage)

            return assistant_messages, total_usage

        return assistant_messages, usage_first

    remaining = config.n
    chunk_ns: list[int] = []
    while remaining > 0:
        take = min(max_n, remaining)
        chunk_ns.append(take)
        remaining -= take

    LOGGER.info(
        f"🚀 Splitting chat rollout n={config.n} into {len(chunk_ns)} requests: {chunk_ns}",
        extra={
            "n": config.n,
            "chunk_ns": chunk_ns,
            "max_n": max_n,
        },
    )

    usage = Usage(name="chat", model=config.model)
    results: list[t.Optional[t.Tuple[list[AssistantMessage], Usage]]] = [None for _ in range(len(chunk_ns))]

    def _chat_once(_n: int) -> t.Tuple[list[AssistantMessage], Usage]:
        chunk_config = OpenaiChatPromptConfig(
            model=config.model,
            n=_n,
            max_tokens=config.max_tokens,
            temperature=config.temperature,
            top_p=config.top_p,
        )

        start_time = datetime.now()

        create_kwargs = _openrouter_create_kwargs(chunk_config)

        response: t.Any = None
        choices: list[t.Any] = []
        for retry_idx in range(SINGLE_REQUEST_RETRIES + 1):
            try:
                response = openai.ChatCompletion.create(
                    messages=[message.openai_dict() for message in messages],
                    timeout=TIMEOUT_SEC,
                    **create_kwargs,
                )
                choices = _validated_response_choices(response)
                break
            except Exception as error:
                if _is_per_example_timeout(error):
                    raise
                if (
                    retry_idx >= SINGLE_REQUEST_RETRIES
                    or _is_non_retriable_openai_error(error)
                ):
                    raise
                backoff_seconds = 2**retry_idx
                LOGGER.warning(
                    "Transient completion response; retrying single rollout",
                    extra={
                        "model": chunk_config.model,
                        "retry": retry_idx + 1,
                        "max_retries": SINGLE_REQUEST_RETRIES,
                        "backoff_seconds": backoff_seconds,
                        "status_code": _extract_error_status_code(error),
                        "error": str(error)[:300],
                    },
                )
                time.sleep(backoff_seconds)
        end_time = datetime.now()

        assistant_messages: list[AssistantMessage] = []
        for choice in choices:
            msg = choice.message
            reasoning_details = None
            try:
                if hasattr(msg, "reasoning_details"):
                    reasoning_details = msg.reasoning_details
                elif isinstance(msg, dict) and "reasoning_details" in msg:
                    reasoning_details = msg.get("reasoning_details")
            except Exception:
                reasoning_details = None

            content, recovered_from_reasoning = (
                _message_content_with_structured_reasoning_fallback(msg)
            )
            if recovered_from_reasoning:
                LOGGER.warning(
                    "Recovered structured Coq blocks from reasoning because assistant content was empty",
                    extra={"model": chunk_config.model},
                )
            assistant_messages.append(
                AssistantMessage(content=content, reasoning_details=reasoning_details)
            )

        usage_one = Usage.from_openai_response(
            name="chat",
            config=chunk_config,
            response=response,
            start_time=start_time,
            end_time=end_time,
        )

        return assistant_messages, usage_one

    max_workers = min(len(chunk_ns), MAX_CONCURRENT_WORKERS)
    with ThreadPoolExecutor(max_workers=max_workers) as executor:
        futures = {}
        for i, chunk_n in enumerate(chunk_ns):
            futures[executor.submit(_chat_once, chunk_n)] = i

        for future in as_completed(futures):
            idx = futures[future]
            chunk_ans, chunk_usage = future.result(timeout=TIMEOUT_SEC + 5)
            results[idx] = (chunk_ans, chunk_usage)

    all_msgs: list[AssistantMessage] = []
    for item in results:
        if item is None:
            raise Exception("chat(): missing chunk result")
        chunk_ans, chunk_usage = item
        all_msgs.extend(chunk_ans)
        usage.add_child(chunk_usage)

    return all_msgs, usage


def chat_with_tools(
    messages: list[ChatMessage],
    config: OpenaiChatPromptConfig,
    tool_config: t.Optional[OpenaiToolConfig] = None,
    num_retries=0,
) -> t.Tuple[t.List[t.Union[AssistantMessage, t.List[OpenaiToolCall]]], Usage]:

    setup_endpoints(config)
    if num_retries > MAX_RETRIES:
        raise Exception(f"retried {num_retries} times. giving up.")

    tool_config = tool_config or OpenaiToolConfig()

    num_tokens = estimate_num_tokens(messages, config.model)
    LOGGER.info(
        f"making chat request with tools for num_tokens: {num_tokens}",
        extra={"num_tokens": num_tokens},
    )
    max_tokens = OPENAI_MAX_TOKENS[config.model]
    if num_tokens > max_tokens:
        LOGGER.warn(
            f"num tokens {num_tokens} exceeds "
            + f"max tokens {max_tokens} for model {config.model}.",
            extra={
                "num_tokens": num_tokens,
                "max_tokens": max_tokens,
                "model": config.model,
            },
        )

    try:
        def _openai_chat_with_tools_once(
            _messages: list[ChatMessage],
            _config: OpenaiChatPromptConfig,
            _tool_config: OpenaiToolConfig,
            _supports_n: bool,
        ) -> t.Tuple[t.List[t.Union[AssistantMessage, t.List[OpenaiToolCall]]], Usage]:
            start_time = datetime.now()

            create_kwargs = dict(_config.__dict__)

            if not _supports_n:
                create_kwargs.pop("n", None)

            extra_kwargs: dict[str, t.Any] = _openrouter_reasoning_extra_kwargs(
                _config.model
            )
            tool_kwargs = _tool_config.as_dict()


            if is_openrouter_model(_config.model) and tool_kwargs.get("tools") is not None:
                override = None

                raw_json = os.environ.get("OPENROUTER_MODEL_TOOL_CHOICE_JSON")
                if raw_json:
                    try:
                        mapping = json.loads(raw_json)
                        if isinstance(mapping, dict):
                            value = mapping.get(_config.model)
                            if isinstance(value, str):
                                override = value.strip().lower()
                    except Exception:
                        override = None

                if override is None:
                    env_choice = (
                        os.environ.get("OPENROUTER_TOOL_CHOICE") or ""
                    ).strip().lower()
                    if env_choice:
                        override = env_choice

                if override in {"auto", "none"}:
                    tool_kwargs["tool_choice"] = override
                elif override == "forced":
                    pass
                elif _config.model in {"z-ai/glm-5"} and isinstance(
                    tool_kwargs.get("tool_choice"), dict
                ):
                    tool_kwargs["tool_choice"] = "auto"

            response = openai.ChatCompletion.create(
                messages=[message.openai_dict() for message in _messages],
                timeout=TIMEOUT_SEC,
                **create_kwargs,
                **tool_kwargs,
                **extra_kwargs,
            )
            end_time = datetime.now()

            def _get_message_field(msg_obj: t.Any, key: str) -> t.Any:
                try:
                    if isinstance(msg_obj, dict):
                        return msg_obj.get(key)
                    if hasattr(msg_obj, "get"):
                        return msg_obj.get(key)
                except Exception:
                    pass
                return getattr(msg_obj, key, None)

            def _tool_call_to_openai_tool_call(tc: t.Any) -> OpenaiToolCall:
                tc_id = _get_message_field(tc, "id")
                fn = _get_message_field(tc, "function")
                fn_name = _get_message_field(fn, "name") if fn is not None else None
                fn_args_raw = (
                    _get_message_field(fn, "arguments") if fn is not None else None
                )

                if isinstance(fn_args_raw, dict):
                    fn_args = fn_args_raw
                else:
                    fn_args_str = "" if fn_args_raw is None else str(fn_args_raw)
                    fn_args = (
                        json.loads(fix_llm_json_errors(fn_args_str))
                        if fn_args_str
                        else {}
                    )

                return OpenaiToolCall(
                    name=str(fn_name or ""),
                    arguments=fn_args,
                    id=str(tc_id or ""),
                )

            ans_one: t.List[t.Union[AssistantMessage, t.List[OpenaiToolCall]]] = []
            for choice in response.choices:
                msg = choice.message
                tool_calls = _get_message_field(msg, "tool_calls")

                if tool_calls:
                    try:
                        ans_one.append(
                            [_tool_call_to_openai_tool_call(tc) for tc in tool_calls]
                        )
                        continue
                    except Exception:
                        LOGGER.error(
                            "Error while parsing tool calls",
                            extra={
                                "arguments": [
                                    _get_message_field(
                                        _get_message_field(tc, "function"), "arguments"
                                    )
                                    for tc in tool_calls
                                ],
                            },
                        )
                        raise

                function_call = _get_message_field(msg, "function_call")
                if function_call:
                    try:
                        fc_name = _get_message_field(function_call, "name")
                        fc_args_raw = _get_message_field(function_call, "arguments")
                        if isinstance(fc_args_raw, dict):
                            fc_args = fc_args_raw
                        else:
                            fc_args_str = "" if fc_args_raw is None else str(fc_args_raw)
                            fc_args = (
                                json.loads(fix_llm_json_errors(fc_args_str))
                                if fc_args_str
                                else {}
                            )

                        ans_one.append(
                            [
                                OpenaiToolCall(
                                    name=str(fc_name or ""),
                                    arguments=fc_args,
                                    id="",
                                )
                            ]
                        )
                        continue
                    except Exception:
                        LOGGER.error(
                            "Error while parsing function_call",
                            extra={"function_call": function_call},
                        )
                        raise

                reasoning_details = None
                try:
                    reasoning_details = _get_message_field(msg, "reasoning_details")
                except Exception:
                    reasoning_details = None

                content = _get_message_field(msg, "content") or ""
                ans_one.append(
                    AssistantMessage(
                        content=str(content),
                        reasoning_details=reasoning_details,
                    )
                )

            usage_one = Usage.from_openai_response(
                name="chat_with_tools",
                config=_config,
                response=response,
                start_time=start_time,
                end_time=end_time,
            )

            return ans_one, usage_one

        supports_n = SUPPORTS_N_PARAMETER
        api_max_n = _get_api_max_n(config.model)

        if config.n <= 1:
            return _openai_chat_with_tools_once(
                messages,
                config,
                tool_config,
                supports_n,
            )

        if not supports_n:
            chunk_ns = [1 for _ in range(config.n)]
        else:
            api_max_n = max(1, api_max_n)
            remaining = config.n
            chunk_ns = []
            while remaining > 0:
                take = min(api_max_n, remaining)
                chunk_ns.append(take)
                remaining -= take

        if len(chunk_ns) == 1:
            requested_n = int(chunk_ns[0])
            chunk_config = OpenaiChatPromptConfig(
                model=config.model,
                max_tokens=config.max_tokens,
                temperature=config.temperature,
                top_p=config.top_p,
                n=requested_n,
            )
            ans, usage_first = _openai_chat_with_tools_once(
                messages,
                chunk_config,
                tool_config,
                supports_n,
            )


            if requested_n > 1 and len(ans) < requested_n:
                LOGGER.warning(
                    "Model ignored n for tool-calls; falling back to concurrent single calls to fill rollouts",
                    extra={
                        "model": config.model,
                        "requested_n": requested_n,
                        "choices_len": len(ans),
                    },
                )

                total_usage = Usage(name="chat_with_tools", model=config.model)
                total_usage.add_child(usage_first)

                remaining = requested_n - len(ans)
                max_workers = min(remaining, MAX_CONCURRENT_WORKERS)
                with ThreadPoolExecutor(max_workers=max_workers) as executor:
                    futures = []
                    for _ in range(remaining):
                        one_cfg = OpenaiChatPromptConfig(
                            model=config.model,
                            max_tokens=config.max_tokens,
                            temperature=config.temperature,
                            top_p=config.top_p,
                            n=1,
                        )
                        futures.append(
                            executor.submit(
                                _openai_chat_with_tools_once,
                                messages,
                                one_cfg,
                                tool_config,
                                supports_n,
                            )
                        )

                    for future in as_completed(futures):
                        chunk_ans, chunk_usage = future.result(timeout=TIMEOUT_SEC + 5)
                        ans.extend(chunk_ans)
                        total_usage.add_child(chunk_usage)

                return ans, total_usage

            LOGGER.debug(
                "chat_with_tools() usage",
                extra={
                    "usage": usage_first,
                },
            )
            return ans, usage_first

        LOGGER.info(
            f"Splitting tool-call rollout n={config.n} into {len(chunk_ns)} requests: {chunk_ns}",
            extra={
                "n": config.n,
                "chunk_ns": chunk_ns,
                "supports_n": supports_n,
                "max_n": api_max_n,
            },
        )

        usage = Usage(name="chat_with_tools", model=config.model)
        ans: t.List[t.Union[AssistantMessage, t.List[OpenaiToolCall]]] = []

        max_workers = min(len(chunk_ns), MAX_CONCURRENT_WORKERS)
        results: list[t.Optional[t.Tuple[
            t.List[t.Union[AssistantMessage, t.List[OpenaiToolCall]]],
            Usage,
        ]]] = [None for _ in range(len(chunk_ns))]

        with ThreadPoolExecutor(max_workers=max_workers) as executor:
            futures = {}
            for i, chunk_n in enumerate(chunk_ns):
                chunk_config = OpenaiChatPromptConfig(
                    model=config.model,
                    max_tokens=config.max_tokens,
                    temperature=config.temperature,
                    top_p=config.top_p,
                    n=chunk_n,
                )
                futures[
                    executor.submit(
                        _openai_chat_with_tools_once,
                        messages,
                        chunk_config,
                        tool_config,
                        supports_n,
                    )
                ] = i

            for future in as_completed(futures):
                idx = futures[future]
                chunk_ans, chunk_usage = future.result(timeout=TIMEOUT_SEC + 5)
                results[idx] = (chunk_ans, chunk_usage)

        for item in results:
            if item is None:
                raise Exception("chat_with_tools(): missing chunk result")
            chunk_ans, chunk_usage = item
            ans.extend(chunk_ans)
            usage.add_child(chunk_usage)

        LOGGER.debug(
            "chat_with_tools() usage",
            extra={
                "usage": usage,
            },
        )

        return ans, usage
    except (openai.error.RateLimitError, openai.error.Timeout) as e:
        if _is_per_example_timeout(e):
            raise
        sleep_duration_ms = 60_000
        sleep_duration = math.ceil(sleep_duration_ms / 1000.0)

        LOGGER.warning(
            f"Rate limit reached for model {config.model}."
            + f" Sleeping for {sleep_duration} seconds...",
            extra={
                "model": config.model,
                "sleep_duration": sleep_duration,
                "error_type": type(e),
            },
        )
        time.sleep(sleep_duration)
        return chat_with_tools(messages, config, tool_config, num_retries + 1)
    except Exception as e:
        if _is_per_example_timeout(e):
            raise
        if _is_non_retriable_openai_error(e):
            LOGGER.error(
                f"Non-retriable error while calling chat_with_tools() for model {config.model}.",
                extra={
                    "model": config.model,
                    "status_code": _extract_error_status_code(e),
                    "error": str(e),
                    "stacktrace": traceback.format_exc(),
                },
            )
            raise
        sleep_duration_ms = 60_000
        sleep_duration = math.ceil(sleep_duration_ms / 1000.0)
        LOGGER.error(
            f"Error while calling chat_with_tools() for model {config.model}."
            + f" Sleeping for {sleep_duration} seconds...",
            extra={
                "model": config.model,
                "sleep_duration": sleep_duration,
                "stacktrace": traceback.format_exc(),
            },
        )
        time.sleep(60)
        return chat_with_tools(messages, config, tool_config, num_retries + 1)


MAX_RETRIES = 3


def rate_limited_chat(
    messages: t.List[ChatMessage], config: OpenaiChatPromptConfig, num_retries=0
) -> t.Tuple[t.List[AssistantMessage], Usage]:

    setup_endpoints(config)
    if num_retries > MAX_RETRIES:
        raise Exception(f"retried {num_retries} times. giving up.")

    LOGGER.debug(
        f"requesting chat for model {config.model}",
        extra={
            "model": config.model,
        },
    )
    try:
        start_time = datetime.now()

        create_kwargs = _openrouter_create_kwargs(config)

        response: t.Any = openai.ChatCompletion.create(
            messages=[message.openai_dict() for message in messages],
            timeout=TIMEOUT_SEC,
            **create_kwargs,
        )
        end_time = datetime.now()

        assistant_messages = [
            AssistantMessage(content=choice.message.content) for choice in response.choices
        ]

        usage = Usage.from_openai_response(
            name="chat",
            config=config,
            response=response,
            start_time=start_time,
            end_time=end_time,
        )

        LOGGER.debug(
            "chat() usage",
            extra={
                "usage": usage,
            },
        )

        return assistant_messages, usage
    except (openai.error.RateLimitError, openai.error.Timeout) as e:
        if _is_per_example_timeout(e):
            raise
        sleep_duration_ms = 60_000
        sleep_duration = math.ceil(sleep_duration_ms / 1000.0)

        LOGGER.warning(
            f"Rate limit reached for model {config.model}."
            + f" Sleeping for {sleep_duration} seconds...",
            extra={
                "model": config.model,
                "sleep_duration": sleep_duration,
                "error_type": type(e),
            },
        )
        time.sleep(sleep_duration)
        return rate_limited_chat(messages, config, num_retries + 1)
    except Exception as e:
        if _is_per_example_timeout(e):
            raise
        if _is_non_retriable_openai_error(e):
            LOGGER.error(
                f"Non-retriable error while calling rate_limited_chat() for model {config.model}.",
                extra={
                    "model": config.model,
                    "status_code": _extract_error_status_code(e),
                    "error": str(e),
                    "stacktrace": traceback.format_exc(),
                },
            )
            raise
        sleep_duration_ms = 60_000
        sleep_duration = math.ceil(sleep_duration_ms / 1000.0)
        LOGGER.error(
            f"Error while calling rate_limited_chat() for model {config.model}."
            + f" Sleeping for {sleep_duration} seconds...",
            extra={
                "model": config.model,
                "sleep_duration": sleep_duration,
                "stacktrace": traceback.format_exc(),
            },
        )
        time.sleep(60)
        return rate_limited_chat(messages, config, num_retries + 1)
