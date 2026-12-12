import re

from datetime import datetime, timedelta, timezone

import ydb

from app.models import Job, JobStage, JobStatus


def as_utc(value: datetime | int | None) -> datetime | None:
    if value is None:
        return None

    if isinstance(value, int):
        return datetime(1970, 1, 1, tzinfo=timezone.utc) + timedelta(
            microseconds=value
        )

    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)

    return value.astimezone(timezone.utc)


class YdbJobRepository:
    def __init__(
        self,
        pool: ydb.QuerySessionPool,
        table_name: str,
    ) -> None:
        if not re.fullmatch(r"[a-z][a-z0-9-]*", table_name):
            raise ValueError("Некорректное имя таблицы YDB")

        self.pool = pool
        self.table = f"`{table_name}`"

    def create(self, job: Job) -> None:
        query = f"""
            DECLARE $id AS Utf8;
            DECLARE $title AS Utf8;
            DECLARE $video_url AS Utf8;
            DECLARE $created_at AS Timestamp;
            DECLARE $updated_at AS Timestamp;
            DECLARE $status AS Utf8;
            DECLARE $stage AS Utf8;

            INSERT INTO {self.table} (
                id,
                title,
                video_url,
                created_at,
                updated_at,
                status,
                stage,
                attempt_count,
                next_attempt_at,
                cleanup_pending
            )
            VALUES (
                $id,
                $title,
                $video_url,
                $created_at,
                $updated_at,
                $status,
                $stage,
                0u,
                $created_at,
                false
            );
        """

        self.pool.execute_with_retries(
            query,
            {
                "$id": job.id,
                "$title": job.title,
                "$video_url": job.video_url,
                "$created_at": (
                    job.created_at,
                    ydb.PrimitiveType.Timestamp,
                ),
                "$updated_at": (
                    job.updated_at,
                    ydb.PrimitiveType.Timestamp,
                ),
                "$status": job.status.value,
                "$stage": job.stage.value,
            },
        )

    def get(self, job_id: str) -> Job | None:
        query = f"""
            DECLARE $id AS Utf8;

            SELECT
                id,
                title,
                video_url,
                created_at,
                updated_at,
                completed_at,
                status,
                stage,
                pdf_key,
                error_message
            FROM {self.table}
            WHERE id = $id;
        """

        result = self.pool.execute_with_retries(
            query,
            {"$id": job_id},
        )

        rows = result[0].rows

        if not rows:
            return None

        return self._to_job(rows[0])

    def list_all(self) -> list[Job]:
        query = f"""
            SELECT
                id,
                title,
                video_url,
                created_at,
                updated_at,
                completed_at,
                status,
                stage,
                pdf_key,
                error_message
            FROM {self.table}
            ORDER BY created_at DESC, id DESC;
        """

        result = self.pool.execute_with_retries(query)

        return [
            self._to_job(row)
            for row in result[0].rows
        ]

    @staticmethod
    def _to_job(row) -> Job:
        return Job(
            id=row["id"],
            title=row["title"],
            video_url=row["video_url"],
            created_at=as_utc(row["created_at"]),
            updated_at=as_utc(row["updated_at"]),
            completed_at=as_utc(row["completed_at"]),
            status=JobStatus(row["status"]),
            stage=JobStage(row["stage"]),
            pdf_key=row["pdf_key"],
            error_message=row["error_message"],
        )