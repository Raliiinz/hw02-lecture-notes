from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo


ROOT = Path(__file__).resolve().parents[1]
BUILD_DIR = ROOT / "build"
OUTPUT_PATH = BUILD_DIR / "function.zip"

MAX_ARCHIVE_SIZE = 3_500_000


def collect_files() -> list[Path]:
    files = [
        ROOT / "main.py",
        ROOT / "requirements.txt",
        ROOT / "app/fonts/NotoSans-Regular.ttf",
        ROOT / "app/fonts/NotoSans-Bold.ttf",
        ROOT / "app/fonts/LICENSE",
    ]

    files.extend(
        (ROOT / "app").glob("*.py")
    )

    files.extend(
        (ROOT / "app/templates").glob("*.html")
    )

    required = {
        "main.py",
        "requirements.txt",
        "app/__init__.py",
        "app/handlers.py",
        "app/cloud.py",
        "app/worker.py",
        "app/maintenance.py",
        "app/templates/base.html",
        "app/templates/index.html",
        "app/templates/jobs.html",
        "app/fonts/NotoSans-Regular.ttf",
        "app/fonts/NotoSans-Bold.ttf",
        "app/fonts/LICENSE",
    }

    available = {
        path.relative_to(ROOT).as_posix()
        for path in files
    }

    missing = required - available

    if missing:
        raise RuntimeError(
            f"Отсутствуют обязательные файлы: {missing}"
        )

    for path in files:
        if not path.is_file() or path.is_symlink():
            raise RuntimeError(
                f"Недопустимый файл: {path}"
            )

    return sorted(set(files))


def build_package() -> Path:
    files = collect_files()

    BUILD_DIR.mkdir(
        parents=True,
        exist_ok=True,
    )

    with ZipFile(
        OUTPUT_PATH,
        mode="w",
        compression=ZIP_DEFLATED,
        compresslevel=9,
    ) as archive:
        for path in files:
            name = path.relative_to(ROOT).as_posix()

            info = ZipInfo(
                filename=name,
                date_time=(2020, 1, 1, 0, 0, 0),
            )

            info.compress_type = ZIP_DEFLATED
            info.external_attr = 0o100644 << 16

            archive.writestr(
                info,
                path.read_bytes(),
                compresslevel=9,
            )

    expected_names = {
        path.relative_to(ROOT).as_posix()
        for path in files
    }

    with ZipFile(OUTPUT_PATH) as archive:
        if set(archive.namelist()) != expected_names:
            raise RuntimeError(
                "Некорректное содержимое архива."
            )

        if archive.testzip() is not None:
            raise RuntimeError(
                "Архив содержит повреждённые файлы."
            )

    size = OUTPUT_PATH.stat().st_size

    if size > MAX_ARCHIVE_SIZE:
        raise RuntimeError(
            "Размер ZIP-архива превышает "
            "допустимое ограничение упаковки."
        )

    print("Архив успешно сформирован")
    print(f"Путь: {OUTPUT_PATH}")
    print(f"Количество файлов: {len(files)}")
    print(f"Размер: {size / 1024:.2f} КиБ")

    return OUTPUT_PATH


if __name__ == "__main__":
    build_package()