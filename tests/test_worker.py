import json
import unittest

from pathlib import Path
from unittest.mock import Mock, call
from uuid import uuid4

from app.errors import (
    PermanentProcessingError,
    TemporaryProcessingError,
    QueuePublishError,
)
from app.job_state import JobLease, YdbJobStateStore
from app.models import JobStage
from app.worker import Worker


class WorkerTest(unittest.TestCase):
    def setUp(self) -> None:
        self.job_id = str(uuid4())
        self.prefix = f"temp/{self.job_id}/"

        self.state = Mock(spec=YdbJobStateStore)
        self.queue = Mock()
        self.storage = Mock()
        self.disk = Mock()
        self.audio = Mock()
        self.speechkit = Mock()
        self.summarizer = Mock()
        self.pdf = Mock()

        self.state.save_operations.return_value = True
        self.state.advance.return_value = True
        self.state.reschedule.return_value = True
        self.state.complete.return_value = True
        self.state.fail.return_value = True

        self.storage.object_exists.return_value = False

        self.storage.object_uri.side_effect = (
            lambda key: f"https://storage.example/{key}"
        )

        self.storage.upload_pdf.return_value = (
            f"results/{self.job_id}.pdf"
        )

        self.audio.extract.side_effect = (
            lambda video, output: [
                Path(output) / "part_000.ogg",
                Path(output) / "part_001.ogg",
            ]
        )

        self.speechkit.start_recognition.side_effect = [
            "operation-1",
            "operation-2",
        ]

        self.speechkit.is_done.return_value = True

        self.worker = Worker(
            state_store=self.state,
            queue=self.queue,
            storage=self.storage,
            disk=self.disk,
            audio=self.audio,
            speechkit=self.speechkit,
            summarizer=self.summarizer,
            pdf_generator=self.pdf,
        )

    def make_lease(
        self,
        stage: JobStage,
        attempts: int = 0,
        operations: tuple[str, ...] = (),
    ) -> JobLease:
        lease = JobLease(
            id=self.job_id,
            title="ВвОТ: Лекция № 1",
            video_url="https://disk.yandex.ru/i/example",
            stage=stage,
            lease_token="lease-1",
            attempt_count=attempts,
            operation_ids=operations,
        )

        self.state.claim.return_value = lease

        return lease

    def test_unavailable_job(self) -> None:
        self.state.claim.return_value = None

        self.worker.process(
            self.job_id,
            JobStage.PREPARE,
        )

        self.disk.download.assert_not_called()
        self.audio.extract.assert_not_called()
        self.queue.enqueue.assert_not_called()

    def test_prepare(self) -> None:
        lease = self.make_lease(JobStage.PREPARE)

        self.worker.process(
            self.job_id,
            JobStage.PREPARE,
        )

        self.disk.download.assert_called_once()
        self.audio.extract.assert_called_once()

        self.assertEqual(
            self.storage.upload_file.call_count,
            3,
        )

        self.assertEqual(
            self.speechkit.start_recognition.call_count,
            2,
        )

        self.state.save_operations.assert_has_calls([
            call(lease, ["operation-1"]),
            call(
                lease,
                ["operation-1", "operation-2"],
            ),
        ])

        self.storage.upload_text.assert_called_once_with(
            text=json.dumps([
                f"{self.prefix}audio/part_000.ogg",
                f"{self.prefix}audio/part_001.ogg",
            ]),
            key=f"{self.prefix}audio_manifest.json",
        )

        self.state.advance.assert_called_once_with(
            lease,
            JobStage.POLL,
        )

        self.queue.enqueue.assert_called_once_with(
            self.job_id,
            JobStage.POLL,
            delay_seconds=10,
        )

    def test_prepare_resume(self) -> None:
        lease = self.make_lease(
            JobStage.PREPARE,
            operations=("operation-1",),
        )

        self.storage.object_exists.return_value = True

        self.storage.read_text.return_value = json.dumps([
            f"{self.prefix}audio/part_000.ogg",
            f"{self.prefix}audio/part_001.ogg",
        ])

        self.speechkit.start_recognition.side_effect = None
        self.speechkit.start_recognition.return_value = (
            "operation-2"
        )

        self.worker.process(
            self.job_id,
            JobStage.PREPARE,
        )

        self.disk.download.assert_not_called()
        self.audio.extract.assert_not_called()

        self.speechkit.start_recognition.assert_called_once_with(
            f"https://storage.example/"
            f"{self.prefix}audio/part_001.ogg"
        )

        self.state.save_operations.assert_called_once_with(
            lease,
            ["operation-1", "operation-2"],
        )

    def test_prepare_lost_lease(self) -> None:
        self.make_lease(JobStage.PREPARE)

        self.state.save_operations.return_value = False

        self.worker.process(
            self.job_id,
            JobStage.PREPARE,
        )

        self.speechkit.start_recognition.assert_called_once()
        self.state.advance.assert_not_called()
        self.queue.enqueue.assert_not_called()

    def test_poll_pending(self) -> None:
        lease = self.make_lease(
            JobStage.POLL,
            operations=("operation-1",),
        )

        self.speechkit.is_done.return_value = False

        self.worker.process(
            self.job_id,
            JobStage.POLL,
        )

        self.speechkit.get_recognition.assert_not_called()

        self.state.reschedule.assert_called_once_with(
            lease,
            delay_seconds=10,
            count_failure=False,
        )

        self.queue.enqueue.assert_called_once_with(
            self.job_id,
            JobStage.POLL,
            delay_seconds=10,
        )

    def test_poll_completed(self) -> None:
        lease = self.make_lease(
            JobStage.POLL,
            operations=(
                "operation-1",
                "operation-2",
            ),
        )

        self.speechkit.get_recognition.side_effect = [
            "Первая часть лекции.",
            "Вторая часть лекции.",
        ]

        self.worker.process(
            self.job_id,
            JobStage.POLL,
        )

        self.storage.upload_text.assert_called_once_with(
            text=(
                "Первая часть лекции.\n\n"
                "Вторая часть лекции."
            ),
            key=f"{self.prefix}transcript.txt",
        )

        self.state.advance.assert_called_once_with(
            lease,
            JobStage.SUMMARIZE,
        )

    def test_poll_empty_transcript(self) -> None:
        lease = self.make_lease(
            JobStage.POLL,
            operations=("operation-1",),
        )

        self.speechkit.get_recognition.return_value = " "

        self.worker.process(
            self.job_id,
            JobStage.POLL,
        )

        self.state.fail.assert_called_once_with(
            lease,
            "В аудиозаписи не удалось распознать речь.",
        )

        self.state.advance.assert_not_called()

    def test_poll_existing_transcript(self) -> None:
        lease = self.make_lease(
            JobStage.POLL,
            operations=("operation-1",),
        )

        self.storage.object_exists.return_value = True

        self.worker.process(
            self.job_id,
            JobStage.POLL,
        )

        self.speechkit.is_done.assert_not_called()
        self.speechkit.get_recognition.assert_not_called()

        self.state.advance.assert_called_once_with(
            lease,
            JobStage.SUMMARIZE,
        )

    def test_summarize(self) -> None:
        lease = self.make_lease(
            JobStage.SUMMARIZE
        )

        self.storage.read_text.return_value = (
            "Полная расшифровка лекции."
        )

        self.summarizer.summarize.return_value = (
            "Краткий конспект."
        )

        self.worker.process(
            self.job_id,
            JobStage.SUMMARIZE,
        )

        self.summarizer.summarize.assert_called_once_with(
            "Полная расшифровка лекции."
        )

        self.storage.upload_text.assert_called_once_with(
            text="Краткий конспект.",
            key=f"{self.prefix}summary.txt",
        )

        self.state.advance.assert_called_once_with(
            lease,
            JobStage.GENERATE_PDF,
        )

    def test_summarize_existing_summary(self) -> None:
        lease = self.make_lease(
            JobStage.SUMMARIZE
        )

        self.storage.object_exists.return_value = True

        self.worker.process(
            self.job_id,
            JobStage.SUMMARIZE,
        )

        self.summarizer.summarize.assert_not_called()

        self.state.advance.assert_called_once_with(
            lease,
            JobStage.GENERATE_PDF,
        )

    def test_generate_pdf(self) -> None:
        lease = self.make_lease(
            JobStage.GENERATE_PDF
        )

        self.storage.read_text.return_value = (
            "Краткий конспект лекции."
        )

        self.worker.process(
            self.job_id,
            JobStage.GENERATE_PDF,
        )

        self.pdf.generate.assert_called_once()

        arguments = self.pdf.generate.call_args.kwargs

        self.assertEqual(
            arguments["title"],
            lease.title,
        )

        self.assertEqual(
            arguments["summary"],
            "Краткий конспект лекции.",
        )

        self.storage.upload_pdf.assert_called_once()

        self.state.complete.assert_called_once_with(
            lease,
            f"results/{self.job_id}.pdf",
        )

        self.queue.enqueue.assert_not_called()

    def test_generate_existing_pdf(self) -> None:
        lease = self.make_lease(
            JobStage.GENERATE_PDF
        )

        self.storage.object_exists.return_value = True

        self.worker.process(
            self.job_id,
            JobStage.GENERATE_PDF,
        )

        self.pdf.generate.assert_not_called()
        self.storage.upload_pdf.assert_not_called()

        self.state.complete.assert_called_once_with(
            lease,
            f"results/{self.job_id}.pdf",
        )

    def test_permanent_failure(self) -> None:
        lease = self.make_lease(JobStage.PREPARE)

        message = "Некорректная ссылка на Яндекс Диск."

        self.disk.download.side_effect = (
            PermanentProcessingError(message)
        )

        self.worker.process(
            self.job_id,
            JobStage.PREPARE,
        )

        self.state.fail.assert_called_once_with(
            lease,
            message,
        )

        self.state.reschedule.assert_not_called()
        self.queue.enqueue.assert_not_called()

    def test_temporary_failure(self) -> None:
        lease = self.make_lease(
            JobStage.SUMMARIZE,
            attempts=0,
        )

        self.storage.read_text.side_effect = (
            TemporaryProcessingError(
                "Временная ошибка хранения."
            )
        )

        self.worker.process(
            self.job_id,
            JobStage.SUMMARIZE,
        )

        self.state.reschedule.assert_called_once_with(
            lease,
            delay_seconds=15,
            count_failure=True,
        )

        self.queue.enqueue.assert_called_once_with(
            self.job_id,
            JobStage.SUMMARIZE,
            delay_seconds=15,
        )

        self.state.fail.assert_not_called()

    def test_retry_limit(self) -> None:
        lease = self.make_lease(
            JobStage.SUMMARIZE,
            attempts=2,
        )

        self.storage.read_text.side_effect = (
            TemporaryProcessingError(
                "Временная ошибка хранения."
            )
        )

        self.worker.process(
            self.job_id,
            JobStage.SUMMARIZE,
        )

        self.state.fail.assert_called_once()

        arguments = self.state.fail.call_args.args

        self.assertEqual(arguments[0], lease)

        self.assertIn(
            "после нескольких попыток",
            arguments[1],
        )

        self.state.reschedule.assert_not_called()
        self.queue.enqueue.assert_not_called()

    def test_queue_publication_failure(self) -> None:
        lease = self.make_lease(
            JobStage.SUMMARIZE
        )

        self.storage.object_exists.return_value = True

        self.queue.enqueue.side_effect = (
            QueuePublishError("Ошибка очереди")
        )

        with self.assertLogs(
            "app.worker",
            level="WARNING",
        ):
            self.worker.process(
                self.job_id,
                JobStage.SUMMARIZE,
            )

        self.state.advance.assert_called_once_with(
            lease,
            JobStage.GENERATE_PDF,
        )

        self.state.fail.assert_not_called()
        self.state.reschedule.assert_not_called()

    def test_lost_lease_during_advance(self) -> None:
        self.make_lease(JobStage.SUMMARIZE)

        self.storage.object_exists.return_value = True
        self.state.advance.return_value = False

        self.worker.process(
            self.job_id,
            JobStage.SUMMARIZE,
        )

        self.queue.enqueue.assert_not_called()
        self.state.fail.assert_not_called()


if __name__ == "__main__":
    unittest.main()