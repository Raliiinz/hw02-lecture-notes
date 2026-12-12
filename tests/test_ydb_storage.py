import unittest

from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import Mock

import ydb

from app.models import Job, JobStage, JobStatus
from app.ydb_storage import YdbJobRepository


class YdbJobRepositoryTest(unittest.TestCase):
    def setUp(self) -> None:
        self.pool = Mock()

        self.repository = YdbJobRepository(
            pool=self.pool,
            table_name="vvot02-tasks",
        )

        self.created_at = datetime(
            2026, 12, 12, 10, 0,
            tzinfo=timezone.utc,
        )

    def make_row(self, job_id: str = "job-1") -> dict:
        return {
            "id": job_id,
            "title": "Тестовая лекция",
            "video_url": "https://disk.yandex.ru/i/example",
            "created_at": self.created_at,
            "updated_at": self.created_at,
            "completed_at": None,
            "status": "QUEUED",
            "stage": "PREPARE",
            "pdf_key": None,
            "error_message": None,
        }

    def test_create_job(self) -> None:
        job = Job(
            title="Тестовая лекция",
            video_url="https://disk.yandex.ru/i/example",
        )

        self.repository.create(job)

        self.pool.execute_with_retries.assert_called_once()

        query, parameters = (
            self.pool.execute_with_retries.call_args.args
        )

        self.assertIn("INSERT INTO `vvot02-tasks`", query)
        self.assertEqual(parameters["$id"], job.id)
        self.assertEqual(parameters["$title"], job.title)
        self.assertEqual(parameters["$video_url"], job.video_url)
        self.assertEqual(parameters["$status"], "QUEUED")
        self.assertEqual(parameters["$stage"], "PREPARE")

        self.assertEqual(
            parameters["$created_at"],
            (job.created_at, ydb.PrimitiveType.Timestamp),
        )

    def test_get_existing_job(self) -> None:
        row = self.make_row()

        row["created_at"] = int(
            self.created_at.timestamp() * 1_000_000
        )

        self.pool.execute_with_retries.return_value = [
            SimpleNamespace(rows=[row])
        ]

        job = self.repository.get("job-1")

        self.assertIsNotNone(job)
        self.assertEqual(job.id, "job-1")
        self.assertEqual(job.title, "Тестовая лекция")
        self.assertEqual(job.status, JobStatus.QUEUED)
        self.assertEqual(job.stage, JobStage.PREPARE)
        self.assertEqual(job.created_at, self.created_at)

    def test_get_missing_job(self) -> None:
        self.pool.execute_with_retries.return_value = [
            SimpleNamespace(rows=[])
        ]

        job = self.repository.get("missing-job")

        self.assertIsNone(job)

    def test_list_all_jobs(self) -> None:
        self.pool.execute_with_retries.return_value = [
            SimpleNamespace(
                rows=[
                    self.make_row("job-2"),
                    self.make_row("job-1"),
                ]
            )
        ]

        jobs = self.repository.list_all()

        self.assertEqual(len(jobs), 2)
        self.assertEqual(jobs[0].id, "job-2")
        self.assertEqual(jobs[1].id, "job-1")

        query = (
            self.pool.execute_with_retries.call_args.args[0]
        )

        self.assertIn("ORDER BY created_at DESC", query)

    def test_invalid_table_name(self) -> None:
        with self.assertRaises(ValueError):
            YdbJobRepository(
                pool=self.pool,
                table_name="invalid table name",
            )


if __name__ == "__main__":
    unittest.main()