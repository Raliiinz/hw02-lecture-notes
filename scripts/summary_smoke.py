import os

from pathlib import Path
from time import monotonic

from app.summarizer import (
    YandexGPTClient,
    LectureSummarizer,
)

from scripts.speechkit_smoke import terraform_output


TRANSCRIPT_PATH = Path("tmp/transcript.txt")
SUMMARY_PATH = Path("tmp/summary.txt")


def main() -> None:
    if SUMMARY_PATH.exists():
        raise RuntimeError(
            "Конспект уже существует. "
            "Удалите его только при необходимости повторной генерации."
        )

    transcript = TRANSCRIPT_PATH.read_text(
        encoding="utf-8"
    ).strip()

    client = YandexGPTClient(
        folder_id=terraform_output("folder_id"),
        token_provider=lambda: os.environ[
            "SUMMARY_TEST_TOKEN"
        ],
    )

    summarizer = LectureSummarizer(client)

    print("Исходный текст:")
    print("Символов:", len(transcript))
    print("Слов:", len(transcript.split()))

    print("\nФормирование конспекта...")

    start = monotonic()

    summary = summarizer.summarize(transcript)

    elapsed = monotonic() - start

    SUMMARY_PATH.write_text(
        summary,
        encoding="utf-8",
    )

    reduction = (
        1 - len(summary) / len(transcript)
    ) * 100

    print("\nКонспект успешно сформирован!")
    print("Символов:", len(summary))
    print("Слов:", len(summary.split()))
    print(f"Сокращение текста: {reduction:.1f}%")
    print(f"Время генерации: {elapsed:.2f} сек.")
    print("Конспект сохранён:", SUMMARY_PATH.resolve())


if __name__ == "__main__":
    main()