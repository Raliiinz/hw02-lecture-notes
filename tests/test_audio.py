import subprocess
import tempfile
import unittest

from pathlib import Path
from unittest.mock import patch

import imageio_ffmpeg

from app.audio import AudioExtractor
from app.errors import (
    PermanentProcessingError,
    TemporaryProcessingError,
)


class AudioExtractorTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        directory = tempfile.TemporaryDirectory()
        cls.addClassCleanup(directory.cleanup)

        cls.fixtures = Path(directory.name)

        cls.ffmpeg = imageio_ffmpeg.get_ffmpeg_exe()

        cls.video_path = cls.fixtures / "video.mp4"
        cls.silent_video_path = cls.fixtures / "silent.mp4"

        subprocess.run(
            [
                cls.ffmpeg,
                "-hide_banner",
                "-loglevel", "error",
                "-f", "lavfi",
                "-i", "color=c=black:s=64x64:r=10",
                "-f", "lavfi",
                "-i", "sine=frequency=440:sample_rate=48000",
                "-t", "2.4",
                "-c:v", "mpeg4",
                "-c:a", "aac",
                "-ac", "2",
                str(cls.video_path),
            ],
            check=True,
            capture_output=True,
            timeout=30,
        )

        subprocess.run(
            [
                cls.ffmpeg,
                "-hide_banner",
                "-loglevel", "error",
                "-f", "lavfi",
                "-i", "color=c=black:s=64x64:r=10",
                "-t", "1",
                "-c:v", "mpeg4",
                str(cls.silent_video_path),
            ],
            check=True,
            capture_output=True,
            timeout=30,
        )

    def setUp(self) -> None:
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)

        self.directory = Path(directory.name)
        self.output_dir = self.directory / "audio"

        self.extractor = AudioExtractor()

    def test_extract_short_video(self) -> None:
        files = self.extractor.extract(
            self.video_path,
            self.output_dir,
        )

        self.assertEqual(len(files), 1)
        self.assertEqual(files[0].name, "part_000.ogg")
        self.assertTrue(files[0].is_file())
        self.assertGreater(files[0].stat().st_size, 0)
        self.assertEqual(
            len(list(self.output_dir.iterdir())),
            1,
        )

    def test_split_audio_into_segments(self) -> None:
        extractor = AudioExtractor(
            segment_seconds=1,
        )

        files = extractor.extract(
            self.video_path,
            self.output_dir,
        )

        self.assertEqual(
            [file.name for file in files],
            [
                "part_000.ogg",
                "part_001.ogg",
                "part_002.ogg",
            ],
        )

        for file in files:
            self.assertGreater(file.stat().st_size, 0)

    def test_audio_format_and_mono(self) -> None:
        files = self.extractor.extract(
            self.video_path,
            self.output_dir,
        )

        self.assertEqual(
            files[0].read_bytes()[:4],
            b"OggS",
        )

        result = subprocess.run(
            [
                self.ffmpeg,
                "-hide_banner",
                "-i", str(files[0]),
                "-f", "null",
                "-",
            ],
            capture_output=True,
            text=True,
            check=True,
            timeout=30,
        )

        self.assertIn("Audio: opus", result.stderr)
        self.assertIn("48000 Hz, mono", result.stderr)

    def test_video_without_audio(self) -> None:
        with self.assertRaisesRegex(
            PermanentProcessingError,
            "не содержит аудиодорожку",
        ):
            self.extractor.extract(
                self.silent_video_path,
                self.output_dir,
            )

        self.assertFalse(self.output_dir.exists())

    def test_corrupted_video(self) -> None:
        corrupted_video = self.directory / "corrupted.mp4"

        corrupted_video.write_bytes(
            b"not a valid video file"
        )

        with self.assertRaises(PermanentProcessingError):
            self.extractor.extract(
                corrupted_video,
                self.output_dir,
            )

        self.assertFalse(self.output_dir.exists())

    def test_missing_video(self) -> None:
        with self.assertRaisesRegex(
            PermanentProcessingError,
            "Видеофайл не найден",
        ):
            self.extractor.extract(
                self.directory / "missing.mp4",
                self.output_dir,
            )

        self.assertFalse(self.output_dir.exists())

    def test_audio_duration_limit(self) -> None:
        extractor = AudioExtractor(
            segment_seconds=1,
            max_duration_seconds=1,
        )

        with self.assertRaisesRegex(
            PermanentProcessingError,
            "Длительность аудиодорожки превышает",
        ):
            extractor.extract(
                self.video_path,
                self.output_dir,
            )

        self.assertFalse(self.output_dir.exists())

    def test_existing_output_directory(self) -> None:
        self.output_dir.mkdir()

        existing_file = self.output_dir / "existing.txt"
        existing_file.write_text("test")

        with self.assertRaises(ValueError):
            self.extractor.extract(
                self.video_path,
                self.output_dir,
            )

        self.assertTrue(existing_file.exists())

    def test_ffmpeg_timeout(self) -> None:
        with patch(
            "app.audio.subprocess.run",
            side_effect=subprocess.TimeoutExpired(
                cmd=["ffmpeg"],
                timeout=120,
            ),
        ):
            with self.assertRaisesRegex(
                TemporaryProcessingError,
                "Превышено время",
            ):
                self.extractor.extract(
                    self.video_path,
                    self.output_dir,
                )

        self.assertFalse(self.output_dir.exists())

    def test_ffmpeg_aborted(self) -> None:
        with patch(
            "app.audio.subprocess.run",
            return_value=subprocess.CompletedProcess(
                args=["ffmpeg"],
                returncode=-6,
                stdout="",
                stderr="epoll_wait error: Bad file descriptor",
            ),
        ):
            with self.assertRaisesRegex(
                TemporaryProcessingError,
                "внутренний сбой",
            ):
                self.extractor.extract(
                    self.video_path,
                    self.output_dir,
                )

        self.assertFalse(self.output_dir.exists())
        
if __name__ == "__main__":
    unittest.main()