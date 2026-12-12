import json

from uuid import UUID

from app.models import JobStage


def decode_job_message(body: str) -> tuple[str, JobStage]:
    data = json.loads(body)

    if not isinstance(data, dict):
        raise ValueError("Некорректное сообщение очереди")

    job_id = data.get("job_id")
    stage = data.get("stage")

    if not isinstance(job_id, str):
        raise ValueError("Не задан идентификатор задачи")

    if str(UUID(job_id)) != job_id:
        raise ValueError("Некорректный идентификатор задачи")

    return job_id, JobStage(stage)