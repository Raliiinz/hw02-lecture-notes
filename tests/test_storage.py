import io
import tempfile
import unittest

from pathlib import Path
from unittest.mock import Mock

from botocore.exceptions import ClientError

from app.errors import TemporaryProcessingError
from app.storage import ObjectStorage


class ObjectStorageTest(unittest.TestCase):
    def setUp(self) -> None:
        self.client = Mock()

        self.storage = ObjectStorage(
            client=self.client,
            bucket_name="test-bucket",
        )

    def test_object_uri(self) -> None:
        uri = self.storage.object_uri(
            "temp/job-1/audio/part_000.ogg"
        )

        self.assertEqual(
            uri,
            "https://storage.yandexcloud.net/"
            "test-bucket/temp/job-1/audio/part_000.ogg",
        )

    def test_upload_file(self) -> None:
        def check_upload(**kwargs):
            self.assertEqual(
                kwargs["Bucket"],
                "test-bucket",
            )

            self.assertEqual(
                kwargs["Key"],
                "temp/job-1/audio/part_000.ogg",
            )

            self.assertEqual(
                kwargs["ContentType"],
                "audio/ogg",
            )

            self.assertEqual(
                kwargs["Body"].read(),
                b"test audio",
            )

        self.client.put_object.side_effect = check_upload

        with tempfile.TemporaryDirectory() as directory:
            file = Path(directory) / "audio.ogg"
            file.write_bytes(b"test audio")

            uri = self.storage.upload_file(
                file_path=file,
                key="temp/job-1/audio/part_000.ogg",
                content_type="audio/ogg",
            )

        self.client.put_object.assert_called_once()

        self.assertEqual(
            uri,
            self.storage.object_uri(
                "temp/job-1/audio/part_000.ogg"
            ),
        )

    def test_upload_text(self) -> None:
        self.storage.upload_text(
            "Текст лекции",
            "temp/job-1/transcript.txt",
        )

        self.client.put_object.assert_called_once_with(
            Bucket="test-bucket",
            Key="temp/job-1/transcript.txt",
            Body="Текст лекции".encode("utf-8"),
            ContentType="text/plain; charset=utf-8",
        )

    def test_read_text(self) -> None:
        self.client.get_object.return_value = {
            "Body": io.BytesIO(
                "Распознанный текст".encode("utf-8")
            ),
        }

        text = self.storage.read_text(
            "temp/job-1/transcript.txt"
        )

        self.assertEqual(text, "Распознанный текст")

        self.client.get_object.assert_called_once_with(
            Bucket="test-bucket",
            Key="temp/job-1/transcript.txt",
        )

    def test_storage_error(self) -> None:
        self.client.put_object.side_effect = ClientError(
            {
                "Error": {
                    "Code": "ServiceUnavailable",
                    "Message": "Storage is unavailable",
                },
            },
            "PutObject",
        )

        with self.assertRaises(TemporaryProcessingError):
            self.storage.upload_text(
                "Текст лекции",
                "temp/job-1/transcript.txt",
            )


if __name__ == "__main__":
    unittest.main()