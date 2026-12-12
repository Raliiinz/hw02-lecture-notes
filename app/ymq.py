import json

from botocore.exceptions import BotoCoreError, ClientError

from app.errors import QueuePublishError
from app.models import JobStage


YMQ_ENDPOINT = "https://message-queue.api.cloud.yandex.net"
YMQ_REGION = "ru-central1"


class YmqJobQueue:
    def __init__(self, client, queue_url: str) -> None:
        if not queue_url:
            raise ValueError("Не задан URL очереди")

        self.client = client
        self.queue_url = queue_url

    def enqueue(
        self,
        job_id: str,
        stage: JobStage,
        delay_seconds: int = 0,
    ) -> None:
        if not 0 <= delay_seconds <= 900:
            raise ValueError(
                "Задержка сообщения должна быть от 0 до 900 секунд"
            )

        message = {
            "job_id": job_id,
            "stage": stage.value,
        }

        try:
            self.client.send_message(
                QueueUrl=self.queue_url,
                MessageBody=json.dumps(message),
                DelaySeconds=delay_seconds,
            )
        except (BotoCoreError, ClientError) as error:
            raise QueuePublishError(
                "Не удалось отправить задачу в очередь"
            ) from error