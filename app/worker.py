import json
import logging

from pathlib import Path
from tempfile import TemporaryDirectory

from app.audio import AudioExtractor
from app.errors import (
    PermanentProcessingError,
    TemporaryProcessingError,
    QueuePublishError,
)
from app.job_state import JobLease, YdbJobStateStore
from app.models import JobStage
from app.pdf_generator import PdfGenerator
from app.speechkit import SpeechKitClient
from app.storage import ObjectStorage
from app.summarizer import LectureSummarizer
from app.yandex_disk import YandexDiskClient
from app.ymq import YmqJobQueue


logger = logging.getLogger(__name__)

MAX_ATTEMPTS = 3
POLL_DELAY_SECONDS = 10
RETRY_DELAY_SECONDS = 15


class LostLeaseError(Exception):
    """Обработчик больше не владеет блокировкой задачи."""


class Worker:
    def __init__(
        self,
        state_store: YdbJobStateStore,
        queue: YmqJobQueue,
        storage: ObjectStorage,
        disk: YandexDiskClient,
        audio: AudioExtractor,
        speechkit: SpeechKitClient,
        summarizer: LectureSummarizer,
        pdf_generator: PdfGenerator,
    ) -> None:
        self.state_store = state_store
        self.queue = queue
        self.storage = storage
        self.disk = disk
        self.audio = audio
        self.speechkit = speechkit
        self.summarizer = summarizer
        self.pdf_generator = pdf_generator

    @staticmethod
    def require_lease(updated: bool) -> None:
        if not updated:
            raise LostLeaseError()

    def publish(
        self,
        job_id: str,
        stage: JobStage,
        delay_seconds: int = 0,
    ) -> None:
        try:
            self.queue.enqueue(
                job_id,
                stage,
                delay_seconds=delay_seconds,
            )

        except QueuePublishError:
            # Состояние уже сохранено в YDB.
            # Maintenance восстановит сообщение.
            logger.warning(
                "Queue publication failed: job=%s stage=%s",
                job_id,
                stage.value,
            )

    def advance(
        self,
        lease: JobLease,
        next_stage: JobStage,
        delay_seconds: int = 0,
    ) -> None:
        self.require_lease(
            self.state_store.advance(
                lease,
                next_stage,
            )
        )

        self.publish(
            lease.id,
            next_stage,
            delay_seconds,
        )

    def reschedule(
        self,
        lease: JobLease,
        delay_seconds: int,
        count_failure: bool = False,
    ) -> None:
        self.require_lease(
            self.state_store.reschedule(
                lease,
                delay_seconds=delay_seconds,
                count_failure=count_failure,
            )
        )

        self.publish(
            lease.id,
            lease.stage,
            delay_seconds,
        )

    def process(
        self,
        job_id: str,
        stage: JobStage,
    ) -> None:
        lease = self.state_store.claim(
            job_id,
            stage,
        )

        if lease is None:
            logger.info(
                "Job is unavailable: job=%s stage=%s",
                job_id,
                stage.value,
            )

            return

        logger.info(
            "Processing: job=%s stage=%s",
            lease.id,
            lease.stage.value,
        )

        handlers = {
            JobStage.PREPARE: self.prepare,
            JobStage.POLL: self.poll,
            JobStage.SUMMARIZE: self.summarize,
            JobStage.GENERATE_PDF: self.generate_pdf,
        }

        try:
            handlers[lease.stage](lease)

        except LostLeaseError:
            logger.warning(
                "Processing lease lost: job=%s",
                lease.id,
            )

        except PermanentProcessingError as error:
            if not self.state_store.fail(
                lease,
                str(error),
            ):
                logger.warning(
                    "Cannot fail job: lease lost: job=%s",
                    lease.id,
                )

        except TemporaryProcessingError as error:
            self.handle_temporary_error(
                lease,
                error,
            )

    def handle_temporary_error(
        self,
        lease: JobLease,
        error: TemporaryProcessingError,
    ) -> None:
        failure_count = lease.attempt_count + 1

        if failure_count >= MAX_ATTEMPTS:
            message = (
                "Не удалось обработать лекцию "
                "после нескольких попыток. "
                f"{error}"
            )

            if not self.state_store.fail(
                lease,
                message,
            ):
                logger.warning(
                    "Cannot fail job: lease lost: job=%s",
                    lease.id,
                )

            return

        delay = RETRY_DELAY_SECONDS * (
            2 ** lease.attempt_count
        )

        try:
            self.reschedule(
                lease,
                delay_seconds=delay,
                count_failure=True,
            )

        except LostLeaseError:
            logger.warning(
                "Cannot reschedule: lease lost: job=%s",
                lease.id,
            )

    @staticmethod
    def temp_prefix(lease: JobLease) -> str:
        return f"temp/{lease.id}/"

    def prepare_audio(
        self,
        lease: JobLease,
    ) -> list[str]:
        prefix = self.temp_prefix(lease)
        manifest_key = f"{prefix}audio_manifest.json"

        # Если аудио уже подготовлено, используем его повторно.
        if self.storage.object_exists(manifest_key):
            try:
                keys = json.loads(
                    self.storage.read_text(manifest_key)
                )

            except (ValueError, TypeError) as error:
                raise PermanentProcessingError(
                    "Повреждены данные аудиофрагментов."
                ) from error

            if (
                not isinstance(keys, list)
                or not keys
                or any(
                    not isinstance(key, str)
                    or key != (
                        f"{prefix}audio/part_{index:03d}.ogg"
                    )
                    for index, key in enumerate(keys)
                )
            ):
                raise PermanentProcessingError(
                    "Некорректный список аудиофрагментов."
                )

            return keys

        if lease.operation_ids:
            raise PermanentProcessingError(
                "Не удалось восстановить данные "
                "подготовленных аудиофрагментов."
            )

        with TemporaryDirectory(
            prefix="lecture-notes-"
        ) as directory:
            root = Path(directory)

            video_path = root / "video.mp4"
            audio_dir = root / "audio"

            self.disk.download(
                lease.video_url,
                video_path,
            )

            self.storage.upload_file(
                file_path=video_path,
                key=f"{prefix}video.mp4",
                content_type="video/mp4",
            )

            audio_paths = self.audio.extract(
                video_path,
                audio_dir,
            )

            if not audio_paths:
                raise PermanentProcessingError(
                    "Не удалось извлечь аудиодорожку."
                )

            audio_keys = []

            for index, audio_path in enumerate(
                sorted(audio_paths)
            ):
                key = (
                    f"{prefix}audio/part_{index:03d}.ogg"
                )

                self.storage.upload_file(
                    file_path=audio_path,
                    key=key,
                    content_type="audio/ogg",
                )

                audio_keys.append(key)

            # Сохраняем список только после загрузки всех частей.
            self.storage.upload_text(
                text=json.dumps(audio_keys),
                key=manifest_key,
            )

        return audio_keys

    def prepare(
        self,
        lease: JobLease,
    ) -> None:
        audio_keys = self.prepare_audio(lease)

        operation_ids = list(lease.operation_ids)

        if len(operation_ids) > len(audio_keys):
            raise PermanentProcessingError(
                "Некорректное состояние "
                "операций распознавания речи."
            )

        # Продолжаем с первого аудиофрагмента,
        # для которого ещё нет сохранённой операции.
        for key in audio_keys[len(operation_ids):]:
            operation_id = (
                self.speechkit.start_recognition(
                    self.storage.object_uri(key)
                )
            )

            operation_ids.append(operation_id)

            self.require_lease(
                self.state_store.save_operations(
                    lease,
                    operation_ids.copy(),
                )
            )

        self.advance(
            lease,
            JobStage.POLL,
            delay_seconds=POLL_DELAY_SECONDS,
        )

    def poll(
        self,
        lease: JobLease,
    ) -> None:
        if not lease.operation_ids:
            raise PermanentProcessingError(
                "Не найдены операции распознавания речи."
            )

        prefix = self.temp_prefix(lease)
        transcript_key = f"{prefix}transcript.txt"

        # Расшифровка могла сохраниться до сбоя Worker.
        if self.storage.object_exists(transcript_key):
            self.advance(
                lease,
                JobStage.SUMMARIZE,
            )

            return

        for operation_id in lease.operation_ids:
            if not self.speechkit.is_done(operation_id):
                self.reschedule(
                    lease,
                    delay_seconds=POLL_DELAY_SECONDS,
                )

                return

        fragments = []

        for operation_id in lease.operation_ids:
            text = self.speechkit.get_recognition(
                operation_id
            )

            if text.strip():
                fragments.append(text.strip())

        transcript = "\n\n".join(fragments)

        if not transcript:
            raise PermanentProcessingError(
                "В аудиозаписи не удалось "
                "распознать речь."
            )

        self.storage.upload_text(
            text=transcript,
            key=transcript_key,
        )

        self.advance(
            lease,
            JobStage.SUMMARIZE,
        )

    def summarize(
        self,
        lease: JobLease,
    ) -> None:
        prefix = self.temp_prefix(lease)

        transcript_key = f"{prefix}transcript.txt"
        summary_key = f"{prefix}summary.txt"

        if not self.storage.object_exists(summary_key):
            transcript = self.storage.read_text(
                transcript_key
            )

            summary = self.summarizer.summarize(
                transcript
            )

            self.storage.upload_text(
                text=summary,
                key=summary_key,
            )

        self.advance(
            lease,
            JobStage.GENERATE_PDF,
        )

    def generate_pdf(
        self,
        lease: JobLease,
    ) -> None:
        prefix = self.temp_prefix(lease)
        pdf_key = f"results/{lease.id}.pdf"

        if not self.storage.object_exists(pdf_key):
            summary = self.storage.read_text(
                f"{prefix}summary.txt"
            )

            with TemporaryDirectory(
                prefix="lecture-pdf-"
            ) as directory:
                path = Path(directory) / "lecture.pdf"

                self.pdf_generator.generate(
                    title=lease.title,
                    summary=summary,
                    output_path=path,
                )

                pdf_key = self.storage.upload_pdf(
                    file_path=path,
                    job_id=lease.id,
                )

        self.require_lease(
            self.state_store.complete(
                lease,
                pdf_key,
            )
        )

        logger.info(
            "Job completed: job=%s",
            lease.id,
        )