from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import StrEnum
from uuid import uuid4


class JobStatus(StrEnum):
    QUEUED = "QUEUED"
    PROCESSING = "PROCESSING"
    COMPLETED = "COMPLETED"
    ERROR = "ERROR"


class JobStage(StrEnum):
    PREPARE = "PREPARE"
    POLL = "POLL"
    SUMMARIZE = "SUMMARIZE"
    GENERATE_PDF = "GENERATE_PDF"


STATUS_LABELS = {
    JobStatus.QUEUED: "В очереди",
    JobStatus.PROCESSING: "В обработке",
    JobStatus.COMPLETED: "Успешно завершено",
    JobStatus.ERROR: "Ошибка",
}


@dataclass
class Job:
    title: str
    video_url: str

    id: str = field(default_factory=lambda: str(uuid4()))
    created_at: datetime = field(
        default_factory=lambda: datetime.now(timezone.utc)
    )
    updated_at: datetime = field(
        default_factory=lambda: datetime.now(timezone.utc)
    )

    status: JobStatus = JobStatus.QUEUED
    stage: JobStage = JobStage.PREPARE

    completed_at: datetime | None = None
    pdf_key: str | None = None
    error_message: str | None = None

    @property
    def status_label(self) -> str:
        return STATUS_LABELS[self.status]