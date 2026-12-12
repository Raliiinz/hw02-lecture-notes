import json
import unittest

from unittest.mock import Mock

import requests

from app.errors import (
    PermanentProcessingError,
    TemporaryProcessingError,
)
from app.speechkit import (
    SpeechKitClient,
    RECOGNIZE_URL,
    OPERATION_URL,
    RESULT_URL,
)


class SpeechKitClientTest(unittest.TestCase):
    def setUp(self) -> None:
        self.session = Mock()

        self.client = SpeechKitClient(
            folder_id="test-folder",
            token_provider=lambda: "test-token",
            session=self.session,
        )

        self.audio_uri = (
            "https://storage.yandexcloud.net/"
            "test-bucket/temp/job-1/audio/part_000.ogg"
        )

    def make_response(
        self,
        data=None,
        status_code=200,
        text="",
    ):
        response = Mock()
        response.status_code = status_code
        response.json.return_value = data
        response.text = text

        return response

    @staticmethod
    def make_final(index, start_time, text):
        return {
            "result": {
                "audioCursors": {
                    "finalIndex": str(index),
                },
                "final": {
                    "alternatives": [{
                        "text": text,
                        "startTimeMs": str(start_time),
                    }],
                },
            },
        }

    def test_start_recognition(self) -> None:
        self.session.request.return_value = self.make_response(
            data={"id": "operation-1", "done": False},
        )

        operation_id = self.client.start_recognition(
            self.audio_uri
        )

        self.assertEqual(operation_id, "operation-1")

        arguments = self.session.request.call_args

        self.assertEqual(
            arguments.args,
            ("POST", RECOGNIZE_URL),
        )

        self.assertEqual(
            arguments.kwargs["headers"]["Authorization"],
            "Bearer test-token",
        )

        self.assertEqual(
            arguments.kwargs["headers"]["x-folder-id"],
            "test-folder",
        )

        payload = arguments.kwargs["json"]

        self.assertEqual(payload["uri"], self.audio_uri)

        model = payload["recognitionModel"]

        self.assertEqual(model["model"], "general")

        self.assertEqual(
            model["audioFormat"]["containerAudio"]
            ["containerAudioType"],
            "OGG_OPUS",
        )

        self.assertEqual(
            model["languageRestriction"]["languageCode"],
            ["auto"],
        )

    def test_missing_operation_id(self) -> None:
        self.session.request.return_value = self.make_response(
            data={},
        )

        with self.assertRaises(TemporaryProcessingError):
            self.client.start_recognition(self.audio_uri)

    def test_operation_pending(self) -> None:
        self.session.request.return_value = self.make_response(
            data={"id": "operation-1", "done": False},
        )

        self.assertFalse(
            self.client.is_done("operation-1")
        )

    def test_operation_completed(self) -> None:
        self.session.request.return_value = self.make_response(
            data={"id": "operation-1", "done": True},
        )

        self.assertTrue(
            self.client.is_done("operation-1")
        )

        self.assertEqual(
            self.session.request.call_args.args,
            ("GET", f"{OPERATION_URL}/operation-1"),
        )

    def test_operation_failed(self) -> None:
        self.session.request.return_value = self.make_response(
            data={
                "done": True,
                "error": {
                    "code": 3,
                    "message": "Invalid audio",
                },
            },
        )

        with self.assertRaises(PermanentProcessingError):
            self.client.is_done("operation-1")

    def test_get_recognition(self) -> None:
        message = self.make_final(
            0, 0, "Облачные технологии",
        )

        self.session.request.return_value = self.make_response(
            text=json.dumps(message),
        )

        transcript = self.client.get_recognition(
            "operation-1"
        )

        self.assertEqual(
            transcript,
            "Облачные технологии",
        )

        arguments = self.session.request.call_args

        self.assertEqual(
            arguments.args,
            ("GET", RESULT_URL),
        )

        self.assertEqual(
            arguments.kwargs["params"],
            {"operation_id": "operation-1"},
        )

    def test_transcript_order(self) -> None:
        first = self.make_final(
            0, 0, "Первая фраза.",
        )

        second = self.make_final(
            1, 2000, "Вторая фраза.",
        )

        raw = (
            json.dumps(second)
            + "\n"
            + json.dumps(first)
        )

        self.assertEqual(
            self.client.parse_transcript(raw),
            "Первая фраза. Вторая фраза.",
        )

    def test_normalized_text_without_duplicates(self) -> None:
        final = self.make_final(
            0, 0, "сегодня двенадцатое декабря",
        )

        refinement = {
            "result": {
                "finalRefinement": {
                    "finalIndex": "0",
                    "normalizedText": {
                        "alternatives": [{
                            "text": "Сегодня 12 декабря.",
                            "startTimeMs": "0",
                        }],
                    },
                },
            },
        }

        raw = (
            json.dumps(final)
            + "\n"
            + json.dumps(refinement)
        )

        self.assertEqual(
            self.client.parse_transcript(raw),
            "Сегодня 12 декабря.",
        )

    def test_empty_transcript(self) -> None:
        raw = json.dumps({
            "result": {
                "statusCode": {"codeType": "CLOSED"}
            },
        })

        self.assertEqual(
            self.client.parse_transcript(raw),
            "",
        )

    def test_invalid_response(self) -> None:
        with self.assertRaises(TemporaryProcessingError):
            self.client.parse_transcript("invalid-json")

    def test_temporary_http_error(self) -> None:
        for status in (429, 500, 503):
            with self.subTest(status=status):
                self.session.request.return_value = (
                    self.make_response(status_code=status)
                )

                with self.assertRaises(TemporaryProcessingError):
                    self.client.start_recognition(
                        self.audio_uri
                    )

    def test_network_timeout(self) -> None:
        self.session.request.side_effect = requests.Timeout()

        with self.assertRaises(TemporaryProcessingError):
            self.client.start_recognition(self.audio_uri)

    def test_permission_denied(self) -> None:
        self.session.request.return_value = self.make_response(
            status_code=403,
        )

        with self.assertRaisesRegex(
            PermanentProcessingError,
            "Недостаточно прав",
        ):
            self.client.start_recognition(self.audio_uri)


if __name__ == "__main__":
    unittest.main()