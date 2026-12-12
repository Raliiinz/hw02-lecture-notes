import argparse
import os

from datetime import datetime, timedelta, timezone
from io import BytesIO
from time import monotonic, sleep
from unittest.mock import patch

import requests
import ydb

from pypdf import PdfReader

from app.audio import AudioExtractor
from app.cloud import (
    get_queue,
    get_storage,
    get_dead_letter,
)
from app.handlers import (
    process_worker_event,
    download_pdf,
)
from app.job_state import YdbJobStateStore
from app.maintenance import Maintenance
from app.models import Job, JobStage, JobStatus
from app.pdf_generator import PdfGenerator
from app.speechkit import SpeechKitClient
from app.summarizer import (
    LectureSummarizer,
    YandexGPTClient,
)
from app.worker import Worker
from app.yandex_disk import YandexDiskClient
from app.ydb_storage import YdbJobRepository
from scripts.speechkit_smoke import terraform_output


def configure_environment(token: str) -> None:
    secret_id = terraform_output("lockbox_secret_id")

    response = requests.get(
        "https://payload.lockbox.api.cloud.yandex.net/"
        f"lockbox/v1/secrets/{secret_id}/payload",
        headers={"Authorization": f"Bearer {token}"},
        timeout=15,
    )

    response.raise_for_status()

    credentials = {
        entry["key"]: entry["textValue"]
        for entry in response.json()["entries"]
    }

    os.environ.update({
        "AWS_ACCESS_KEY_ID": credentials["AWS_ACCESS_KEY_ID"],
        "AWS_SECRET_ACCESS_KEY": credentials["AWS_SECRET_ACCESS_KEY"],
        "BUCKET_NAME": terraform_output("bucket_name"),
        "YMQ_QUEUE_URL": terraform_output("ymq_queue_url"),
        "YMQ_DLQ_URL": terraform_output("ymq_dlq_url"),
        "FOLDER_ID": terraform_output("folder_id"),
    })


