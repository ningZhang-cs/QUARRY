import typing as t
import os
import time
from pathlib import Path
from contextlib import contextmanager
import signal

from src.utils import Tqdm, TqdmFunc, set_example_name
from .utils import LOGGER
from src.llm.usage import Usage
from src.dataset import Example
from src.environment import Environment, EnvironmentConfig, LemmaContext
from src.strategy import MakeAgentAndEnvironment
from src.strategy.recursive_decomposition.recursive_decompose import (
    recursive_decompose,
    RecursiveDecomposeConfig,
)
from src.coq_serapy_util import LemmaLocation
from src.llm.model_names import OpenaiChatModelName
from src.agent.zero_shot_tool import ZeroShotToolAgent, ZeroShotToolAgentConfig
from src.llm.gpt import OpenaiChatPromptConfig
from src.evaluation.time_budget_utils import build_time_budget_outcome


ProcessArg = t.Tuple[
    Example,
    Path,
    LemmaContext,
    bool,
    int,
    int,
    OpenaiChatModelName,
    int,
    t.Optional[int],
    bool,
    bool,
    bool,
    bool,
    bool,
    t.Optional[str],
    str,
    str,
    int,
    int,
    bool,
    bool,
    t.Optional[str],
    t.Optional[str],
    bool,
    t.Optional[float],
]

ProcessFn = t.Callable[
    [ProcessArg, t.Any, t.Any],
    t.Tuple[Example, t.Optional[str], Usage, bool, t.Dict[str, t.Any], t.Dict[str, t.Any]],
]


class PerExampleTimeoutError(TimeoutError):
    pass


@contextmanager
def per_example_time_limit(
    max_minutes_per_example: t.Optional[float], example_name: str
):
    if max_minutes_per_example is None:
        yield
        return

    seconds = float(max_minutes_per_example) * 60.0
    if seconds <= 0:
        raise PerExampleTimeoutError(
            f"example {example_name} exceeded time budget immediately because max_minutes_per_example <= 0"
        )

    def _handle_timeout(signum, frame):
        raise PerExampleTimeoutError(
            f"example {example_name} exceeded time budget of {max_minutes_per_example} minute(s)"
        )

    old_handler = signal.getsignal(signal.SIGALRM)
    signal.signal(signal.SIGALRM, _handle_timeout)
    signal.setitimer(signal.ITIMER_REAL, seconds)
    try:
        yield
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
        signal.signal(signal.SIGALRM, old_handler)


def run_recursive_decompose_for_example_tuple(
    arg: ProcessArg,
    tqdm_func: TqdmFunc,
    global_tqdm: Tqdm,
) -> t.Tuple[Example, t.Optional[str], Usage, bool, t.Dict[str, t.Any], t.Dict[str, t.Any]]:

    return run_recursive_decompose_for_example(*arg, tqdm_func, global_tqdm)


