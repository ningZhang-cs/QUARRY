import typing

OpenaiChatModelName = typing.Literal[
    "gpt-3.5-turbo",
    "gpt-4",
    "gpt-3.5-turbo-1106",
    "gpt-3.5-turbo-0125",
    "deepseek-chat",
    "deepseek-reasoner",
    "deepseek-v3-2-251201",


    "openai/gpt-5.2",
    "openai/gpt-5.4",
    "openai/gpt-5.6-luna",
    "deepseek/deepseek-v4-pro",
    "deepseek/deepseek-v4-flash",
    "anthropic/claude-sonnet-4.6",
    "z-ai/glm-5",
    "z-ai/glm-5.2",
    "google/gemini-3.1-pro-preview",
    "google/gemini-3-flash-preview",
    "minimax/minimax-m2.5",
]
OPENAI_CHAT_MODEL_NAMES = [
    "gpt-3.5-turbo",
    "gpt-4",
    "gpt-3.5-turbo-1106",
    "gpt-3.5-turbo-0125",
    "deepseek-chat",
    "deepseek-reasoner",
    "deepseek-v3-2-251201",


    "openai/gpt-5.2",
    "openai/gpt-5.4",
    "openai/gpt-5.6-luna",
    "deepseek/deepseek-v4-pro",
    "deepseek/deepseek-v4-flash",
    "anthropic/claude-sonnet-4.6",
    "z-ai/glm-5",
    "z-ai/glm-5.2",
    "google/gemini-3.1-pro-preview",
    "google/gemini-3-flash-preview",
    "minimax/minimax-m2.5",
]


def is_deepseek_model(model_name: str) -> bool:

    if "/" in model_name:
        return False
    return model_name == "deepseek-v3-2-251201" or "deepseek" in model_name.lower()


def is_openrouter_model(model_name: str) -> bool:

    return "/" in model_name


OpenaiPromptModelName = typing.Literal["ada", "babbage", "curie", "davinci"]
OPENAI_COMPLETION_MODEL_NAMES = ["ada", "babbage", "curie", "davinci"]

OpenaiModelName = typing.Union[OpenaiChatModelName, OpenaiPromptModelName]
