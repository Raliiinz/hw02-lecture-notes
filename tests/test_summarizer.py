import unittest

from unittest.mock import Mock, patch

import requests

from app.errors import (
    PermanentProcessingError,
    TemporaryProcessingError,
)

from app.summarizer import (
    YandexGPTClient,
    LectureSummarizer,
    SUMMARY_PROMPT,
    MERGE_PROMPT,
    TOKENIZE_URL,
    COMPLETION_URL,
)


class YandexGPTClientTest(unittest.TestCase):
    def setUp(self) -> None:
        self.session = Mock()

        self.client = YandexGPTClient(
            folder_id="test-folder",
            token_provider=lambda: "test-token",
            session=self.session,
        )

    def make_response(
        self,
        data=None,
        status_code=200,
    ):
        response = Mock()
        response.status_code = status_code
        response.json.return_value = data

        return response

    def test_count_tokens(self) -> None:
        self.session.post.return_value = self.make_response(
            data={
                "tokens": [
                    {"id": "1"},
                    {"id": "2"},
                    {"id": "3"},
                ],
            },
        )

        count = self.client.count_tokens(
            SUMMARY_PROMPT,
            "Текст лекции",
        )

        self.assertEqual(count, 3)

        arguments = self.session.post.call_args

        self.assertEqual(arguments.args[0], TOKENIZE_URL)

        self.assertEqual(
            arguments.kwargs["json"]["modelUri"],
            "gpt://test-folder/yandexgpt-5.1",
        )

    def test_complete(self) -> None:
        self.session.post.return_value = self.make_response(
            data={
                "result": {
                    "alternatives": [{
                        "message": {
                            "role": "assistant",
                            "text": "Краткий конспект.",
                        },
                        "status": "ALTERNATIVE_STATUS_FINAL",
                    }],
                },
            },
        )

        result = self.client.complete(
            SUMMARY_PROMPT,
            "Текст лекции",
        )

        self.assertEqual(result, "Краткий конспект.")

        arguments = self.session.post.call_args

        self.assertEqual(arguments.args[0], COMPLETION_URL)

        self.assertEqual(
            arguments.kwargs["headers"]["Authorization"],
            "Bearer test-token",
        )

        self.assertEqual(
            arguments.kwargs["headers"]["x-data-logging-enabled"],
            "false",
        )

        messages = arguments.kwargs["json"]["messages"]

        self.assertEqual(messages[0]["role"], "system")
        self.assertEqual(messages[1]["role"], "user")
        self.assertEqual(messages[1]["text"], "Текст лекции")

    def test_empty_completion(self) -> None:
        self.session.post.return_value = self.make_response(
            data={
                "alternatives": [{
                    "message": {"text": "   "},
                    "status": "ALTERNATIVE_STATUS_FINAL",
                }],
            },
        )

        with self.assertRaises(TemporaryProcessingError):
            self.client.complete(
                SUMMARY_PROMPT,
                "Текст лекции",
            )

    def test_truncated_completion(self) -> None:
        self.session.post.return_value = self.make_response(
            data={
                "alternatives": [{
                    "message": {"text": "Неполный конспект"},
                    "status": (
                        "ALTERNATIVE_STATUS_TRUNCATED_FINAL"
                    ),
                }],
            },
        )

        with self.assertRaises(TemporaryProcessingError):
            self.client.complete(
                SUMMARY_PROMPT,
                "Текст лекции",
            )

    def test_permission_denied(self) -> None:
        self.session.post.return_value = self.make_response(
            status_code=403,
        )

        with self.assertRaises(PermanentProcessingError):
            self.client.complete(
                SUMMARY_PROMPT,
                "Текст лекции",
            )

    def test_temporary_http_error(self) -> None:
        for status in (429, 500, 503):
            with self.subTest(status=status):
                self.session.post.return_value = (
                    self.make_response(status_code=status)
                )

                with self.assertRaises(TemporaryProcessingError):
                    self.client.complete(
                        SUMMARY_PROMPT,
                        "Текст лекции",
                    )

    def test_network_timeout(self) -> None:
        self.session.post.side_effect = requests.Timeout()

        with self.assertRaises(TemporaryProcessingError):
            self.client.complete(
                SUMMARY_PROMPT,
                "Текст лекции",
            )


class LectureSummarizerTest(unittest.TestCase):
    def setUp(self) -> None:
        self.client = Mock()

        self.client.count_tokens.return_value = 100
        self.client.complete.return_value = "Краткий конспект."

        self.summarizer = LectureSummarizer(self.client)

    def test_short_transcript(self) -> None:
        transcript = "Облачные технологии позволяют хранить данные."

        summary = self.summarizer.summarize(transcript)

        self.assertEqual(summary, "Краткий конспект.")

        self.client.complete.assert_called_once_with(
            SUMMARY_PROMPT,
            transcript,
        )

    def test_empty_transcript(self) -> None:
        with self.assertRaises(PermanentProcessingError):
            self.summarizer.summarize("   ")

        self.client.count_tokens.assert_not_called()
        self.client.complete.assert_not_called()

    def test_long_transcript(self) -> None:
        transcript = " ".join(
            f"Слово{i}" for i in range(20)
        )

        summarizer = LectureSummarizer(
            self.client,
            max_input_tokens=15,
        )

        self.client.count_tokens.side_effect = (
            lambda prompt, text: len(text.split())
        )

        self.client.complete.side_effect = [
            "Конспект первой части.",
            "Конспект второй части.",
            "Общий конспект лекции.",
        ]

        result = summarizer.summarize(transcript)

        self.assertEqual(
            result,
            "Общий конспект лекции.",
        )

        self.assertEqual(
            self.client.complete.call_count,
            3,
        )

        calls = self.client.complete.call_args_list

        self.assertEqual(calls[0].args[0], SUMMARY_PROMPT)
        self.assertEqual(calls[1].args[0], SUMMARY_PROMPT)
        self.assertEqual(calls[2].args[0], MERGE_PROMPT)

        combined_source = (
            calls[0].args[1]
            + " "
            + calls[1].args[1]
        )

        self.assertEqual(combined_source, transcript)

    def test_summary_is_not_shorter(self) -> None:
        transcript = "Текст лекции. " * 50

        self.client.complete.return_value = transcript.strip()

        with self.assertRaisesRegex(
            TemporaryProcessingError,
            "недостаточно сокращён",
        ):
            self.summarizer.summarize(transcript)

    def test_processing_timeout(self) -> None:
        with patch(
            "app.summarizer.monotonic",
            side_effect=[0, 241],
        ):
            with self.assertRaisesRegex(
                TemporaryProcessingError,
                "Превышено время",
            ):
                self.summarizer.summarize("Текст лекции")

        self.client.complete.assert_not_called()


if __name__ == "__main__":
    unittest.main()