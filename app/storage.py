from pathlib import Path
from urllib.parse import quote
from uuid import UUID
from botocore.exceptions import BotoCoreError, ClientError

from app.errors import (
    PermanentProcessingError,
    TemporaryProcessingError,
)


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

    def upload_pdf(
        self,
        file_path: Path,
        job_id: str,
    ) -> str:
        key = f"results/{UUID(job_id)}.pdf"

        self.upload_file(
            file_path=file_path,
            key=key,
            content_type="application/pdf",
        )

        return key

    def create_download_url(
        self,
        key: str,
    ) -> str:
        if not (
            key.startswith("results/")
            and key.endswith(".pdf")
        ):
            raise ValueError(
                "Недопустимый ключ PDF-документа"
            )

        try:
            return self.client.generate_presigned_url(
                ClientMethod="get_object",
                Params={
                    "Bucket": self.bucket_name,
                    "Key": key,
                    "ResponseContentDisposition": (
                        'attachment; filename="lecture-notes.pdf"'
                    ),
                },
                ExpiresIn=300,
                HttpMethod="GET",
            )

        except (BotoCoreError, ClientError) as error:
            raise TemporaryProcessingError(
                "Не удалось сформировать ссылку "
                "для скачивания PDF."
            ) from error

    def object_exists(self, key: str) -> bool:
        try:
            self.client.head_object(
                Bucket=self.bucket_name,
                Key=key,
            )

            return True

        except ClientError as error:
            code = error.response.get(
                "Error", {}
            ).get("Code")

            if code in {"404", "NoSuchKey", "NotFound"}:
                return False

            raise TemporaryProcessingError(
                "Не удалось проверить наличие объекта "
                "в Object Storage."
            ) from error

        except BotoCoreError as error:
            raise TemporaryProcessingError(
                "Ошибка соединения с Object Storage."
            ) from error

    def delete_job_temp(self, job_id: str) -> int:
        prefix = f"temp/{UUID(job_id)}/"

        deleted = 0

        try:
            for _ in range(10):
                response = self.client.list_objects_v2(
                    Bucket=self.bucket_name,
                    Prefix=prefix,
                    MaxKeys=100,
                )

                objects = response.get("Contents", [])

                if not objects:
                    if response.get("IsTruncated"):
                        raise TemporaryProcessingError(
                            "Получен неполный список "
                            "временных объектов."
                        )

                    return deleted

                for item in objects:
                    key = item["Key"]

                    if not key.startswith(prefix):
                        raise PermanentProcessingError(
                            "Обнаружен недопустимый "
                            "ключ временного объекта."
                        )

                    self.client.delete_object(
                        Bucket=self.bucket_name,
                        Key=key,
                    )

                    deleted += 1

            raise TemporaryProcessingError(
                "Не удалось удалить все временные "
                "файлы за один вызов."
            )

        except (BotoCoreError, ClientError) as error:
            raise TemporaryProcessingError(
                "Не удалось удалить временные "
                "файлы из Object Storage."
            ) from error

    def delete_failed_pdf(self, job_id: str) -> None:
        key = f"results/{UUID(job_id)}.pdf"

        try:
            self.client.delete_object(
                Bucket=self.bucket_name,
                Key=key,
            )

        except (BotoCoreError, ClientError) as error:
            raise TemporaryProcessingError(
                "Не удалось удалить PDF "
                "неуспешной задачи."
            ) from error
