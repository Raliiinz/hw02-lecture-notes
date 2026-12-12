import logging
from app.dead_letter import DeadLetterQueue
from app.models import JobStatus
from app.errors import (
    PermanentProcessingError,
    TemporaryProcessingError,
    QueuePublishError,
)
from app.job_state import YdbJobStateStore
from app.storage import ObjectStorage
from app.ymq import YmqJobQueue


logger = logging.getLogger(__name__)


class Maintenance:
    def __init__(
        self,
        state_store: YdbJobStateStore,
        queue: YmqJobQueue,
        storage: ObjectStorage,
        dead_letter: DeadLetterQueue | None = None,
    ) -> None:
        self.state_store = state_store
        self.queue = queue
        self.storage = storage
        self.dead_letter = dead_letter

    def expire_jobs(self) -> int:
        expired = 0

        for job_id in self.state_store.list_overdue():
            if self.state_store.expire_overdue(job_id):
                expired += 1

                logger.warning(
                    "Job timeout: job=%s",
                    job_id,
                )

        return expired

    def recover_jobs(self) -> int:
        recovered = 0

        for job_id, stage in (
            self.state_store.list_recoverable()
        ):
            try:
                self.queue.enqueue(
                    job_id,
                    stage,
                    delay_seconds=0,
                )

                recovered += 1

                logger.info(
                    "Job message restored: job=%s stage=%s",
                    job_id,
                    stage.value,
                )

            except QueuePublishError:
                logger.warning(
                    "Job recovery failed: job=%s",
                    job_id,
                )

        return recovered

    def cleanup_jobs(self) -> int:
        cleaned = 0

        for job_id, status in (
            self.state_store.list_cleanup_pending()
        ):
            try:
                deleted = self.storage.delete_job_temp(
                    job_id
                )

                if status == JobStatus.ERROR:
                    self.storage.delete_failed_pdf(
                        job_id
                    )

                if self.state_store.mark_cleaned(job_id):
                    cleaned += 1

                    logger.info(
                        "Job cleaned: job=%s objects=%s",
                        job_id,
                        deleted,
                    )

            except (
                PermanentProcessingError,
                TemporaryProcessingError,
            ):
                logger.warning(
                    "Job cleanup failed: job=%s",
                    job_id,
                )

        return cleaned

    def run(self) -> dict[str, int]:
        expired = self.expire_jobs()
        recovered = self.recover_jobs()
        cleaned = self.cleanup_jobs()

        result = {
            "expired": expired,
            "recovered": recovered,
            "cleaned": cleaned,
        }

        if self.dead_letter is not None:
            result["dead_letters"] = (
                self.dead_letter.drain()
            )

        logger.info(
            "Maintenance completed: %s",
            result,
        )

        return result