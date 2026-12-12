import json
import unittest

from unittest.mock import Mock, patch
from uuid import uuid4

from app.dead_letter import DeadLetterQueue
from app.errors import TemporaryProcessingError
from app.handlers import (
    download_pdf,
    process_worker_event,
    web_handler,
    maintenance_handler,
)
from app.messages import decode_job_message
from app.models import Job, JobStage, JobStatus


class HandlersTest(unittest.TestCase):
    def setUp(self) -> None:
        self.job = Job(
            title="ВвОТ: Лекция № 1",
            video_url="https://disk.yandex.ru/i/example",
        )

        self.worker = Mock()

    def make_event(self, body):
        return {
            "messages": [
                {
                    "details": {
                        "message": {
                            "body": body
                        }
                    }
                }
            ]
        }

    def test_decode_message(self) -> None:
        body = json.dumps({
            "job_id": self.job.id,
            "stage": "PREPARE",
        })

        self.assertEqual(
            decode_job_message(body),
            (self.job.id, JobStage.PREPARE),
        )

    def test_decode_invalid_message(self) -> None:
        for body in (
            "invalid-json",
            "[]",
            "{}",
            '{"job_id": "invalid", "stage": "POLL"}',
        ):
            with self.subTest(body=body):
                with self.assertRaises(ValueError):
                    decode_job_message(body)

    def test_worker_event(self) -> None:
        event = self.make_event(
            json.dumps({
                "job_id": self.job.id,
                "stage": "POLL",
            })
        )

        result = process_worker_event(
            event,
            self.worker,
        )

        self.assertEqual(
            result,
            {"processed": 1},
        )

        self.worker.process.assert_called_once_with(
            self.job.id,
            JobStage.POLL,
        )

    def test_worker_invalid_event(self) -> None:
        event = self.make_event("invalid-json")

        with self.assertRaises(ValueError):
            process_worker_event(
                event,
                self.worker,
            )

        self.worker.process.assert_not_called()

    @patch("app.handlers.get_storage")
    @patch("app.handlers.get_repository")
    def test_completed_download(
        self,
        repository,
        storage,
    ) -> None:
        self.job.status = JobStatus.COMPLETED
        self.job.pdf_key = (
            f"results/{self.job.id}.pdf"
        )

        repository.return_value.get.return_value = self.job

        storage.return_value.create_download_url.return_value = (
            "https://example.com/signed"
        )

        response = web_handler(
            {
                "httpMethod": "GET",
                "path": f"/jobs/{self.job.id}/download",
            },
            None,
        )

        self.assertEqual(
            response["statusCode"],
            302,
        )

        self.assertEqual(
            response["headers"]["Location"],
            "https://example.com/signed",
        )

    @patch("app.handlers.get_storage")
    @patch("app.handlers.get_repository")
    def test_unfinished_download(
        self,
        repository,
        storage,
    ) -> None:
        repository.return_value.get.return_value = self.job

        response = download_pdf(self.job.id)

        self.assertEqual(
            response["statusCode"],
            404,
        )

        storage.assert_not_called()

    @patch("app.handlers.get_storage")
    @patch("app.handlers.get_repository")
    def test_download_temporary_error(
        self,
        repository,
        storage,
    ) -> None:
        self.job.status = JobStatus.COMPLETED
        self.job.pdf_key = (
            f"results/{self.job.id}.pdf"
        )

        repository.return_value.get.return_value = self.job

        storage.return_value.create_download_url.side_effect = (
            TemporaryProcessingError("Ошибка")
        )

        response = download_pdf(self.job.id)

        self.assertEqual(
            response["statusCode"],
            503,
        )

    @patch("app.handlers.get_web_app")
    def test_web_handler_delegation(
        self,
        web_app,
    ) -> None:
        event = {
            "httpMethod": "GET",
            "path": "/jobs",
        }

        web_app.return_value.handle.return_value = {
            "statusCode": 200
        }

        response = web_handler(event, None)

        self.assertEqual(
            response["statusCode"],
            200,
        )

        web_app.return_value.handle.assert_called_once_with(
            event
        )

    @patch("app.handlers.get_maintenance")
    def test_maintenance_handler(
        self,
        maintenance,
    ) -> None:
        maintenance.return_value.run.return_value = {
            "expired": 1,
            "cleaned": 1,
        }

        self.assertEqual(
            maintenance_handler({}, None),
            {"expired": 1, "cleaned": 1},
        )


class DeadLetterQueueTest(unittest.TestCase):
    def test_drain(self) -> None:
        client = Mock()

        client.receive_message.return_value = {
            "Messages": [
                {
                    "Body": json.dumps({
                        "job_id": str(uuid4()),
                        "stage": "PREPARE",
                    }),
                    "ReceiptHandle": "receipt-1",
                },
                {
                    "Body": "invalid-json",
                    "ReceiptHandle": "receipt-2",
                },
            ]
        }

        queue = DeadLetterQueue(
            client,
            "test-dlq",
        )

        with self.assertLogs(
            "app.dead_letter",
            level="WARNING",
        ):
            self.assertEqual(queue.drain(), 2)

        self.assertEqual(
            client.delete_message.call_count,
            2,
        )

    def test_empty_dlq(self) -> None:
        client = Mock()
        client.receive_message.return_value = {}

        queue = DeadLetterQueue(
            client,
            "test-dlq",
        )

        self.assertEqual(queue.drain(), 0)
        client.delete_message.assert_not_called()


if __name__ == "__main__":
    unittest.main()