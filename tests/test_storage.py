import io
import tempfile
import unittest
from uuid import uuid4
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

    def test_upload_pdf(self) -> None:
        job_id = str(uuid4())

        with tempfile.TemporaryDirectory() as directory:
            file = Path(directory) / "lecture.pdf"

            file.write_bytes(b"%PDF-test")

            key = self.storage.upload_pdf(
                file_path=file,
                job_id=job_id,
            )

        self.assertEqual(
            key,
            f"results/{job_id}.pdf",
        )

        arguments = self.client.put_object.call_args

        self.assertEqual(
            arguments.kwargs["Key"],
            key,
        )

        self.assertEqual(
            arguments.kwargs["ContentType"],
            "application/pdf",
        )

    def test_create_download_url(self) -> None:
        key = f"results/{uuid4()}.pdf"

        self.client.generate_presigned_url.return_value = (
            "https://example.com/signed-url"
        )

        url = self.storage.create_download_url(key)

        self.assertEqual(
            url,
            "https://example.com/signed-url",
        )

        self.client.generate_presigned_url.assert_called_once_with(
            ClientMethod="get_object",
            Params={
                "Bucket": "test-bucket",
                "Key": key,
                "ResponseContentDisposition": (
                    'attachment; filename="lecture-notes.pdf"'
                ),
            },
            ExpiresIn=300,
            HttpMethod="GET",
        )

    def test_download_url_for_temporary_file(self) -> None:
        with self.assertRaises(ValueError):
            self.storage.create_download_url(
                "temp/job-1/audio/part_000.ogg"
            )

        self.client.generate_presigned_url.assert_not_called()

    def test_object_exists(self) -> None:
        self.assertTrue(
            self.storage.object_exists("temp/test.txt")
        )

        self.client.head_object.assert_called_once_with(
            Bucket="test-bucket",
            Key="temp/test.txt",
        )

    def test_object_does_not_exist(self) -> None:
        from botocore.exceptions import ClientError

        self.client.head_object.side_effect = ClientError(
            {"Error": {"Code": "404"}},
            "HeadObject",
        )

        self.assertFalse(
            self.storage.object_exists("temp/missing.txt")
        )

    def test_object_exists_access_denied(self) -> None:
        from botocore.exceptions import ClientError
        from app.errors import TemporaryProcessingError

        self.client.head_object.side_effect = ClientError(
            {"Error": {"Code": "403"}},
            "HeadObject",
        )

        with self.assertRaises(TemporaryProcessingError):
            self.storage.object_exists("temp/test.txt")

    def test_delete_job_temp(self) -> None:
        job_id = str(uuid4())
        prefix = f"temp/{job_id}/"

        self.client.list_objects_v2.side_effect = [
            {
                "Contents": [
                    {"Key": f"{prefix}video.mp4"},
                    {"Key": f"{prefix}summary.txt"},
                ],
            },
            {},
        ]

        deleted = self.storage.delete_job_temp(job_id)

        self.assertEqual(deleted, 2)

        for arguments in (
            self.client.list_objects_v2.call_args_list
        ):
            self.assertEqual(
                arguments.kwargs["Prefix"],
                prefix,
            )

        deleted_keys = [
            arguments.kwargs["Key"]
            for arguments in (
                self.client.delete_object.call_args_list
            )
        ]

        self.assertEqual(
            deleted_keys,
            [
                f"{prefix}video.mp4",
                f"{prefix}summary.txt",
            ],
        )

    def test_delete_empty_job_temp(self) -> None:
        self.client.list_objects_v2.return_value = {}

        deleted = self.storage.delete_job_temp(
            str(uuid4())
        )

        self.assertEqual(deleted, 0)
        self.client.delete_object.assert_not_called()

    def test_delete_job_temp_wrong_prefix(self) -> None:
        from app.errors import PermanentProcessingError

        job_id = str(uuid4())

        self.client.list_objects_v2.return_value = {
            "Contents": [
                {"Key": f"results/{job_id}.pdf"}
            ],
        }

        with self.assertRaises(PermanentProcessingError):
            self.storage.delete_job_temp(job_id)

        self.client.delete_object.assert_not_called()

    def test_delete_job_temp_failure(self) -> None:
        from botocore.exceptions import ClientError
        from app.errors import TemporaryProcessingError

        job_id = str(uuid4())

        self.client.list_objects_v2.return_value = {
            "Contents": [
                {"Key": f"temp/{job_id}/video.mp4"}
            ],
        }

        self.client.delete_object.side_effect = (
            ClientError(
                {"Error": {"Code": "503"}},
                "DeleteObject",
            )
        )

        with self.assertRaises(TemporaryProcessingError):
            self.storage.delete_job_temp(job_id)

    def test_delete_failed_pdf(self) -> None:
        job_id = str(uuid4())

        self.storage.delete_failed_pdf(job_id)

        self.client.delete_object.assert_called_once_with(
            Bucket="test-bucket",
            Key=f"results/{job_id}.pdf",
        )

if __name__ == "__main__":
    unittest.main()
