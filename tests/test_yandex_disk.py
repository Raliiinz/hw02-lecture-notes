import tempfile
import unittest

from pathlib import Path
from unittest.mock import MagicMock, Mock

import requests

from app.errors import (
    PermanentProcessingError,
    TemporaryProcessingError,
)
from app.yandex_disk import API_URL, YandexDiskClient


class YandexDiskClientTest(unittest.TestCase):
    def setUp(self) -> None:
        self.session = Mock()

        self.client = YandexDiskClient(
            session=self.session,
            max_video_bytes=100,
        )

        self.public_url = "https://disk.yandex.ru/i/example"
        self.download_url = (
            "https://downloader.disk.yandex.ru/disk/example"
        )

    def make_response(
        self,
        status_code=200,
        data=None,
        chunks=None,
        headers=None,
    ):
        response = MagicMock()
        response.status_code = status_code
        response.json.return_value = data
        response.iter_content.return_value = iter(chunks or [])
        response.headers = headers or {}
        response.__enter__.return_value = response

        return response

    def make_metadata(self, **overrides) -> dict:
        data = {
            "name": "lecture.mp4",
            "type": "file",
            "mime_type": "video/mp4",
            "size": 6,
        }

        data.update(overrides)
        return data

    def prepare_download(self, chunks, metadata=None):
        self.session.get.side_effect = [
            self.make_response(
                data=metadata if metadata is not None
                else self.make_metadata(),
            ),
            self.make_response(
                data={"href": self.download_url},
            ),
            self.make_response(chunks=chunks),
        ]

    def test_valid_metadata(self) -> None:
        self.session.get.return_value = self.make_response(
            data=self.make_metadata(),
        )

        metadata = self.client.get_metadata(self.public_url)

        self.assertEqual(metadata.name, "lecture.mp4")
        self.assertEqual(metadata.mime_type, "video/mp4")
        self.assertEqual(metadata.size, 6)

        arguments = self.session.get.call_args

        self.assertEqual(arguments.args[0], API_URL)
        self.assertEqual(
            arguments.kwargs["params"],
            {"public_key": self.public_url},
        )

    def test_invalid_url(self) -> None:
        with self.assertRaisesRegex(
            PermanentProcessingError,
            "Некорректная ссылка",
        ):
            self.client.get_metadata("invalid-url")

        self.session.get.assert_not_called()

    def test_foreign_domain(self) -> None:
        with self.assertRaises(PermanentProcessingError):
            self.client.get_metadata(
                "https://example.com/lecture.mp4"
            )

        self.session.get.assert_not_called()

    def test_fake_yandex_domain(self) -> None:
        with self.assertRaises(PermanentProcessingError):
            self.client.get_metadata(
                "https://disk.yandex.ru.example.com/i/video"
            )

        self.session.get.assert_not_called()

    def test_unavailable_public_resource(self) -> None:
        self.session.get.return_value = self.make_response(
            status_code=404,
        )

        with self.assertRaisesRegex(
            PermanentProcessingError,
            "Файл по публичной ссылке недоступен",
        ):
            self.client.get_metadata(self.public_url)

    def test_public_folder(self) -> None:
        self.session.get.return_value = self.make_response(
            data=self.make_metadata(type="dir"),
        )

        with self.assertRaisesRegex(
            PermanentProcessingError,
            "не на папку",
        ):
            self.client.get_metadata(self.public_url)

    def test_invalid_mime_type(self) -> None:
        self.session.get.return_value = self.make_response(
            data=self.make_metadata(mime_type="application/pdf"),
        )

        with self.assertRaisesRegex(
            PermanentProcessingError,
            "Неподдерживаемый формат",
        ):
            self.client.get_metadata(self.public_url)

    def test_empty_video(self) -> None:
        self.session.get.return_value = self.make_response(
            data=self.make_metadata(size=0),
        )

        with self.assertRaisesRegex(
            PermanentProcessingError,
            "Видеофайл пуст",
        ):
            self.client.get_metadata(self.public_url)

    def test_video_too_large(self) -> None:
        self.session.get.return_value = self.make_response(
            data=self.make_metadata(size=101),
        )

        with self.assertRaisesRegex(
            PermanentProcessingError,
            "превышает допустимый предел",
        ):
            self.client.get_metadata(self.public_url)

    def test_temporary_api_error(self) -> None:
        for status_code in (429, 500, 503):
            with self.subTest(status_code=status_code):
                self.session.get.return_value = self.make_response(
                    status_code=status_code,
                )

                with self.assertRaises(TemporaryProcessingError):
                    self.client.get_metadata(self.public_url)

    def test_network_timeout(self) -> None:
        self.session.get.side_effect = requests.Timeout()

        with self.assertRaises(TemporaryProcessingError):
            self.client.get_metadata(self.public_url)

    def test_get_download_url(self) -> None:
        self.session.get.return_value = self.make_response(
            data={"href": self.download_url},
        )

        result = self.client.get_download_url(self.public_url)

        self.assertEqual(result, self.download_url)
        self.assertEqual(
            self.session.get.call_args.args[0],
            f"{API_URL}/download",
        )

    def test_untrusted_download_url(self) -> None:
        self.session.get.return_value = self.make_response(
            data={"href": "https://example.com/video.mp4"},
        )

        with self.assertRaises(TemporaryProcessingError):
            self.client.get_download_url(self.public_url)

    def test_successful_download(self) -> None:
        self.prepare_download([b"abc", b"def"])

        with tempfile.TemporaryDirectory() as directory:
            destination = Path(directory) / "video.mp4"

            metadata = self.client.download(
                self.public_url,
                destination,
            )

            self.assertTrue(destination.exists())
            self.assertEqual(destination.read_bytes(), b"abcdef")
            self.assertEqual(metadata.size, 6)
            self.assertEqual(len(list(Path(directory).iterdir())), 1)

    def test_incomplete_download(self) -> None:
        self.prepare_download([b"abc"])

        with tempfile.TemporaryDirectory() as directory:
            destination = Path(directory) / "video.mp4"

            with self.assertRaises(TemporaryProcessingError):
                self.client.download(
                    self.public_url,
                    destination,
                )

            self.assertFalse(destination.exists())
            self.assertEqual(list(Path(directory).iterdir()), [])

    def test_actual_download_size_limit(self) -> None:
        self.prepare_download([b"a" * 101])

        with tempfile.TemporaryDirectory() as directory:
            destination = Path(directory) / "video.mp4"

            with self.assertRaises(PermanentProcessingError):
                self.client.download(
                    self.public_url,
                    destination,
                )

            self.assertFalse(destination.exists())
            self.assertEqual(list(Path(directory).iterdir()), [])

    def test_download_redirect(self) -> None:
        redirected_url = (
            "https://downloader.dst.yandex.ru/disk/video"
        )

        self.session.get.side_effect = [
            self.make_response(data=self.make_metadata()),
            self.make_response(data={"href": self.download_url}),
            self.make_response(
                status_code=302,
                headers={"Location": redirected_url},
            ),
            self.make_response(chunks=[b"abcdef"]),
        ]

        with tempfile.TemporaryDirectory() as directory:
            destination = Path(directory) / "video.mp4"

            self.client.download(self.public_url, destination)

            self.assertEqual(destination.read_bytes(), b"abcdef")
            self.assertEqual(
                self.session.get.call_args.args[0],
                redirected_url,
            )

    def test_untrusted_redirect(self) -> None:
        self.session.get.side_effect = [
            self.make_response(data=self.make_metadata()),
            self.make_response(data={"href": self.download_url}),
            self.make_response(
                status_code=302,
                headers={
                    "Location": "https://example.com/video.mp4",
                },
            ),
        ]

        with tempfile.TemporaryDirectory() as directory:
            destination = Path(directory) / "video.mp4"

            with self.assertRaises(TemporaryProcessingError):
                self.client.download(
                    self.public_url,
                    destination,
                )

            self.assertFalse(destination.exists())
            self.assertEqual(self.session.get.call_count, 3)


if __name__ == "__main__":
    unittest.main()