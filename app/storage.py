from pathlib import Path
from urllib.parse import quote

from botocore.exceptions import BotoCoreError, ClientError

from app.errors import TemporaryProcessingError


STORAGE_ENDPOINT = "https://storage.yandexcloud.net"
STORAGE_REGION = "ru-central1"


class ObjectStorage:
    def __init__(
        self,
        client,
        bucket_name: str,
    ) -> None:
        if not bucket_name:
            raise ValueError("Не задано имя бакета")

        self.client = client
        self.bucket_name = bucket_name

    def object_uri(self, key: str) -> str:
        encoded_key = quote(key, safe="/")

        return (
            f"{STORAGE_ENDPOINT}/"
            f"{self.bucket_name}/{encoded_key}"
        )

    def upload_file(
        self,
        file_path: Path,
        key: str,
        content_type: str,
    ) -> str:
        try:
            with Path(file_path).open("rb") as file:
                self.client.put_object(
                    Bucket=self.bucket_name,
                    Key=key,
                    Body=file,
                    ContentType=content_type,
                )

        except (BotoCoreError, ClientError, OSError) as error:
            raise TemporaryProcessingError(
                "Не удалось загрузить файл в Object Storage."
            ) from error

        return self.object_uri(key)

    def upload_text(
        self,
        text: str,
        key: str,
    ) -> str:
        try:
            self.client.put_object(
                Bucket=self.bucket_name,
                Key=key,
                Body=text.encode("utf-8"),
                ContentType="text/plain; charset=utf-8",
            )

        except (BotoCoreError, ClientError) as error:
            raise TemporaryProcessingError(
                "Не удалось сохранить текст в Object Storage."
            ) from error

        return self.object_uri(key)

    def read_text(self, key: str) -> str:
        try:
            response = self.client.get_object(
                Bucket=self.bucket_name,
                Key=key,
            )

            with response["Body"] as body:
                return body.read().decode("utf-8")

        except (
            BotoCoreError,
            ClientError,
            OSError,
            UnicodeError,
        ) as error:
            raise TemporaryProcessingError(
                "Не удалось прочитать текст из Object Storage."
            ) from error