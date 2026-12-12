import base64
import logging
from pathlib import Path
from typing import Protocol
from urllib.parse import parse_qs

from jinja2 import Environment, FileSystemLoader, select_autoescape
from app.errors import QueuePublishError
from app.models import Job, JobStage, JobStatus

logger = logging.getLogger(__name__)

class JobRepository(Protocol):
    def create(self, job: Job) -> None: ...

    def get(self, job_id: str) -> Job | None: ...

    def list_all(self) -> list[Job]: ...


class JobQueue(Protocol):
    def enqueue(self, job_id: str, stage: JobStage) -> None: ...


TEMPLATES_DIR = Path(__file__).parent / "templates"

templates = Environment(
    loader=FileSystemLoader(TEMPLATES_DIR),
    autoescape=select_autoescape(["html"]),
)


def html_response(
    template_name: str,
    status_code: int = 200,
    **kwargs,
) -> dict:
    template = templates.get_template(template_name)

    return {
        "statusCode": status_code,
        "headers": {
            "Content-Type": "text/html; charset=utf-8",
            "Cache-Control": "no-store",
        },
        "body": template.render(**kwargs),
        "isBase64Encoded": False,
    }


def text_response(body: str, status_code: int) -> dict:
    return {
        "statusCode": status_code,
        "headers": {
            "Content-Type": "text/plain; charset=utf-8",
        },
        "body": body,
        "isBase64Encoded": False,
    }


def redirect(location: str) -> dict:
    return {
        "statusCode": 303,
        "headers": {
            "Location": location,
        },
        "body": "",
        "isBase64Encoded": False,
    }


class WebApp:
    def __init__(
        self,
        repository: JobRepository,
        queue: JobQueue,
    ) -> None:
        self.repository = repository
        self.queue = queue

    def handle(self, event: dict) -> dict:
        method = event.get("httpMethod", "GET").upper()
        path = event.get("path", "/")

        if method == "GET" and path == "/":
            return html_response("index.html")

        if method == "GET" and path == "/jobs":
            return self.list_jobs()

        if method == "POST" and path == "/jobs":
            return self.create_job(event)

        if (
            method == "GET"
            and path.startswith("/jobs/")
            and path.endswith("/download")
        ):
            job_id = path.removeprefix("/jobs/").removesuffix("/download")
            return self.download_job(job_id)

        return text_response("Страница не найдена", 404)

    def create_job(self, event: dict) -> dict:
        body = event.get("body") or ""

        if event.get("isBase64Encoded", False):
            body = base64.b64decode(body).decode("utf-8")

        form = parse_qs(body, keep_blank_values=True)

        title = form.get("title", [""])[0].strip()
        video_url = form.get("video_url", [""])[0].strip()

        if not title or not video_url:
            return html_response(
                "index.html",
                status_code=400,
                error="Необходимо заполнить все обязательные поля.",
                title=title,
                video_url=video_url,
            )

        job = Job(
            title=title,
            video_url=video_url,
        )

        self.repository.create(job)

        try:
            self.queue.enqueue(job.id, job.stage)
        except QueuePublishError:
            logger.warning(
                "Не удалось отправить задачу %s в очередь",
                job.id,
            )

        return redirect("/jobs")

    def list_jobs(self) -> dict:
        return html_response(
            "jobs.html",
            jobs=self.repository.list_all(),
        )

    def download_job(self, job_id: str) -> dict:
        job = self.repository.get(job_id)

        if job is None:
            return text_response("Задача не найдена", 404)

        if job.status != JobStatus.COMPLETED or not job.pdf_key:
            return text_response("Конспект ещё недоступен", 404)

        # Подписанная ссылка будет реализована при подключении Object Storage.
        return text_response("Скачивание пока не подключено", 501)