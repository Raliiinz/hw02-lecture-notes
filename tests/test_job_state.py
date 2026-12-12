import json
import unittest

from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import Mock
from uuid import uuid4

from app.job_state import (
    JobLease,
    YdbJobStateStore,
)
from app.models import JobStage, JobStatus


class YdbJobStateStoreTest(unittest.TestCase):
    def setUp(self) -> None:
        self.pool = Mock()

        self.store = YdbJobStateStore(
            pool=self.pool,
            table_name="test-tasks",
        )

        self.lease = JobLease(
            id=str(uuid4()),
            title="Облачные технологии",
            video_url="https://disk.yandex.ru/i/example",
            stage=JobStage.PREPARE,
            lease_token="lease-1",
            attempt_count=0,
            operation_ids=(),
        )

        self.pool.execute_with_retries.return_value = [
            SimpleNamespace(
                rows=[{"id": self.lease.id}]
            )
        ]

    def query_and_parameters(self):
        arguments = (
            self.pool.execute_with_retries.call_args
        )

        return arguments.args

    def test_claim_job(self) -> None:
        self.pool.execute_with_retries.return_value = [
            SimpleNamespace(
                rows=[{
                    "id": self.lease.id,
                    "title": self.lease.title,
                    "video_url": self.lease.video_url,
                    "stage": "PREPARE",
                    "lease_token": "lease-1",
                    "attempt_count": 1,
                    "operation_ids": '["operation-1"]',
                }]
            )
        ]

        lease = self.store.claim(
            self.lease.id,
            JobStage.PREPARE,
        )

        self.assertIsNotNone(lease)
        self.assertEqual(lease.id, self.lease.id)
        self.assertEqual(lease.stage, JobStage.PREPARE)
        self.assertEqual(lease.attempt_count, 1)

        self.assertEqual(
            lease.operation_ids,
            ("operation-1",),
        )

        query, parameters = (
            self.query_and_parameters()
        )

        self.assertIn("UPDATE `test-tasks`", query)
        self.assertIn('status = "PROCESSING"u', query)
        self.assertIn("lease_until <= $now", query)
        self.assertIn("next_attempt_at <= $now", query)
        self.assertIn("AND stage = $stage", query)
        self.assertIn("RETURNING", query)

        self.assertEqual(
            parameters["$id"].value,
            self.lease.id,
        )

        self.assertEqual(
            parameters["$stage"].value,
            "PREPARE",
        )

    def test_claim_unavailable_job(self) -> None:
        self.pool.execute_with_retries.return_value = [
            SimpleNamespace(rows=[])
        ]

        lease = self.store.claim(
            self.lease.id,
            JobStage.PREPARE,
        )

        self.assertIsNone(lease)

    def test_invalid_table_name(self) -> None:
        with self.assertRaises(ValueError):
            YdbJobStateStore(
                self.pool,
                "invalid;table",
            )

    def test_save_operations(self) -> None:
        operations = [
            "operation-1",
            "operation-2",
        ]

        self.assertTrue(
            self.store.save_operations(
                self.lease,
                operations,
            )
        )

        query, parameters = (
            self.query_and_parameters()
        )

        self.assertIn(
            "operation_ids = $operations",
            query,
        )

        self.assertEqual(
            json.loads(
                parameters["$operations"].value
            ),
            operations,
        )

        self.assertEqual(
            parameters["$token"].value,
            self.lease.lease_token,
        )

    def test_save_operations_wrong_stage(self) -> None:
        lease = replace(
            self.lease,
            stage=JobStage.POLL,
        )

        with self.assertRaises(ValueError):
            self.store.save_operations(
                lease,
                ["operation-1"],
            )

        self.pool.execute_with_retries.assert_not_called()

    def test_advance_stage(self) -> None:
        self.assertTrue(
            self.store.advance(
                self.lease,
                JobStage.POLL,
            )
        )

        query, parameters = (
            self.query_and_parameters()
        )

        self.assertIn("stage = $next_stage", query)
        self.assertIn("attempt_count = 0u", query)
        self.assertIn("lease_token = NULL", query)
        self.assertIn("lease_until = NULL", query)

        self.assertEqual(
            parameters["$next_stage"].value,
            "POLL",
        )

    def test_invalid_stage_transition(self) -> None:
        with self.assertRaises(ValueError):
            self.store.advance(
                self.lease,
                JobStage.GENERATE_PDF,
            )

        self.pool.execute_with_retries.assert_not_called()

    def test_poll_reschedule(self) -> None:
        self.assertTrue(
            self.store.reschedule(
                self.lease,
                delay_seconds=10,
            )
        )

        query, _ = self.query_and_parameters()

        self.assertIn(
            "attempt_count = COALESCE(attempt_count, 0u)",
            query,
        )

        self.assertNotIn("+ 1u", query)
        self.assertIn('Interval("PT10S")', query)

    def test_failure_reschedule(self) -> None:
        self.assertTrue(
            self.store.reschedule(
                self.lease,
                delay_seconds=30,
                count_failure=True,
            )
        )

        query, _ = self.query_and_parameters()

        self.assertIn(
            "COALESCE(attempt_count, 0u) + 1u",
            query,
        )

        self.assertIn('Interval("PT30S")', query)

    def test_invalid_delay(self) -> None:
        for delay in (-1, 901):
            with self.subTest(delay=delay):
                with self.assertRaises(ValueError):
                    self.store.reschedule(
                        self.lease,
                        delay_seconds=delay,
                    )

        self.pool.execute_with_retries.assert_not_called()

    def test_complete_job(self) -> None:
        lease = replace(
            self.lease,
            stage=JobStage.GENERATE_PDF,
        )

        key = f"results/{lease.id}.pdf"

        self.assertTrue(
            self.store.complete(lease, key)
        )

        query, parameters = (
            self.query_and_parameters()
        )

        self.assertIn('status = "COMPLETED"u', query)
        self.assertIn("cleanup_pending = true", query)
        self.assertIn("completed_at = $now", query)
        self.assertIn("lease_token = NULL", query)

        self.assertEqual(
            parameters["$pdf_key"].value,
            key,
        )

    def test_complete_with_wrong_pdf_key(self) -> None:
        lease = replace(
            self.lease,
            stage=JobStage.GENERATE_PDF,
        )

        with self.assertRaises(ValueError):
            self.store.complete(
                lease,
                "results/another-job.pdf",
            )

        self.pool.execute_with_retries.assert_not_called()

    def test_fail_job(self) -> None:
        message = "Видеофайл не содержит аудиодорожку."

        self.assertTrue(
            self.store.fail(
                self.lease,
                message,
            )
        )

        query, parameters = (
            self.query_and_parameters()
        )

        self.assertIn('status = "ERROR"u', query)
        self.assertIn("cleanup_pending = true", query)
        self.assertIn("completed_at = $now", query)

        self.assertEqual(
            parameters["$error_message"].value,
            message,
        )

    def test_lost_lease(self) -> None:
        self.pool.execute_with_retries.return_value = [
            SimpleNamespace(rows=[])
        ]

        result = self.store.advance(
            self.lease,
            JobStage.POLL,
        )

        self.assertFalse(result)

        query, parameters = (
            self.query_and_parameters()
        )

        self.assertIn("lease_token = $token", query)
        self.assertIn("lease_until > $now", query)

        self.assertEqual(
            parameters["$token"].value,
            self.lease.lease_token,
        )

    def test_list_overdue(self) -> None:
        self.pool.execute_with_retries.return_value = [
            SimpleNamespace(
                rows=[{"id": self.lease.id}]
            )
        ]

        self.assertEqual(
            self.store.list_overdue(),
            [self.lease.id],
        )

        query, _ = self.query_and_parameters()

        self.assertIn('Interval("PT780S")', query)
        self.assertIn("created_at <=", query)

    def test_expire_overdue(self) -> None:
        self.assertTrue(
            self.store.expire_overdue(self.lease.id)
        )

        query, parameters = (
            self.query_and_parameters()
        )

        self.assertIn('status = "ERROR"u', query)
        self.assertIn("cleanup_pending = true", query)
        self.assertIn("completed_at = $now", query)

        # Активная блокировка должна сохраниться.
        self.assertNotIn("lease_until = NULL", query)
        self.assertNotIn("lease_token = NULL", query)

        self.assertEqual(
            parameters["$id"].value,
            self.lease.id,
        )

    def test_expire_already_completed(self) -> None:
        self.pool.execute_with_retries.return_value = [
            SimpleNamespace(rows=[])
        ]

        self.assertFalse(
            self.store.expire_overdue(self.lease.id)
        )

    def test_list_recoverable(self) -> None:
        self.pool.execute_with_retries.return_value = [
            SimpleNamespace(
                rows=[{
                    "id": self.lease.id,
                    "stage": "POLL",
                }]
            )
        ]

        self.assertEqual(
            self.store.list_recoverable(),
            [(self.lease.id, JobStage.POLL)],
        )

        query, _ = self.query_and_parameters()

        self.assertIn("lease_until <= $now", query)
        self.assertIn("next_attempt_at <= $now", query)
        self.assertIn("created_at >", query)

    def test_list_cleanup_pending(self) -> None:
        self.pool.execute_with_retries.return_value = [
            SimpleNamespace(
                rows=[{
                    "id": self.lease.id,
                    "status": "COMPLETED",
                }]
            )
        ]

        self.assertEqual(
            self.store.list_cleanup_pending(),
            [(self.lease.id, JobStatus.COMPLETED)],
        )

        query, _ = self.query_and_parameters()

        self.assertIn(
            'status IN ("COMPLETED"u, "ERROR"u)',
            query,
        )

        self.assertIn("cleanup_pending = true", query)
        self.assertIn("lease_until <= $now", query)

    def test_mark_cleaned(self) -> None:
        self.assertTrue(
            self.store.mark_cleaned(self.lease.id)
        )

        query, parameters = (
            self.query_and_parameters()
        )

        self.assertIn(
            "cleanup_pending = false",
            query,
        )

        self.assertIn("lease_until = NULL", query)

        self.assertNotIn("DELETE FROM", query)

        self.assertEqual(
            parameters["$id"].value,
            self.lease.id,
        )

if __name__ == "__main__":
    unittest.main()