def run_pipeline(pool, table_name, token, video_url):
    repository = YdbJobRepository(pool, table_name)
    state = YdbJobStateStore(pool, table_name)

    if repository.list_all():
        raise RuntimeError(
            "Интеграционный тест требует пустой таблицы задач."
        )

    storage = get_storage()
    queue = get_queue()
    dead_letter = get_dead_letter()

    folder_id = os.environ["FOLDER_ID"]

    worker = Worker(
        state_store=state,
        queue=queue,
        storage=storage,
        disk=YandexDiskClient(),
        audio=AudioExtractor(),
        speechkit=SpeechKitClient(
            folder_id=folder_id,
            token_provider=lambda: token,
        ),
        summarizer=LectureSummarizer(
            YandexGPTClient(
                folder_id=folder_id,
                token_provider=lambda: token,
            )
        ),
        pdf_generator=PdfGenerator(),
    )

    maintenance = Maintenance(
        state_store=state,
        queue=queue,
        storage=storage,
        dead_letter=dead_letter,
    )

    valid = Job(
        title="ВвОТ: Лекция № 1",
        video_url=video_url,
    )

    invalid = Job(
        title="Некорректная ссылка",
        video_url="invalid-url",
    )

    overdue = Job(
        title="Просроченная задача",
        video_url="invalid-url",
        created_at=(
            datetime.now(timezone.utc)
            - timedelta(minutes=16)
        ),
    )

    jobs = [valid, invalid, overdue]
    job_ids = {job.id for job in jobs}

    try:
        for job in jobs:
            repository.create(job)

        print("Три тестовые задачи созданы")

        # Имитируем сообщение, попавшее в DLQ.

        queue.client.send_message(
            QueueUrl=os.environ["YMQ_DLQ_URL"],
            MessageBody="invalid-message",
        )

        # Намеренно не отправляем исходные сообщения:
        # Maintenance должен восстановить их из YDB.

        result = maintenance.run()

        print("Maintenance:", result)

        assert result["expired"] == 1
        assert result["recovered"] == 2

        assert (
            repository.get(overdue.id).status
            == JobStatus.ERROR
        )

        deadline = monotonic() + 14 * 60

        terminal = {
            JobStatus.COMPLETED,
            JobStatus.ERROR,
        }

        while monotonic() < deadline:
            current = [
                repository.get(job.id)
                for job in jobs
            ]

            if all(
                job.status in terminal
                for job in current
            ):
                break

            response = queue.client.receive_message(
                QueueUrl=os.environ["YMQ_QUEUE_URL"],
                MaxNumberOfMessages=1,
                WaitTimeSeconds=2,
                VisibilityTimeout=360,
            )

            for message in response.get("Messages", []):
                from app.messages import decode_job_message

                job_id, stage = decode_job_message(
                    message["Body"]
                )

                if job_id not in job_ids:
                    raise RuntimeError(
                        "Обнаружена посторонняя задача."
                    )

                print(
                    "Worker:",
                    job_id,
                    stage.value,
                )

                process_worker_event(
                    {
                        "messages": [
                            {
                                "details": {
                                    "message": {
                                        "body": message["Body"]
                                    }
                                }
                            }
                        ]
                    },
                    worker,
                )

                queue.client.delete_message(
                    QueueUrl=os.environ["YMQ_QUEUE_URL"],
                    ReceiptHandle=message["ReceiptHandle"],
                )

            maintenance.run()

        else:
            raise RuntimeError(
                "Превышено время интеграционного теста."
            )

        completed = repository.get(valid.id)
        failed = repository.get(invalid.id)

        for job in (completed, failed):
            print(
                job.title,
                job.status.value,
                job.error_message or "",
            )

        assert completed.status == JobStatus.COMPLETED
        assert failed.status == JobStatus.ERROR
        assert failed.error_message

        # Проверяем выдачу настоящей подписанной ссылки.

        with (
            patch(
                "app.handlers.get_repository",
                return_value=repository,
            ),
            patch(
                "app.handlers.get_storage",
                return_value=storage,
            ),
        ):
            response = download_pdf(valid.id)

        assert response["statusCode"] == 302

        with requests.get(
            response["headers"]["Location"],
            timeout=30,
        ) as downloaded:
            assert downloaded.status_code == 200
            assert downloaded.content.startswith(b"%PDF-")

            reader = PdfReader(
                BytesIO(downloaded.content)
            )

            assert reader.metadata.title == valid.title

            print(
                "PDF успешно скачан:",
                len(reader.pages),
                "стр.",
            )

        # Проверяем очистку.

        maintenance.run()

        for job in jobs:
            remaining = storage.client.list_objects_v2(
                Bucket=storage.bucket_name,
                Prefix=f"temp/{job.id}/",
            )

            assert not remaining.get("Contents")

        assert storage.object_exists(
            completed.pdf_key
        )

        print("Временные файлы удалены")
        print("Готовый PDF сохранён")

        # DLQ может потребовать нескольких опросов.

        for _ in range(5):
            dead_letter.drain()
            sleep(1)

        print("Интеграционный конвейер: OK")

    finally:
        # Удаляем исключительно синтетические записи
        # и файлы этого интеграционного теста.

        for job in jobs:
            storage.delete_job_temp(job.id)
            storage.delete_failed_pdf(job.id)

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

        print("Тестовые данные удалены")


def main():
    parser = argparse.ArgumentParser()

    parser.add_argument(
        "--video-url",
        required=True,
    )

    args = parser.parse_args()

    token = os.environ["YDB_TEST_TOKEN"]

    configure_environment(token)

    with ydb.Driver(
        endpoint=terraform_output("ydb_endpoint"),
        database=terraform_output("ydb_database"),
        credentials=ydb.AccessTokenCredentials(token),
        root_certificates=ydb.load_ydb_root_certificate(),
    ) as driver:
        driver.wait(timeout=30, fail_fast=False)

        with ydb.QuerySessionPool(driver) as pool:
            run_pipeline(
                pool,
                terraform_output("ydb_table"),
                token,
                args.video_url,
            )


if __name__ == "__main__":
    main()