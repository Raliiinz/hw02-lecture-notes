import os

from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import ydb

from app.job_state import YdbJobStateStore
from app.models import Job, JobStage, JobStatus
from app.ydb_storage import YdbJobRepository

from scripts.speechkit_smoke import terraform_output


def verify_job_storage(pool, table_name: str) -> None:
    repository = YdbJobRepository(
        pool=pool,
        table_name=table_name,
    )

    state_store = YdbJobStateStore(
        pool=pool,
        table_name=table_name,
    )

    first = Job(
        title="Интеграционный тест YDB — задача A",
        video_url="https://disk.yandex.ru/i/test-a",
    )

    second = Job(
        title="Интеграционный тест YDB — задача B",
        video_url="https://disk.yandex.ru/i/test-b",
    )

    try:
        # 1. Создание и чтение задач.

        repository.create(first)
        repository.create(second)

        stored = repository.get(first.id)

        assert stored is not None
        assert stored.title == first.title
        assert stored.video_url == first.video_url
        assert stored.status == JobStatus.QUEUED
        assert stored.stage == JobStage.PREPARE

        assert abs(
            (
                stored.created_at - first.created_at
            ).total_seconds()
        ) < 1

        print("Создание и чтение задач: OK")

        # 2. Получение списка задач.

        jobs = repository.list_all()
        ids = [job.id for job in jobs]

        assert first.id in ids
        assert second.id in ids

        assert jobs == sorted(
            jobs,
            key=lambda job: job.created_at,
            reverse=True,
        )

        print("Получение и сортировка списка задач: OK")

        # 3. Два потока одновременно захватывают одну задачу.

        barrier = Barrier(2)

        def claim_first():
            barrier.wait(timeout=10)

            return state_store.claim(
                first.id,
                JobStage.PREPARE,
            )

        with ThreadPoolExecutor(max_workers=2) as executor:
            futures = [
                executor.submit(claim_first),
                executor.submit(claim_first),
            ]

            results = [
                future.result()
                for future in futures
            ]

        successful = [
            result
            for result in results
            if result is not None
        ]

        assert len(successful) == 1, (
            "Одну задачу должен получить ровно один Worker"
        )

        first_lease = successful[0]

        print("Конкурентный захват одной задачи: OK")
        print("Задачу получил только один Worker")

        # 4. Вторая задача доступна независимо от первой.

        second_lease = state_store.claim(
            second.id,
            JobStage.PREPARE,
        )

        assert second_lease is not None

        assert (
            first_lease.lease_token
            != second_lease.lease_token
        )

        print("Независимые блокировки двух задач: OK")

        # 5. Сохранение операций SpeechKit.

        operations = [
            "test-operation-1",
            "test-operation-2",
        ]

        assert state_store.save_operations(
            first_lease,
            operations,
        )

        # 6. Переход на стадию POLL.

        assert state_store.advance(
            first_lease,
            JobStage.POLL,
        )

        assert state_store.claim(
            first.id,
            JobStage.PREPARE,
        ) is None

        poll_lease = state_store.claim(
            first.id,
            JobStage.POLL,
        )

        assert poll_lease is not None

        assert poll_lease.operation_ids == tuple(
            operations
        )

        assert poll_lease.attempt_count == 0

        print("Сохранение операций SpeechKit: OK")
        print("Переход PREPARE -> POLL: OK")

        # 7. Старый владелец больше не может изменить задачу.

        assert not state_store.fail(
            first_lease,
            "Попытка изменения старым владельцем",
        )

        print("Защита от устаревшей блокировки: OK")

        # 8. Ожидание SpeechKit не считается ошибкой.

        assert state_store.reschedule(
            poll_lease,
            delay_seconds=0,
            count_failure=False,
        )

        poll_lease = state_store.claim(
            first.id,
            JobStage.POLL,
        )

        assert poll_lease is not None
        assert poll_lease.attempt_count == 0

        print("Ожидание без увеличения счётчика: OK")

        # 9. Временная ошибка увеличивает счётчик.

        assert state_store.reschedule(
            poll_lease,
            delay_seconds=0,
            count_failure=True,
        )

        poll_lease = state_store.claim(
            first.id,
            JobStage.POLL,
        )

        assert poll_lease is not None
        assert poll_lease.attempt_count == 1

        print("Повторная обработка после ошибки: OK")

        # 10. Переход на SUMMARIZE сбрасывает счётчик.

        assert state_store.advance(
            poll_lease,
            JobStage.SUMMARIZE,
        )

        summary_lease = state_store.claim(
            first.id,
            JobStage.SUMMARIZE,
        )

        assert summary_lease is not None
        assert summary_lease.attempt_count == 0

        assert state_store.advance(
            summary_lease,
            JobStage.GENERATE_PDF,
        )

        pdf_lease = state_store.claim(
            first.id,
            JobStage.GENERATE_PDF,
        )

        assert pdf_lease is not None

        print("Переходы SUMMARIZE -> GENERATE_PDF: OK")

        # 11. Успешное завершение тестовой задачи.

        pdf_key = f"results/{first.id}.pdf"

        assert state_store.complete(
            pdf_lease,
            pdf_key,
        )

        completed = repository.get(first.id)

        assert completed.status == JobStatus.COMPLETED
        assert completed.pdf_key == pdf_key
        assert completed.completed_at is not None

        assert state_store.claim(
            first.id,
            JobStage.GENERATE_PDF,
        ) is None

        print("Установка статуса COMPLETED: OK")

        # 12. Завершение второй задачи с ошибкой.

        error_message = (
            "Интеграционный тест обработки ошибки."
        )

        assert state_store.fail(
            second_lease,
            error_message,
        )

        failed = repository.get(second.id)

        assert failed.status == JobStatus.ERROR
        assert failed.error_message == error_message
        assert failed.completed_at is not None

        assert state_store.claim(
            second.id,
            JobStage.PREPARE,
        ) is None

        print("Установка статуса ERROR: OK")

        # 13. Обе задачи должны ожидать очистки файлов.

        for job in (first, second):
            result = pool.execute_with_retries(
                f"""
                    DECLARE $id AS Utf8;

                    SELECT cleanup_pending,
                           lease_token,
                           lease_until
                    FROM `{table_name}`
                    WHERE id = $id;
                """,
                {
                    "$id": ydb.TypedValue(
                        job.id,
                        ydb.PrimitiveType.Utf8,
                    ),
                },
            )

            row = result[0].rows[0]

            assert row["cleanup_pending"] is True
            assert row["lease_token"] is None
            assert row["lease_until"] is None

        print("Освобождение блокировок: OK")
        print("Назначение очистки временных файлов: OK")

    finally:
        # Удаляем исключительно созданные этим скриптом
        # искусственные тестовые записи.

        for job in (first, second):
            pool.execute_with_retries(
                f"""
                    DECLARE $id AS Utf8;

                    DELETE FROM `{table_name}`
                    WHERE id = $id;
                """,
                {
                    "$id": ydb.TypedValue(
                        job.id,
                        ydb.PrimitiveType.Utf8,
                    ),
                },
            )

        print("Тестовые записи удалены")


def main() -> None:
    token = os.environ["YDB_TEST_TOKEN"]

    endpoint = terraform_output("ydb_endpoint")
    database = terraform_output("ydb_database")
    table_name = terraform_output("ydb_table")

    credentials = ydb.AccessTokenCredentials(token)

    print("Endpoint:", endpoint)
    print("Database:", database)
    print("Table:", table_name)

    with ydb.Driver(
        endpoint=endpoint,
        database=database,
        credentials=credentials,
        root_certificates=ydb.load_ydb_root_certificate(),
    ) as driver:
        try:
            driver.wait(
                timeout=30,
                fail_fast=False,
            )
        except (TimeoutError, ydb.issues.ConnectionFailure):
            print("Не удалось подключиться к YDB.")
            print("Подробности ошибки:")
            print(driver.discovery_debug_details())
            raise

        print("Подключение к YDB: OK")

        with ydb.QuerySessionPool(driver) as pool:
            verify_job_storage(
                pool,
                table_name,
            )

    print("\nВсе интеграционные проверки YDB пройдены!")


if __name__ == "__main__":
    main()
