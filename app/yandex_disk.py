from dataclasses import dataclass
from pathlib import Path
from tempfile import NamedTemporaryFile
from time import monotonic
from urllib.parse import urljoin, urlsplit

import requests

from app.errors import (
    PermanentProcessingError,
    TemporaryProcessingError,
)


API_URL = "https://cloud-api.yandex.net/v1/disk/public/resources"

ALLOWED_HOSTS = {
    "disk.yandex.ru",
    "disk.yandex.com",
    "disk.yandex.kz",
    "disk.yandex.by",
    "yadi.sk",
}

DEFAULT_MAX_VIDEO_BYTES = 350 * 1024 * 1024
CHUNK_SIZE = 1024 * 1024


@dataclass(frozen=True)
class VideoMetadata:
    name: str
    size: int
    mime_type: str


class YandexDiskClient:
    def __init__(
        self,
        session: requests.Session | None = None,
        max_video_bytes: int = DEFAULT_MAX_VIDEO_BYTES,
        download_timeout: int = 120,
    ) -> None:
        self.session = session if session is not None else requests.Session()
        self.max_video_bytes = max_video_bytes
        self.download_timeout = download_timeout

        if max_video_bytes <= 0 or download_timeout <= 0:
            raise ValueError("Ограничения скачивания должны быть положительными")

    @staticmethod
    def validate_public_url(public_url: str) -> str:
        public_url = public_url.strip()

        try:
            parsed = urlsplit(public_url)

            valid = (
                parsed.scheme in {"http", "https"}
                and parsed.hostname in ALLOWED_HOSTS
                and parsed.username is None
                and parsed.password is None
                and parsed.port in {None, 80, 443}
                and bool(parsed.path.strip("/"))
            )

        except ValueError:
            valid = False

        if not valid:
            raise PermanentProcessingError(
                "Некорректная ссылка на видеофайл. "
                "Необходима публичная ссылка на Яндекс Диск."
            )

        return public_url

    @staticmethod
    def validate_download_url(download_url: str) -> None:
        try:
            parsed = urlsplit(download_url)
            host = parsed.hostname or ""

            trusted_host = any(
                host == domain or host.endswith("." + domain)
                for domain in (
                    "yandex.ru",
                    "yandex.net",
                    "yandex.com",
                )
            )

            valid = (
                parsed.scheme == "https"
                and trusted_host
                and parsed.username is None
                and parsed.password is None
                and parsed.port in {None, 443}
            )

        except ValueError:
            valid = False

        if not valid:
            raise TemporaryProcessingError(
                "Яндекс Диск вернул некорректный адрес скачивания."
            )

    @staticmethod
    def check_status(
        response: requests.Response,
        downloading: bool = False,
    ) -> None:
        status = response.status_code

        if 200 <= status < 300:
            return

        if status == 400 and not downloading:
            raise PermanentProcessingError(
                "Некорректная ссылка на видеофайл Яндекс Диска."
            )

        if status in {401, 403, 404, 410}:
            if downloading:
                raise TemporaryProcessingError(
                    "Не удалось скачать видеофайл с Яндекс Диска."
                )

            raise PermanentProcessingError(
                "Файл по публичной ссылке недоступен."
            )

        if status in {408, 423, 429} or 500 <= status < 600:
            raise TemporaryProcessingError(
                "Яндекс Диск временно недоступен. "
                "Не удалось выполнить запрос."
            )

        raise TemporaryProcessingError(
            f"Яндекс Диск вернул неожиданный ответ: HTTP {status}."
        )

    def request_json(
        self,
        endpoint: str,
        public_url: str,
    ) -> dict:
        try:
            with self.session.get(
                endpoint,
                params={"public_key": public_url},
                timeout=(5, 15),
                allow_redirects=False,
            ) as response:
                self.check_status(response)
                data = response.json()

        except requests.RequestException as error:
            raise TemporaryProcessingError(
                "Ошибка соединения с API Яндекс Диска."
            ) from error

        except ValueError as error:
            raise TemporaryProcessingError(
                "API Яндекс Диска вернул некорректные данные."
            ) from error

        if not isinstance(data, dict):
            raise TemporaryProcessingError(
                "API Яндекс Диска вернул некорректные данные."
            )

        return data

    def get_metadata(self, public_url: str) -> VideoMetadata:
        public_url = self.validate_public_url(public_url)

        data = self.request_json(API_URL, public_url)

        if data.get("type") != "file":
            raise PermanentProcessingError(
                "Публичная ссылка должна вести на файл, а не на папку."
            )

        if data.get("mime_type") != "video/mp4":
            raise PermanentProcessingError(
                "Неподдерживаемый формат файла. "
                "Необходим видеофайл в формате MP4."
            )

        size = data.get("size")

        if type(size) is not int or size < 0:
            raise TemporaryProcessingError(
                "Не удалось определить размер видеофайла."
            )

        if size == 0:
            raise PermanentProcessingError(
                "Видеофайл пуст."
            )

        if size > self.max_video_bytes:
            raise PermanentProcessingError(
                "Размер видеофайла превышает допустимый предел."
            )

        return VideoMetadata(
            name=data.get("name") or "video.mp4",
            size=size,
            mime_type=data["mime_type"],
        )

    def get_download_url(self, public_url: str) -> str:
        public_url = self.validate_public_url(public_url)

        data = self.request_json(
            f"{API_URL}/download",
            public_url,
        )

        download_url = data.get("href")

        if not isinstance(download_url, str) or not download_url:
            raise TemporaryProcessingError(
                "Не удалось получить ссылку для скачивания видеофайла."
            )

        self.validate_download_url(download_url)

        return download_url

    def download(
        self,
        public_url: str,
        destination: Path,
    ) -> VideoMetadata:
        metadata = self.get_metadata(public_url)
        download_url = self.get_download_url(public_url)

        destination = Path(destination)
        temporary_path = None

        deadline = monotonic() + self.download_timeout
        downloaded_bytes = 0

        try:
            destination.parent.mkdir(
                parents=True,
                exist_ok=True,
            )

            for _ in range(6):
                self.validate_download_url(download_url)

                if monotonic() >= deadline:
                    raise TemporaryProcessingError(
                        "Превышено время скачивания видеофайла."
                    )

                with self.session.get(
                    download_url,
                    stream=True,
                    timeout=(5, 15),
                    allow_redirects=False,
                ) as response:

                    if response.status_code in {301, 302, 303, 307, 308}:
                        location = response.headers.get("Location")

                        if not location:
                            raise TemporaryProcessingError(
                                "Не удалось получить адрес скачивания."
                            )

                        download_url = urljoin(download_url, location)
                        continue

                    self.check_status(
                        response,
                        downloading=True,
                    )

                    with NamedTemporaryFile(
                        mode="wb",
                        dir=destination.parent,
                        suffix=".part",
                        delete=False,
                    ) as file:
                        temporary_path = Path(file.name)

                        for chunk in response.iter_content(
                            chunk_size=CHUNK_SIZE
                        ):
                            if monotonic() >= deadline:
                                raise TemporaryProcessingError(
                                    "Превышено время скачивания видеофайла."
                                )

                            if not chunk:
                                continue

                            downloaded_bytes += len(chunk)

                            if downloaded_bytes > self.max_video_bytes:
                                raise PermanentProcessingError(
                                    "Размер видеофайла превышает "
                                    "допустимый предел."
                                )

                            file.write(chunk)

                    if downloaded_bytes != metadata.size:
                        raise TemporaryProcessingError(
                            "Видеофайл скачан не полностью "
                            "или его размер изменился."
                        )

                    temporary_path.replace(destination)
                    return metadata

            raise TemporaryProcessingError(
                "Слишком много перенаправлений при скачивании видео."
            )

        except requests.RequestException as error:
            raise TemporaryProcessingError(
                "Ошибка соединения при скачивании видеофайла."
            ) from error

        except OSError as error:
            raise TemporaryProcessingError(
                "Не удалось сохранить видеофайл."
            ) from error

        finally:
            if temporary_path is not None:
                temporary_path.unlink(missing_ok=True)