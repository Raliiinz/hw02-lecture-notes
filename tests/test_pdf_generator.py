import tempfile
import unittest

from pathlib import Path

from pypdf import PdfReader

from app.errors import PermanentProcessingError
from app.pdf_generator import PdfGenerator


class PdfGeneratorTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.generator = PdfGenerator()

    def setUp(self) -> None:
        self.directory = tempfile.TemporaryDirectory()

        self.addCleanup(self.directory.cleanup)

        self.output_path = (
            Path(self.directory.name) / "lecture.pdf"
        )

    def read_text(self) -> str:
        reader = PdfReader(self.output_path)

        return "\n".join(
            page.extract_text()
            for page in reader.pages
        )

    def test_generate_pdf_with_title(self) -> None:
        title = "ВвОТ: Лекция № 1"

        result = self.generator.generate(
            title=title,
            summary="Основы облачных технологий.",
            output_path=self.output_path,
        )

        self.assertEqual(result, self.output_path)
        self.assertTrue(result.is_file())

        self.assertTrue(
            result.read_bytes().startswith(b"%PDF-")
        )

        self.assertIn(title, self.read_text())

        self.assertIn(
            "Основы облачных технологий.",
            self.read_text(),
        )

        reader = PdfReader(result)

        self.assertEqual(
            reader.metadata.title,
            title,
        )

    def test_markdown_content(self) -> None:
        summary = (
            "## Основные понятия\n\n"
            "### Облачные сервисы\n\n"
            "- **Object Storage** — хранение файлов.\n"
            "- YDB — база данных.\n"
            "1. Создание задачи.\n"
            "2. Обработка задачи.\n\n"
            "Итоговый вывод."
        )

        self.generator.generate(
            title="Облачные технологии",
            summary=summary,
            output_path=self.output_path,
        )

        text = self.read_text()

        for fragment in (
            "Основные понятия",
            "Облачные сервисы",
            "Object Storage",
            "YDB",
            "Создание задачи.",
            "Обработка задачи.",
            "Итоговый вывод.",
        ):
            self.assertIn(fragment, text)

        self.assertNotIn("##", text)
        self.assertNotIn("**", text)

    def test_special_characters(self) -> None:
        self.generator.generate(
            title="Python & Kotlin",
            summary="Условие: 5 < 10 и 10 > 5.",
            output_path=self.output_path,
        )

        text = self.read_text()

        self.assertIn("Python & Kotlin", text)
        self.assertIn("5 < 10", text)
        self.assertIn("10 > 5", text)

    def test_multiple_pages(self) -> None:
        summary = "\n\n".join(
            "Облачные технологии обеспечивают "
            "доступ к вычислительным ресурсам."
            for _ in range(150)
        )

        summary += "\n\nПоследний абзац лекции."

        self.generator.generate(
            title="Длинная лекция",
            summary=summary,
            output_path=self.output_path,
        )

        reader = PdfReader(self.output_path)

        self.assertGreater(len(reader.pages), 1)

        self.assertIn(
            "Последний абзац лекции.",
            reader.pages[-1].extract_text(),
        )

    def test_empty_title(self) -> None:
        with self.assertRaises(PermanentProcessingError):
            self.generator.generate(
                title="   ",
                summary="Текст конспекта.",
                output_path=self.output_path,
            )

        self.assertFalse(self.output_path.exists())

    def test_empty_summary(self) -> None:
        with self.assertRaises(PermanentProcessingError):
            self.generator.generate(
                title="Название лекции",
                summary="   ",
                output_path=self.output_path,
            )

        self.assertFalse(self.output_path.exists())


if __name__ == "__main__":
    unittest.main()