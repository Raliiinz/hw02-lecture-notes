import logging
import os
import re

from functools import lru_cache

from app.audio import AudioExtractor
from app.cloud import (
    get_dead_letter,
    get_queue,
    get_repository,
    get_state_store,
    get_storage,
    get_web_app,
)
from app.errors import TemporaryProcessingError
from app.iam import get_iam_token
from app.maintenance import Maintenance
from app.messages import decode_job_message
from app.models import JobStatus
from app.pdf_generator import PdfGenerator
from app.speechkit import SpeechKitClient
from app.summarizer import (
    LectureSummarizer,
    YandexGPTClient,
)
from app.worker import Worker
from app.yandex_disk import YandexDiskClient


logger = logging.getLogger(__name__)


@lru_cache(maxsize=1)
def get_worker() -> Worker:
    folder_id = os.environ["FOLDER_ID"]

    return Worker(
        state_store=get_state_store(),
        queue=get_queue(),
        storage=get_storage(),
        disk=YandexDiskClient(),
        audio=AudioExtractor(),
        speechkit=SpeechKitClient(
            folder_id=folder_id,
            token_provider=get_iam_token,
        ),
        summarizer=LectureSummarizer(
            YandexGPTClient(
                folder_id=folder_id,
                token_provider=get_iam_token,
            )
        ),
        pdf_generator=PdfGenerator(),
    )


@lru_cache(maxsize=1)
def get_maintenance() -> Maintenance:
    return Maintenance(
        state_store=get_state_store(),
        queue=get_queue(),
        storage=get_storage(),
        dead_letter=get_dead_letter(),
    )


def process_worker_event(event: dict, worker: Worker) -> dict:
    messages = event["messages"]

    if not isinstance(messages, list) or not messages:
        raise ValueError("Отсутствуют сообщения очереди")

    for message in messages:
        body = message["details"]["message"]["body"]

        job_id, stage = decode_job_message(body)

        worker.process(job_id, stage)

    return {"processed": len(messages)}


def worker_handler(event, context):
    return process_worker_event(
        event,
        get_worker(),
    )


def maintenance_handler(event, context):
    return get_maintenance().run()


def download_pdf(job_id: str) -> dict:
    job = get_repository().get(job_id)

    if (
        job is None
        or job.status != JobStatus.COMPLETED
        or job.pdf_key != f"results/{job_id}.pdf"
    ):
        return {
            "statusCode": 404,
            "headers": {
                "Content-Type": "text/plain; charset=utf-8",
                "Cache-Control": "no-store",
            },
            "body": "PDF-документ недоступен.",
        }

    try:
        url = get_storage().create_download_url(
            job.pdf_key
        )

    except TemporaryProcessingError:
        return {
            "statusCode": 503,
            "headers": {
                "Content-Type": "text/plain; charset=utf-8",
                "Cache-Control": "no-store",
            },
            "body": "Не удалось получить ссылку. Попробуйте позже.",
        }

    return {
        "statusCode": 302,
        "headers": {
            "Location": url,
            "Cache-Control": "no-store",
            "Referrer-Policy": "no-referrer",
        },
        "body": "",
    }


def web_handler(event, context):
    method = event.get("httpMethod", "GET")
    path = event.get("path", "/")

    match = re.fullmatch(
        r"/jobs/([0-9a-f-]{36})/download",
        path,
    )

    if method == "GET" and match:
        return download_pdf(match.group(1))

    return get_web_app().handle(event)