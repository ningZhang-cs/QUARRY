import unittest
from types import SimpleNamespace
from unittest.mock import patch

from src.llm.gpt import _chat_single, _validated_response_choices
from src.llm.types import OpenaiChatPromptConfig, UserMessage


class OpenRouterResponseValidationTest(unittest.TestCase):
    def test_accepts_normal_choices(self):
        choices = [{"message": {"content": "ok"}}]
        self.assertEqual(
            _validated_response_choices({"choices": choices}),
            choices,
        )

    def test_reports_gateway_error_without_choices(self):
        with self.assertRaisesRegex(RuntimeError, "provider overloaded"):
            _validated_response_choices(
                {
                    "error": {
                        "code": 502,
                        "message": "provider overloaded",
                    }
                }
            )

    def test_parallel_single_rollout_retries_response_without_choices(self):
        valid_response = SimpleNamespace(
            choices=[
                SimpleNamespace(
                    message={"content": "ok"},
                    finish_reason="stop",
                )
            ],
            usage=SimpleNamespace(
                prompt_tokens=5,
                completion_tokens=1,
                total_tokens=6,
            ),
        )
        config = OpenaiChatPromptConfig(
            model="deepseek/deepseek-v4-flash",
            n=8,
        )

        with (
            patch("src.llm.gpt.setup_endpoints"),
            patch("src.llm.gpt.time.sleep"),
            patch(
                "src.llm.gpt.openai.ChatCompletion.create",
                side_effect=[
                    {"error": {"code": 502, "message": "provider overloaded"}},
                    valid_response,
                ],
            ) as create,
        ):
            message, usage = _chat_single([UserMessage(content="prove it")], config)

        self.assertEqual(message.content, "ok")
        self.assertEqual(usage.num_requests, 1)
        self.assertEqual(create.call_count, 2)


if __name__ == "__main__":
    unittest.main()
