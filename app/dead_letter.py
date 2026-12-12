import logging

from app.messages import decode_job_message


logger = logging.getLogger(__name__)


class DeadLetterQueue:
    def __init__(self, client, queue_url: str) -> None:
        self.client = client
        self.queue_url = queue_url

    def drain(self) -> int:
        response = self.client.receive_message(
            QueueUrl=self.queue_url,
            MaxNumberOfMessages=10,
            WaitTimeSeconds=0,
            VisibilityTimeout=60,
        )

        processed = 0

        for message in response.get("Messages", []):
            try:
                job_id, stage = decode_job_message(
                    message["Body"]
                )

                logger.warning(
                    "Dead letter received: job=%s stage=%s",
                    job_id,
                    stage.value,
                )

            except (ValueError, KeyError, TypeError):
                logger.warning(
                    "Invalid dead letter message"
                )

            # Источник состояния задачи — YDB.
            # Maintenance независимо восстанавливает
            # незавершённые задачи из базы данных.

            self.client.delete_message(
                QueueUrl=self.queue_url,
                ReceiptHandle=message["ReceiptHandle"],
            )

            processed += 1

        return processed