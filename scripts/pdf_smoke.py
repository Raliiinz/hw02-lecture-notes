import argparse

from pathlib import Path
from uuid import uuid4

import requests

from pypdf import PdfReader

from app.pdf_generator import PdfGenerator
from scripts.speechkit_smoke import create_clients


SUMMARY_PATH = Path("tmp/summary.txt")
PDF_PATH = Path("tmp/lecture_notes.pdf")

TITLE = "Курсовая работа — тестовый конспект"


def verify_cloud_storage(pdf_path: Path) -> None:
    storage, _ = create_clients()

    job_id = str(uuid4())

    key = storage.upload_pdf(
        file_path=pdf_path,
        job_id=job_id,
    )

    try:
        print("PDF загружен в Object Storage")

        with requests.get(
            storage.object_uri(key),
            timeout=15,
            stream=True,
            allow_redirects=False,
        ) as response:
            if response.status_code not in {403, 404}:
                raise RuntimeError(
                    "Не удалось подтвердить приватность PDF."
                )

            print(
                "Анонимный доступ запрещён:",
                response.status_code,
            )

        signed_url = storage.create_download_url(key)

        print("Подписанная ссылка сформирована")

        with requests.get(
            signed_url,
            timeout=30,
            allow_redirects=False,
        ) as response:
            if response.status_code != 200:
                raise RuntimeError(
                    "Не удалось скачать PDF: "
                    f"HTTP {response.status_code}"
                )

            if response.content != pdf_path.read_bytes():
                raise RuntimeError(
                    "Содержимое скачанного PDF отличается."
                )

        print("PDF успешно скачан")
        print("Содержимое файлов совпадает")

    except requests.RequestException:
        raise RuntimeError(
            "Ошибка соединения при проверке Object Storage."
        ) from None

    finally:
        storage.client.delete_object(
            Bucket=storage.bucket_name,
            Key=key,
        )

        print("Тестовый объект удалён")


def main() -> None:
    parser = argparse.ArgumentParser()

    parser.add_argument(
        "--cloud",
        action="store_true",
        help="Проверить загрузку и скачивание PDF",
    )

    args = parser.parse_args()

    summary = SUMMARY_PATH.read_text(
        encoding="utf-8"
    )

    generator = PdfGenerator()

    path = generator.generate(
        title=TITLE,
        summary=summary,
        output_path=PDF_PATH,
    )

    reader = PdfReader(path)

    print("PDF успешно сформирован!")
    print("Название:", reader.metadata.title)
    print("Количество страниц:", len(reader.pages))
    print(
        f"Размер файла: {path.stat().st_size / 1024:.2f} КиБ"
    )
    print("Файл сохранён:", path.resolve())

    if args.cloud:
        verify_cloud_storage(path)


if __name__ == "__main__":
    main()