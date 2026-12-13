import csv
import shutil
import subprocess
import logging
from pathlib import Path
import os
import sys
import imageio_ffmpeg

from app.errors import (
    PermanentProcessingError,
    TemporaryProcessingError,
)

logger = logging.getLogger(__name__)
DEFAULT_SEGMENT_SECONDS = 30 * 60
DEFAULT_MAX_DURATION_SECONDS = 8 * 60 * 60
DEFAULT_TIMEOUT_SECONDS = 120


class AudioExtractor:
    def __init__(
        self,
        segment_seconds: int = DEFAULT_SEGMENT_SECONDS,
        max_duration_seconds: int = DEFAULT_MAX_DURATION_SECONDS,
        timeout_seconds: int = DEFAULT_TIMEOUT_SECONDS,
    ) -> None:
        if not 0 < segment_seconds <= DEFAULT_SEGMENT_SECONDS:
            raise ValueError(
                "Длительность фрагмента должна быть от 1 до 1800 секунд"
            )

        if not 0 < max_duration_seconds <= DEFAULT_MAX_DURATION_SECONDS:
            raise ValueError(
                "Допустимая длительность аудио — до 8 часов"
            )

        if timeout_seconds <= 0:
            raise ValueError("Таймаут должен быть положительным")

        self.segment_seconds = segment_seconds
        self.max_duration_seconds = max_duration_seconds
        self.timeout_seconds = timeout_seconds

    def extract(
        self,
        video_path: Path,
        output_dir: Path,
    ) -> list[Path]:
        video_path = Path(video_path).resolve()
        output_dir = Path(output_dir).resolve()

        if not video_path.is_file():
            raise PermanentProcessingError(
                "Видеофайл не найден."
            )

        if output_dir.exists():
            raise ValueError(
                "Директория для аудиофрагментов уже существует"
            )

        try:
            ffmpeg = imageio_ffmpeg.get_ffmpeg_exe()

            logger.info(
                "FFmpeg executable: %s",
                ffmpeg,
            )

        except RuntimeError as error:
            logger.exception(
                "FFmpeg executable discovery failed"
            )

            raise TemporaryProcessingError(
                "Не удалось найти исполняемый файл FFmpeg."
            ) from error

        try:
            output_dir.mkdir(parents=True, exist_ok=False)
        except OSError as error:
            raise TemporaryProcessingError(
                "Не удалось создать директорию для аудиофайлов."
            ) from error

        segment_pattern = output_dir / "part_%03d.ogg"
        segment_list = output_dir / "segments.csv"

        command = [
            ffmpeg,
            "-hide_banner",
            "-loglevel", "error",
            "-nostdin",
            "-n",

            "-protocol_whitelist", "file,pipe",
            "-f", "mov",
            "-i", str(video_path),

            "-map", "0:a:0",
            "-vn",
            "-sn",
            "-dn",
            "-map_metadata", "-1",
            "-map_chapters", "-1",

            "-ac", "1",
            "-ar", "48000",
            "-c:a", "libopus",
            "-b:a", "32k",
            "-vbr", "off",

            "-t", str(self.max_duration_seconds + 1),

            "-f", "segment",
            "-segment_format", "ogg",
            "-segment_time", str(self.segment_seconds),
            "-reset_timestamps", "1",
            "-segment_list", str(segment_list),
            "-segment_list_type", "csv",

            str(segment_pattern),
        ]

        success = False

        try:
            result = subprocess.run(
                command,
                capture_output=True,
                text=True,
                errors="replace",
                timeout=self.timeout_seconds,
                check=False,
                close_fds=sys.platform != "linux",
                env=(
                    {
                        "PATH": os.defpath,
                        "LANG": "C.UTF-8",
                    }
                    if sys.platform == "linux"
                    else None
                ),
            )

            if result.returncode != 0:
                logger.error(
                    "FFmpeg failed: returncode=%s, "
                    "stderr=%r, input_size=%s",
                    result.returncode,
                    result.stderr[-4000:],
                    video_path.stat().st_size,
                )

                if result.returncode < 0:
                    raise TemporaryProcessingError(
                        "Произошёл внутренний сбой "
                        "при извлечении аудиодорожки."
                    )

                self.handle_ffmpeg_error(result.stderr)

            audio_files = sorted(
                output_dir.glob("part_*.ogg")
            )

            if not audio_files or any(
                file.stat().st_size == 0
                for file in audio_files
            ):
                raise PermanentProcessingError(
                    "Не удалось извлечь аудиодорожку из видео."
                )

            with segment_list.open(
                encoding="utf-8",
                newline="",
            ) as file:
                rows = list(csv.reader(file))

            if len(rows) != len(audio_files):
                raise TemporaryProcessingError(
                    "Не удалось определить длительность аудиофрагментов."
                )

            try:
                duration = max(
                    float(row[2])
                    for row in rows
                )
            except (ValueError, IndexError) as error:
                raise TemporaryProcessingError(
                    "Некорректные данные о длительности аудио."
                ) from error

            if duration > self.max_duration_seconds + 0.1:
                raise PermanentProcessingError(
                    "Длительность аудиодорожки превышает "
                    "допустимый предел обработки."
                )

            segment_list.unlink()

            success = True

            return audio_files

        except subprocess.TimeoutExpired as error:
            raise TemporaryProcessingError(
                "Превышено время извлечения аудиодорожки."
            ) from error

        except OSError as error:
            logger.exception(
                "FFmpeg execution or audio file operation failed"
            )

            raise TemporaryProcessingError(
                "Не удалось обработать или сохранить аудиофайлы."
            ) from error

        finally:
            if not success:
                shutil.rmtree(
                    output_dir,
                    ignore_errors=True,
                )

    @staticmethod
    def handle_ffmpeg_error(stderr: str) -> None:
        message = stderr.lower()

        if (
            "matches no streams" in message
            or "does not contain any stream" in message
        ):
            raise PermanentProcessingError(
                "Видеофайл не содержит аудиодорожку."
            )

        if (
            "no space left" in message
            or "disk quota exceeded" in message
            or "permission denied" in message
        ):
            raise TemporaryProcessingError(
                "Недостаточно места или прав для сохранения аудио."
            )

        if "unknown encoder" in message:
            raise TemporaryProcessingError(
                "Необходимый аудиокодек FFmpeg недоступен."
            )

        raise PermanentProcessingError(
            "Не удалось извлечь аудиодорожку. "
            "Видеофайл повреждён или имеет неподдерживаемый формат."
        )