import argparse
import json
import os
import subprocess

from pathlib import Path
from uuid import uuid4

import boto3
import requests

from botocore.config import Config

from app.speechkit import SpeechKitClient
from app.storage import ObjectStorage, STORAGE_ENDPOINT


AUDIO_PATH = Path("tmp/audio/part_000.ogg")
STATE_PATH = Path("tmp/speechkit_operation.json")
TRANSCRIPT_PATH = Path("tmp/transcript.txt")


def terraform_output(name: str) -> str:
    return subprocess.check_output(
        [
            "terraform",
            "-chdir=terraform",
            "output",
            "-raw",
            name,
        ],
        text=True,
    ).strip()


def create_clients():
    token = os.environ["SPEECHKIT_TEST_TOKEN"]

    folder_id = terraform_output("folder_id")
    bucket_name = terraform_output("bucket_name")
    secret_id = terraform_output("lockbox_secret_id")

    response = requests.get(
        "https://payload.lockbox.api.cloud.yandex.net/"
        f"lockbox/v1/secrets/{secret_id}/payload",
        headers={
            "Authorization": f"Bearer {token}",
        },
        timeout=15,
    )

    response.raise_for_status()

    credentials = {
        entry["key"]: entry["textValue"]
        for entry in response.json()["entries"]
    }

    s3 = boto3.client(
        "s3",
        endpoint_url=STORAGE_ENDPOINT,
        region_name="ru-central1",
        aws_access_key_id=credentials["AWS_ACCESS_KEY_ID"],
        aws_secret_access_key=credentials["AWS_SECRET_ACCESS_KEY"],
        config=Config(
            signature_version="s3v4",
            request_checksum_calculation="when_required",
            response_checksum_validation="when_required",
            s3={"addressing_style": "path"},
        ),
    )

    storage = ObjectStorage(s3, bucket_name)

    speechkit = SpeechKitClient(
        folder_id=folder_id,
        token_provider=lambda: token,
    )

    return storage, speechkit


def start_recognition(storage, speechkit) -> None:
    if STATE_PATH.exists():
        raise RuntimeError(
            "Операция уже была создана. Используйте команду poll."
        )

    if not AUDIO_PATH.is_file():
        raise FileNotFoundError(AUDIO_PATH)

    key = f"temp/smoke-{uuid4()}/audio/part_000.ogg"

    uri = storage.upload_file(
        file_path=AUDIO_PATH,
        key=key,
        content_type="audio/ogg",
    )

    print("Аудиофайл загружен в Object Storage")

    with requests.get(
        uri,
        stream=True,
        timeout=15,
        allow_redirects=False,
    ) as response:
        if response.status_code not in {403, 404}:
            raise RuntimeError(
                "Не удалось подтвердить приватность объекта: "
                f"HTTP {response.status_code}"
            )

        print(
            "Анонимный доступ запрещён:",
            response.status_code,
        )

    operation_id = speechkit.start_recognition(uri)

    STATE_PATH.write_text(
        json.dumps({
            "operation_id": operation_id,
            "object_key": key,
        }),
        encoding="utf-8",
    )

    print("Распознавание запущено")
    print("Operation ID:", operation_id)
    print("Используйте команду poll для проверки результата")


def poll_recognition(storage, speechkit) -> None:
    state = json.loads(
        STATE_PATH.read_text(encoding="utf-8")
    )

    operation_id = state["operation_id"]

    if not speechkit.is_done(operation_id):
        print("Распознавание ещё выполняется")
        return

    transcript = speechkit.get_recognition(operation_id)

    if not transcript.strip():
        raise RuntimeError(
            "В аудиозаписи не удалось распознать речь"
        )

    TRANSCRIPT_PATH.write_text(
        transcript,
        encoding="utf-8",
    )

    print("Распознавание успешно завершено!")
    print("Количество символов:", len(transcript))
    print("Количество слов:", len(transcript.split()))
    print("Текст сохранён:", TRANSCRIPT_PATH.resolve())

    storage.client.delete_object(
        Bucket=storage.bucket_name,
        Key=state["object_key"],
    )

    print("Временный аудиофайл удалён из Object Storage")


def main() -> None:
    parser = argparse.ArgumentParser()

    parser.add_argument(
        "command",
        choices=["start", "poll"],
    )

    args = parser.parse_args()

    storage, speechkit = create_clients()

    if args.command == "start":
        start_recognition(storage, speechkit)
    else:
        poll_recognition(storage, speechkit)


if __name__ == "__main__":
    main()