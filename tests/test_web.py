import base64
import unittest
from unittest.mock import patch

from app.errors import QueuePublishError
from datetime import datetime, timezone
from urllib.parse import urlencode

from app.local_storage import InMemoryJobRepository, InMemoryJobQueue
from app.models import Job, JobStatus
from app.web import WebApp


class WebAppTest(unittest.TestCase):
    def setUp(self) -> None:
        self.repository = InMemoryJobRepository()
        self.queue = InMemoryJobQueue()
        self.app = WebApp(self.repository, self.queue)

    def submit_job(
        self,
        title: str,
        video_url: str,
    ) -> dict:
        return self.app.handle({
            "httpMethod": "POST",
            "path": "/jobs",
            "body": urlencode({
                "title": title,
                "video_url": video_url,
            }),
        })

    def test_home_page(self) -> None:
        response = self.app.handle({
            "httpMethod": "GET",
            "path": "/",
        })

        self.assertEqual(response["statusCode"], 200)
        self.assertIn("Название лекции", response["body"])
        self.assertIn("Ссылка на видео", response["body"])

    def test_create_job(self) -> None:
        response = self.submit_job(
            "ВвОТ: Лекция № 1",
            "https://disk.yandex.ru/i/example",
        )

        self.assertEqual(response["statusCode"], 303)
        self.assertEqual(response["headers"]["Location"], "/jobs")

        jobs = self.repository.list_all()

        self.assertEqual(len(jobs), 1)
        self.assertEqual(jobs[0].title, "ВвОТ: Лекция № 1")
        self.assertEqual(jobs[0].status, JobStatus.QUEUED)
        self.assertTrue(jobs[0].id)

        self.assertEqual(
            self.queue.list_messages(),
            [{"job_id": jobs[0].id, "stage": "PREPARE"}],
        )

    def test_invalid_url_creates_job(self) -> None:
        response = self.submit_job("Лекция", "invalid-url")

        self.assertEqual(response["statusCode"], 303)
        self.assertEqual(len(self.repository.list_all()), 1)
        self.assertEqual(len(self.queue.list_messages()), 1)

    def test_empty_title(self) -> None:
        response = self.submit_job("", "https://disk.yandex.ru/i/example")

        self.assertEqual(response["statusCode"], 400)
        self.assertEqual(len(self.repository.list_all()), 0)
        self.assertEqual(len(self.queue.list_messages()), 0)

    def test_empty_video_url(self) -> None:
        response = self.submit_job("Лекция", "")

        self.assertEqual(response["statusCode"], 400)
        self.assertEqual(len(self.repository.list_all()), 0)
        self.assertEqual(len(self.queue.list_messages()), 0)

    def test_whitespace_fields(self) -> None:
        response = self.submit_job("   ", "   ")

        self.assertEqual(response["statusCode"], 400)
        self.assertEqual(len(self.repository.list_all()), 0)

    def test_jobs_sorted_by_creation_date(self) -> None:
        older_job = Job(
            title="Первая лекция",
            video_url="https://disk.yandex.ru/i/first",
            created_at=datetime(2026, 12, 12, 10, 0, tzinfo=timezone.utc),
        )

        newer_job = Job(
            title="Вторая лекция",
            video_url="https://disk.yandex.ru/i/second",
            created_at=datetime(2026, 12, 12, 11, 0, tzinfo=timezone.utc),
        )

        self.repository.create(older_job)
        self.repository.create(newer_job)

        response = self.app.handle({
            "httpMethod": "GET",
            "path": "/jobs",
        })

        self.assertEqual(response["statusCode"], 200)
        self.assertLess(
            response["body"].index("Вторая лекция"),
            response["body"].index("Первая лекция"),
        )
        self.assertIn("В очереди", response["body"])

    def test_multiple_jobs(self) -> None:
        self.submit_job("Лекция 1", "invalid-url-1")
        self.submit_job("Лекция 2", "invalid-url-2")

        jobs = self.repository.list_all()

        self.assertEqual(len(jobs), 2)
        self.assertNotEqual(jobs[0].id, jobs[1].id)
        self.assertEqual(len(self.queue.list_messages()), 2)

    def test_base64_request_body(self) -> None:
        body = urlencode({
            "title": "Лекция",
            "video_url": "https://disk.yandex.ru/i/example",
        })

        response = self.app.handle({
            "httpMethod": "POST",
            "path": "/jobs",
            "body": base64.b64encode(body.encode()).decode(),
            "isBase64Encoded": True,
        })

        self.assertEqual(response["statusCode"], 303)
        self.assertEqual(len(self.repository.list_all()), 1)

    def test_error_message_displayed(self) -> None:
        job = Job(
            title="Лекция",
            video_url="invalid-url",
            status=JobStatus.ERROR,
            error_message="Некорректная ссылка на видеофайл",
        )

        self.repository.create(job)

        response = self.app.handle({
            "httpMethod": "GET",
            "path": "/jobs",
        })

        self.assertIn("Некорректная ссылка на видеофайл", response["body"])
        self.assertNotIn("Скачать PDF", response["body"])

    def test_download_unfinished_job(self) -> None:
        self.submit_job("Лекция", "invalid-url")
        job = self.repository.list_all()[0]

        response = self.app.handle({
            "httpMethod": "GET",
            "path": f"/jobs/{job.id}/download",
        })

        self.assertEqual(response["statusCode"], 404)

    def test_unknown_route(self) -> None:
        response = self.app.handle({
            "httpMethod": "GET",
            "path": "/unknown",
        })

        self.assertEqual(response["statusCode"], 404)

    def test_queue_failure_preserves_job(self) -> None:
        with patch.object(
            self.queue,
            "enqueue",
            side_effect=QueuePublishError("Очередь недоступна"),
        ):
            with self.assertLogs("app.web", level="WARNING"):
                response = self.submit_job(
                    "Тестовая лекция",
                    "invalid-url",
                )

        self.assertEqual(response["statusCode"], 303)

        jobs = self.repository.list_all()

        self.assertEqual(len(jobs), 1)
        self.assertEqual(jobs[0].status, JobStatus.QUEUED)
        self.assertEqual(len(self.queue.list_messages()), 0)


if __name__ == "__main__":
    unittest.main()