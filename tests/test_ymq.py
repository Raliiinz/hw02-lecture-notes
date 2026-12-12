import json
import unittest

from unittest.mock import Mock

from botocore.exceptions import ClientError

from app.errors import QueuePublishError
from app.models import JobStage
from app.ymq import YmqJobQueue


class YmqJobQueueTest(unittest.TestCase):
    def setUp(self) -> None:
        self.client = Mock()

        self.queue_url = (
            "https://message-queue.api.cloud.yandex.net/"
            "example/jobs"
        )

        self.queue = YmqJobQueue(
            client=self.client,
            queue_url=self.queue_url,
        )

    def test_enqueue_job(self) -> None:
        self.queue.enqueue("job-1", JobStage.PREPARE)

        self.client.send_message.assert_called_once()

        arguments = self.client.send_message.call_args.kwargs

        self.assertEqual(
            arguments["QueueUrl"],
            self.queue_url,
        )

        self.assertEqual(
            json.loads(arguments["MessageBody"]),
            {
                "job_id": "job-1",
                "stage": "PREPARE",
            },
        )

        self.assertEqual(arguments["DelaySeconds"], 0)

    def test_enqueue_with_delay(self) -> None:
        self.queue.enqueue(
            "job-1",
            JobStage.POLL,
            delay_seconds=30,
        )

        arguments = self.client.send_message.call_args.kwargs

        self.assertEqual(arguments["DelaySeconds"], 30)

        self.assertEqual(
            json.loads(arguments["MessageBody"])["stage"],
            "POLL",
        )

    def test_queue_error(self) -> None:
        self.client.send_message.side_effect = ClientError(
            {
                "Error": {
                    "Code": "ServiceUnavailable",
                    "Message": "Queue is unavailable",
                }
            },
            "SendMessage",
        )

        with self.assertRaises(QueuePublishError):
            self.queue.enqueue(
                "job-1",
                JobStage.PREPARE,
            )


if __name__ == "__main__":
    unittest.main()