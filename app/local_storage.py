from threading import Lock

from app.models import Job, JobStage


class InMemoryJobRepository:
    def __init__(self) -> None:
        self._jobs: dict[str, Job] = {}
        self._lock = Lock()

    def create(self, job: Job) -> None:
        with self._lock:
            self._jobs[job.id] = job

    def get(self, job_id: str) -> Job | None:
        with self._lock:
            return self._jobs.get(job_id)

    def list_all(self) -> list[Job]:
        with self._lock:
            return sorted(
                self._jobs.values(),
                key=lambda job: job.created_at,
                reverse=True,
            )


class InMemoryJobQueue:
    def __init__(self) -> None:
        self._messages: list[dict[str, str]] = []
        self._lock = Lock()

    def enqueue(self, job_id: str, stage: JobStage) -> None:
        with self._lock:
            self._messages.append({
                "job_id": job_id,
                "stage": stage.value,
            })

    def list_messages(self) -> list[dict[str, str]]:
        with self._lock:
            return [message.copy() for message in self._messages]