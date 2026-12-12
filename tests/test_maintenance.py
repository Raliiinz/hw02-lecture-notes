import unittest

from unittest.mock import Mock, call
from uuid import uuid4

from app.errors import (
    TemporaryProcessingError,
    QueuePublishError,
)
from app.job_state import YdbJobStateStore
from app.maintenance import Maintenance
from app.models import JobStage, JobStatus


class MaintenanceTest(unittest.TestCase):
    def setUp(self) -> None:
        self.job_id = str(uuid4())
        self.second_job_id = str(uuid4())

        self.state = Mock(spec=YdbJobStateStore)
        self.queue = Mock()
        self.storage = Mock()

        self.state.list_overdue.return_value = []
        self.state.list_recoverable.return_value = []
        self.state.list_cleanup_pending.return_value = []

        self.state.expire_overdue.return_value = True
        self.state.mark_cleaned.return_value = True

        self.storage.delete_job_temp.return_value = 3

        self.maintenance = Maintenance(
            state_store=self.state,
            queue=self.queue,
            storage=self.storage,
        )

    def test_expire_jobs(self) -> None:
        self.state.list_overdue.return_value = [
            self.job_id
        ]

        with self.assertLogs(
            "app.maintenance",
            level="WARNING",
        ):
            result = self.maintenance.expire_jobs()

        self.assertEqual(result, 1)

        self.state.expire_overdue.assert_called_once_with(
            self.job_id
        )

    def test_recover_jobs(self) -> None:
        self.state.list_recoverable.return_value = [
            (self.job_id, JobStage.PREPARE),
            (self.second_job_id, JobStage.POLL),
        ]

        recovered = self.maintenance.recover_jobs()

        self.assertEqual(recovered, 2)

        self.queue.enqueue.assert_has_calls([
            call(
                self.job_id,
                JobStage.PREPARE,
                delay_seconds=0,
            ),
            call(
                self.second_job_id,
                JobStage.POLL,
                delay_seconds=0,
            ),
        ])

    def test_recovery_failure(self) -> None:
        self.state.list_recoverable.return_value = [
            (self.job_id, JobStage.POLL),
            (self.second_job_id, JobStage.SUMMARIZE),
        ]

        self.queue.enqueue.side_effect = [
            QueuePublishError("Ошибка очереди"),
            None,
        ]

        with self.assertLogs(
            "app.maintenance",
            level="WARNING",
        ):
            recovered = self.maintenance.recover_jobs()

        self.assertEqual(recovered, 1)
        self.assertEqual(
            self.queue.enqueue.call_count,
            2,
        )

    def test_cleanup_jobs(self) -> None:
        self.state.list_cleanup_pending.return_value = [
            (self.job_id, JobStatus.COMPLETED)
        ]

        operations = Mock()

        operations.attach_mock(
            self.storage.delete_job_temp,
            "delete",
        )

        operations.attach_mock(
            self.state.mark_cleaned,
            "mark",
        )

        cleaned = self.maintenance.cleanup_jobs()

        self.assertEqual(cleaned, 1)

        self.assertEqual(
            operations.mock_calls,
            [
                call.delete(self.job_id),
                call.mark(self.job_id),
            ],
        )

    def test_cleanup_failure(self) -> None:
        self.state.list_cleanup_pending.return_value = [
            (self.job_id, JobStatus.COMPLETED)
        ]

        self.storage.delete_job_temp.side_effect = (
            TemporaryProcessingError(
                "Ошибка Object Storage."
            )
        )

        with self.assertLogs(
            "app.maintenance",
            level="WARNING",
        ):
            cleaned = self.maintenance.cleanup_jobs()

        self.assertEqual(cleaned, 0)
        self.state.mark_cleaned.assert_not_called()

    def test_run_order(self) -> None:
        result = self.maintenance.run()

        self.assertEqual(
            result,
            {
                "expired": 0,
                "recovered": 0,
                "cleaned": 0,
            },
        )

        self.assertEqual(
            self.state.mock_calls,
            [
                call.list_overdue(),
                call.list_recoverable(),
                call.list_cleanup_pending(),
            ],
        )

    def test_cleanup_failed_job_pdf(self) -> None:
        self.state.list_cleanup_pending.return_value = [
            (self.job_id, JobStatus.ERROR)
        ]

        self.assertEqual(
            self.maintenance.cleanup_jobs(),
            1,
        )

        self.storage.delete_failed_pdf.assert_called_once_with(
            self.job_id
        )

    def test_run_with_dead_letter_queue(self) -> None:
        self.maintenance.dead_letter = Mock()
        self.maintenance.dead_letter.drain.return_value = 2

        result = self.maintenance.run()

        self.assertEqual(
            result["dead_letters"],
            2,
        )

if __name__ == "__main__":
    unittest.main()