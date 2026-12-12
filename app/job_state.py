import json
import re

from dataclasses import dataclass
from uuid import uuid4

import ydb
from app.models import JobStage, JobStatus


LEASE_SECONDS = 360
JOB_TIMEOUT_SECONDS = 780
MAINTENANCE_BATCH_SIZE = 50

NEXT_STAGE = {
    JobStage.PREPARE: JobStage.POLL,
    JobStage.POLL: JobStage.SUMMARIZE,
    JobStage.SUMMARIZE: JobStage.GENERATE_PDF,
}


@dataclass(frozen=True)
class JobLease:
    id: str
    title: str
    video_url: str
    stage: JobStage
    lease_token: str
    attempt_count: int
    operation_ids: tuple[str, ...]


class YdbJobStateStore:
    def __init__(
        self,
        pool: ydb.QuerySessionPool,
        table_name: str,
    ) -> None:
        if not re.fullmatch(
            r"[a-z][a-z0-9-]*",
            table_name,
        ):
            raise ValueError("Недопустимое имя таблицы")

        self.pool = pool
        self.table = f"`{table_name}`"

    @staticmethod
    def utf8(value: str):
        return ydb.TypedValue(
            value,
            ydb.PrimitiveType.Utf8,
        )

    def execute(
        self,
        query: str,
        parameters: dict,
    ) -> list:
        result = self.pool.execute_with_retries(
            query,
            parameters,
        )

        return [
            row
            for result_set in result
            for row in result_set.rows
        ]

    def claim(
        self,
        job_id: str,
        stage: JobStage,
    ) -> JobLease | None:
        token = str(uuid4())

        query = f"""
            DECLARE $id AS Utf8;
            DECLARE $stage AS Utf8;
            DECLARE $token AS Utf8;

            $now = CurrentUtcTimestamp();

            UPDATE {self.table}
            SET
                status = "PROCESSING"u,
                updated_at = $now,
                lease_token = $token,
                lease_until = (
                    $now + Interval("PT{LEASE_SECONDS}S")
                )
            WHERE id = $id
                AND stage = $stage
                AND status IN (
                    "QUEUED"u,
                    "PROCESSING"u
                )
                AND created_at > (
                    $now - Interval("PT{JOB_TIMEOUT_SECONDS}S")
                )
                AND (
                    next_attempt_at IS NULL
                    OR next_attempt_at <= $now
                )
                AND (
                    lease_until IS NULL
                    OR lease_until <= $now
                )
            RETURNING
                id,
                title,
                video_url,
                stage,
                lease_token,
                attempt_count,
                operation_ids;
        """

        rows = self.execute(
            query,
            {
                "$id": self.utf8(job_id),
                "$stage": self.utf8(stage.value),
                "$token": self.utf8(token),
            },
        )

        if not rows:
            return None

        row = rows[0]

        operation_ids = json.loads(
            row["operation_ids"] or "[]"
        )

        return JobLease(
            id=row["id"],
            title=row["title"],
            video_url=row["video_url"],
            stage=JobStage(row["stage"]),
            lease_token=row["lease_token"],
            attempt_count=row["attempt_count"] or 0,
            operation_ids=tuple(operation_ids),
        )

    def update_owned(
        self,
        lease: JobLease,
        assignments: str,
        declarations: str = "",
        parameters: dict | None = None,
    ) -> bool:
        query = f"""
            DECLARE $id AS Utf8;
            DECLARE $stage AS Utf8;
            DECLARE $token AS Utf8;

            {declarations}

            $now = CurrentUtcTimestamp();

            UPDATE {self.table}
            SET
                updated_at = $now,
                {assignments}
            WHERE id = $id
                AND stage = $stage
                AND status = "PROCESSING"u
                AND lease_token = $token
                AND lease_until > $now
            RETURNING id;
        """

        values = {
            "$id": self.utf8(lease.id),
            "$stage": self.utf8(lease.stage.value),
            "$token": self.utf8(lease.lease_token),
        }

        if parameters:
            values.update(parameters)

        return bool(
            self.execute(query, values)
        )

    def save_operations(
        self,
        lease: JobLease,
        operation_ids: list[str],
    ) -> bool:
        if lease.stage != JobStage.PREPARE:
            raise ValueError(
                "Операции сохраняются только на стадии PREPARE"
            )

        if not all(
            isinstance(value, str) and value
            for value in operation_ids
        ):
            raise ValueError(
                "Некорректный идентификатор операции"
            )

        return self.update_owned(
            lease=lease,
            assignments="operation_ids = $operations",
            declarations="DECLARE $operations AS Utf8;",
            parameters={
                "$operations": self.utf8(
                    json.dumps(operation_ids)
                ),
            },
        )

    def advance(
        self,
        lease: JobLease,
        next_stage: JobStage,
    ) -> bool:
        if NEXT_STAGE.get(lease.stage) != next_stage:
            raise ValueError(
                "Недопустимый переход между стадиями"
            )

        return self.update_owned(
            lease=lease,
            assignments="""
                stage = $next_stage,
                attempt_count = 0u,
                next_attempt_at = $now,
                lease_token = NULL,
                lease_until = NULL
            """,
            declarations="DECLARE $next_stage AS Utf8;",
            parameters={
                "$next_stage": self.utf8(
                    next_stage.value
                ),
            },
        )

    def reschedule(
        self,
        lease: JobLease,
        delay_seconds: int,
        count_failure: bool = False,
    ) -> bool:
        if (
            type(delay_seconds) is not int
            or not 0 <= delay_seconds <= 900
        ):
            raise ValueError(
                "Некорректная задержка повторной обработки"
            )

        attempt_expression = (
            "COALESCE(attempt_count, 0u) + 1u"
            if count_failure
            else "COALESCE(attempt_count, 0u)"
        )

        return self.update_owned(
            lease=lease,
            assignments=f"""
                attempt_count = {attempt_expression},
                next_attempt_at = (
                    $now + Interval("PT{delay_seconds}S")
                ),
                lease_token = NULL,
                lease_until = NULL
            """,
        )

    def complete(
        self,
        lease: JobLease,
        pdf_key: str,
    ) -> bool:
        if lease.stage != JobStage.GENERATE_PDF:
            raise ValueError(
                "Завершить задачу можно только после генерации PDF"
            )

        expected_key = f"results/{lease.id}.pdf"

        if pdf_key != expected_key:
            raise ValueError(
                "Ключ PDF не соответствует идентификатору задачи"
            )

        return self.update_owned(
            lease=lease,
            assignments="""
                status = "COMPLETED"u,
                pdf_key = $pdf_key,
                completed_at = $now,
                error_message = NULL,
                next_attempt_at = NULL,
                lease_token = NULL,
                lease_until = NULL,
                cleanup_pending = true
            """,
            declarations="DECLARE $pdf_key AS Utf8;",
            parameters={
                "$pdf_key": self.utf8(pdf_key),
            },
        )

    def fail(
        self,
        lease: JobLease,
        message: str,
    ) -> bool:
        message = message.strip()

        if not message:
            raise ValueError(
                "Не задано сообщение об ошибке"
            )

        return self.update_owned(
            lease=lease,
            assignments="""
                status = "ERROR"u,
                error_message = $error_message,
                completed_at = $now,
                next_attempt_at = NULL,
                lease_token = NULL,
                lease_until = NULL,
                cleanup_pending = true
            """,
            declarations="DECLARE $error_message AS Utf8;",
            parameters={
                "$error_message": self.utf8(message),
            },
        )

    def list_overdue(self) -> list[str]:
        query = f"""
            $now = CurrentUtcTimestamp();

            SELECT id
            FROM {self.table}
            WHERE status IN ("QUEUED"u, "PROCESSING"u)
                AND created_at <= (
                    $now - Interval("PT{JOB_TIMEOUT_SECONDS}S")
                )
            ORDER BY created_at ASC
            LIMIT {MAINTENANCE_BATCH_SIZE};
        """

        return [
            row["id"]
            for row in self.execute(query, {})
        ]

    def expire_overdue(self, job_id: str) -> bool:
        query = f"""
            DECLARE $id AS Utf8;
            DECLARE $message AS Utf8;

            $now = CurrentUtcTimestamp();

            UPDATE {self.table}
            SET
                status = "ERROR"u,
                updated_at = $now,
                completed_at = $now,
                error_message = $message,
                next_attempt_at = NULL,
                cleanup_pending = true
            WHERE id = $id
                AND status IN ("QUEUED"u, "PROCESSING"u)
                AND created_at <= (
                    $now - Interval("PT{JOB_TIMEOUT_SECONDS}S")
                )
            RETURNING id;
        """

        return bool(
            self.execute(
                query,
                {
                    "$id": self.utf8(job_id),
                    "$message": self.utf8(
                        "Превышено допустимое время "
                        "обработки лекции."
                    ),
                },
            )
        )

    def list_recoverable(
        self,
    ) -> list[tuple[str, JobStage]]:
        query = f"""
            $now = CurrentUtcTimestamp();

            SELECT id, stage
            FROM {self.table}
            WHERE status IN ("QUEUED"u, "PROCESSING"u)
                AND created_at > (
                    $now - Interval("PT{JOB_TIMEOUT_SECONDS}S")
                )
                AND (
                    lease_until IS NULL
                    OR lease_until <= $now
                )
                AND (
                    next_attempt_at IS NULL
                    OR next_attempt_at <= $now
                )
            ORDER BY created_at ASC
            LIMIT {MAINTENANCE_BATCH_SIZE};
        """

        return [
            (row["id"], JobStage(row["stage"]))
            for row in self.execute(query, {})
        ]

    def list_cleanup_pending(
        self,
    ) -> list[tuple[str, JobStatus]]:
        query = f"""
            $now = CurrentUtcTimestamp();

            SELECT id, status
            FROM {self.table}
            WHERE status IN ("COMPLETED"u, "ERROR"u)
                AND cleanup_pending = true
                AND (
                    lease_until IS NULL
                    OR lease_until <= $now
                )
            ORDER BY completed_at ASC
            LIMIT {MAINTENANCE_BATCH_SIZE};
        """

        return [
            (row["id"], JobStatus(row["status"]))
            for row in self.execute(query, {})
        ]

    def mark_cleaned(self, job_id: str) -> bool:
        query = f"""
            DECLARE $id AS Utf8;

            $now = CurrentUtcTimestamp();

            UPDATE {self.table}
            SET
                cleanup_pending = false,
                updated_at = $now,
                lease_token = NULL,
                lease_until = NULL
            WHERE id = $id
                AND status IN ("COMPLETED"u, "ERROR"u)
                AND cleanup_pending = true
                AND (
                    lease_until IS NULL
                    OR lease_until <= $now
                )
            RETURNING id;
        """

        return bool(
            self.execute(
                query,
                {"$id": self.utf8(job_id)},
            )
        )