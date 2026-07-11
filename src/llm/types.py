from dataclasses import dataclass, field
import typing as t

from src.utils import JSON


@dataclass
class ChatMessage:

    role: t.Literal["user", "assistant", "system"] = "user"
    content: str = ""

    def openai_dict(self):
        raise NotImplementedError("openai_dict not implemented for base ChatMessage class")


@dataclass
class UserMessage(ChatMessage):
    role: t.Literal["user"] = "user"

    def openai_dict(self):
        return {
            "role": "user",
            "content": self.content,
        }


@dataclass
class AssistantMessage(ChatMessage):
    role: t.Literal["assistant"] = "assistant"

    reasoning_details: t.Optional[t.Any] = None

    def openai_dict(self):
        payload = {
            "role": "assistant",
            "content": self.content,
        }
        if self.reasoning_details is not None:
            payload["reasoning_details"] = self.reasoning_details
        return payload


@dataclass
class SystemMessage(ChatMessage):
    role: t.Literal["system"] = "system"

    def openai_dict(self):
        return {
            "role": "system",
            "content": self.content,
        }


@dataclass
class ChatTrace:
    system_message: t.Optional[SystemMessage]
    final_user_message: UserMessage
    interactions: t.List[t.Tuple[UserMessage, AssistantMessage]] = field(
        default_factory=list
    )


LLMSampler = t.Callable[[ChatTrace], t.List[AssistantMessage]]

Config = t.TypeVar("Config")
LLM = t.Callable[[Config], LLMSampler]


OpenaiChatModelName = t.Literal[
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

OpenaiPromptModelName = t.Literal["ada", "babbage", "curie", "davinci"]
OPENAI_COMPLETION_MODEL_NAMES = ["ada", "babbage", "curie", "davinci"]

OpenaiModelName = t.Union[OpenaiChatModelName, OpenaiPromptModelName]

OPENAI_MAX_TOKENS = {
    "gpt-3.5-turbo-1106": 16_385,
    "gpt-3.5-turbo-0125": 16_385,
    "gpt-3.5-turbo": 4_096,
    "gpt-4": 8_192,
    "ada": 2_049,
    "babbage": 2_049,
    "curie": 2_049,
    "davinci": 2_049,
    "deepseek-chat": 64_000,
    "deepseek-reasoner": 64_000,
    "deepseek-v3-2-251201": 64_000,


    "openai/gpt-5.2": 400_000,
    "openai/gpt-5.4": 400_000,
    "openai/gpt-5.6-luna": 1_050_000,
    "deepseek/deepseek-v4-pro": 1_050_000,
    "deepseek/deepseek-v4-flash": 1_050_000,
    "anthropic/claude-sonnet-4.6": 200_000,
    "z-ai/glm-5": 204_800,
    "z-ai/glm-5.2": 1_048_576,
    "google/gemini-3.1-pro-preview": 1_048_576,
    "google/gemini-3-flash-preview": 1_048_576,
    "minimax/minimax-m2.5": 1_048_576,
}


RATE_LIMIT_TOKENS_PER_MINUTE: t.Dict[OpenaiChatModelName, int] = {
    "gpt-3.5-turbo": 350_000,
    "gpt-4": 10_000,
    "gpt-3.5-turbo-1106": 350_000,
    "gpt-3.5-turbo-0125": 350_000,
    "deepseek-chat": 100_000,
    "deepseek-reasoner": 100_000,
    "deepseek-v3-2-251201": 100_000,
}

RATE_LIMIT_REQUESTS_PER_MINUTE: t.Dict[OpenaiChatModelName, int] = {
    "gpt-3.5-turbo": 4_000,
    "gpt-3.5-turbo-1106": 4_000,
    "gpt-4": 200,
    "gpt-3.5-turbo-0125": 4_000,
    "deepseek-chat": 500,
    "deepseek-reasoner": 500,
    "deepseek-v3-2-251201": 500,
}


@dataclass(frozen=True)
class OpenaiChatPromptConfig:
    model: OpenaiChatModelName = "gpt-4"

    max_tokens: int = 4096
    temperature: float = 1
    top_p: float = 1
    n: int = 1


@dataclass(frozen=True)
class OpenaiTool:
    description: str
    name: str
    parameters: t.Dict[str, JSON]

    def as_dict(self):
        return {
            "type": "function",
            "function": {
                "name": self.name,
                "description": self.description,
                "parameters": self.parameters,
            },
        }


OpenaiToolChoice = t.Union[t.Literal["auto", "none"], OpenaiTool]


@dataclass
class OpenaiToolConfig:
    tool_choice: OpenaiToolChoice = "auto"
    tools: t.Optional[t.List[OpenaiTool]] = None

    def as_dict(self):
        if self.tools is None:
            return {}
        else:
            return (
                {
                    "tools": [tool.as_dict() for tool in self.tools],
                    "tool_choice": (
                        self.tool_choice.as_dict()
                        if isinstance(self.tool_choice, OpenaiTool)
                        else self.tool_choice
                    ),
                }
            )


@dataclass
class OpenaiToolCall:
    name: str
    arguments: t.Dict[str, JSON]
    id: str