def run_recursive_decompose_for_example(
    example: Example,
    directory_path: Path,
    lemma_context: LemmaContext,
    enable_hammer: bool,
    hammer_timeout: int,
    max_recursion_depth: int,
    model: OpenaiChatModelName,
    rollout: int,
    max_requests_per_example: t.Optional[int],
    use_direct_proof_prompt: bool,
    only_direct_proof: bool,
    enable_refinement: bool,
    enable_decomposition_difficulty_ranking: bool,
    enable_llm_decomposition_ranking: bool,
    difficulty_model_path: t.Optional[str],
    ranking_strategy: str,
    ranking_aggregation: str,
    ranking_random_seed: int,
    online_top_b: int,
    online_try_all_topb: bool,
    trace_enabled: bool,
    trace_dir: t.Optional[str],
    trace_run_id: t.Optional[str],
    trace_write_intros_state: bool,
    max_minutes_per_example: t.Optional[float],
    tqdm_func: TqdmFunc,
    global_tqdm: Tqdm,
) -> t.Tuple[Example, t.Optional[str], Usage, bool, t.Dict[str, t.Any], t.Dict[str, t.Any]]:

    process_id = os.getpid()
    delay = (process_id % 100) * 0.01
    time.sleep(delay)

    set_example_name(example.name)
    LOGGER.info(
        "running recursive decompose for example",
        extra={
            "example": example.name,
            "enable_hammer": enable_hammer,
            "hammer_timeout": hammer_timeout,
            "max_recursion_depth": max_recursion_depth,
            "rollout": rollout,
            "max_requests_per_example": max_requests_per_example,
        },
    )

    usage = Usage(name=example.name)
    refinement_stats: t.Dict[str, t.Any] = {}
    started_at = time.monotonic()
    checkpoints_minutes = [max_minutes_per_example] if max_minutes_per_example is not None else []

    def _build_run_metadata(success: bool, timed_out: bool, error: t.Optional[str] = None):
        return build_time_budget_outcome(
            elapsed_seconds=time.monotonic() - started_at,
            success=success,
            timed_out=timed_out,
            checkpoints_minutes=checkpoints_minutes,
            error=error,
        )

    try:
        with per_example_time_limit(max_minutes_per_example, example.name):
            def __make_agent_and_environment(
                proposition_command: str,
                hint: t.Optional[str],
                lemma_location: t.Optional[LemmaLocation],
                proof_prefix: t.Optional[str],
            ) -> t.Tuple[ZeroShotToolAgent, Environment]:
                agent = ZeroShotToolAgent(
                    proposition_command,
                    config=ZeroShotToolAgentConfig(
                        include_reasoning=True,
                        chat_config=OpenaiChatPromptConfig(model=model, temperature=0.7),
                    ),
                )
                environment = Environment(
                    proposition_command,
                    lemma_location,
                    proof_prefix,
                    config=EnvironmentConfig(lemma_context=lemma_context),
                )
                return agent, environment

            __TYPE_CHECK: MakeAgentAndEnvironment = __make_agent_and_environment

            config = RecursiveDecomposeConfig(
                max_recursion_depth=max_recursion_depth,
                max_decomposition_attempts=1,
                rollout=rollout,
                max_requests_per_example=max_requests_per_example,
                max_minutes_per_example=max_minutes_per_example,
                enable_hammer=enable_hammer,
                use_direct_proof_prompt=bool(use_direct_proof_prompt),
                only_direct_proof=bool(only_direct_proof),
                enable_refinement=enable_refinement,
                max_refinement_attempts=1,
                hammer_timeout=max(1, int(hammer_timeout)),
                model=model,
                temperature=1.0,
                enable_decomposition_difficulty_ranking=enable_decomposition_difficulty_ranking,
                enable_llm_decomposition_ranking=enable_llm_decomposition_ranking,
                difficulty_model_path=difficulty_model_path,
                ranking_strategy=ranking_strategy,
                ranking_aggregation=ranking_aggregation,
                ranking_random_seed=ranking_random_seed,
                online_top_b=online_top_b,
                online_try_all_topb=online_try_all_topb,
                trace_enabled=trace_enabled,
                trace_dir=trace_dir,
                trace_run_id=trace_run_id,
                trace_write_intros_state=trace_write_intros_state,
            )

            environment, usage, refinement_stats = recursive_decompose(
                example,
                __make_agent_and_environment,
                config=config,
                usage=usage,
            )

            leaf_solved = bool(getattr(environment, "leaf_solved", False)) if environment is not None else False

            if environment is not None and environment.done:
                if hasattr(environment, "complete_proof"):
                    proof_code = environment.complete_proof
                    LOGGER.info(f"Using complete_proof ({len(proof_code)} chars)")
                else:
                    proof_code = environment.observation_code
                    LOGGER.warning("complete_proof not found, using observation_code")

                LOGGER.info(
                    f"✅ recursive decompose succeeded for {example.name}",
                    extra={"example": example.name},
                )
                if environment:
                    environment.teardown()
                global_tqdm.update()
                return (
                    example,
                    proof_code,
                    usage,
                    leaf_solved,
                    refinement_stats,
                    _build_run_metadata(True, False),
                )
            elif environment is not None and hasattr(environment, "complete_proof"):
                proof_code = environment.complete_proof
                LOGGER.info(
                    f"✅ recursive decompose succeeded for {example.name} (multi-lemma proof)",
                    extra={"example": example.name, "proof_length": len(proof_code)},
                )
                if environment:
                    environment.teardown()
                global_tqdm.update()
                return (
                    example,
                    proof_code,
                    usage,
                    leaf_solved,
                    refinement_stats,
                    _build_run_metadata(True, False),
                )
            else:
                LOGGER.info(
                    f"❌ recursive decompose failed for {example.name}",
                    extra={"example": example.name},
                )
                if environment:
                    environment.teardown()
                global_tqdm.update()
                return (
                    example,
                    None,
                    usage,
                    leaf_solved,
                    refinement_stats,
                    _build_run_metadata(False, False),
                )
    except PerExampleTimeoutError as e:
        LOGGER.warning(
            "recursive decompose timed out for example",
            extra={
                "example": example.name,
                "max_minutes_per_example": max_minutes_per_example,
                "error": str(e),
            },
        )
        try:
            if "environment" in locals() and environment:
                environment.teardown()
        except Exception:
            pass
        global_tqdm.update()
        return (
            example,
            None,
            usage,
            False,
            refinement_stats,
            _build_run_metadata(False, True, str(e)),
        )

    except Exception as e:
        LOGGER.error(
            f"error while running recursive decompose for {example.name}",
            extra={
                "exception": str(e),
                "example": example.name,
            },
        )
        import traceback
        LOGGER.error(traceback.format_exc())
        try:
            if "environment" in locals() and environment:
                environment.teardown()
        except Exception:
            pass
        global_tqdm.update()
        return (
            example,
            None,
            usage,
            False,
            refinement_stats,
            _build_run_metadata(False, False, str(e)),
        )
