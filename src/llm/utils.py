import tiktoken
import typing as t
import json
from pprint import pprint
from json_repair import repair_json

from src.llm.types import ChatMessage, OpenaiModelName


def fix_llm_json_errors(json_str: str) -> str:

    ans = replace_weird_control_characters(json_str)

    ans = t.cast(str, repair_json(ans))
    return ans


def replace_weird_control_characters(json_str: str) -> str:

    return json_str.replace("\r\\n", "\n")


def get_parse_error(json_str: str) -> t.Optional[str]:
    try:
        json.loads(json_str)
        return None
    except json.JSONDecodeError as e:
        return str(e)


def escape_newlines_in_quotes(json_str: str) -> str:

    original_str = json_str
    inside_quotes = False
    fixed_string = ""

    while len(json_str) > 0:
        char = json_str[0]
        to_add = char
        prefix = char


        if char == '"':
            inside_quotes = not inside_quotes
        elif inside_quotes and json_str.startswith("\r\\n"):
            prefix = "\r\\n"
            to_add = "\\r\\n"
        elif inside_quotes and json_str.startswith("\r\n"):
            prefix = "\r\n"
            to_add = "\\r\\n"
        elif inside_quotes and json_str.startswith("\r"):
            prefix = "\r"
            to_add = "\\r"
        elif inside_quotes and json_str.startswith("\n"):
            prefix = "\n"
            to_add = "\\n"
        elif inside_quotes and json_str.startswith("\\"):
            prefix = "\\"
            to_add = "\\\\"


        fixed_string += to_add
        json_str = json_str[len(prefix) :]

    return fixed_string


def estimate_num_tokens(
    messages: t.List[ChatMessage],
    model: t.Union[OpenaiModelName, t.Literal["gpt-3.5-turbo-0613", "gpt-4-0613"]],
) -> int:


    if "deepseek" in model.lower():
        encoding = tiktoken.get_encoding("cl100k_base")
    else:
        try:
            encoding = tiktoken.encoding_for_model(model)
        except KeyError:


            encoding = tiktoken.get_encoding("cl100k_base")
    if model in {
        "gpt-3.5-turbo-0613",
        "gpt-3.5-turbo-16k-0613",
        "gpt-4-0314",
        "gpt-4-32k-0314",
        "gpt-4-0613",
        "gpt-4-32k-0613",
    }:
        tokens_per_message = 3
        tokens_per_name = 1
    elif model == "gpt-3.5-turbo-0301":
        tokens_per_message = (
            4
        )
        tokens_per_name = -1
    elif "gpt-3.5-turbo" in model:


        return estimate_num_tokens(messages, model="gpt-3.5-turbo-0613")
    elif "gpt-4" in model:


        return estimate_num_tokens(messages, model="gpt-4-0613")
    else:
        return estimate_num_tokens(messages, model="gpt-4")
    num_tokens = 0
    for message in messages:
        num_tokens += tokens_per_message
        num_tokens += len(encoding.encode(message.content))
    num_tokens += 3
    return num_tokens
