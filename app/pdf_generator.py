import re

from io import BytesIO
from pathlib import Path
from threading import Lock
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import (
    Paragraph,
    SimpleDocTemplate,
)

from app.errors import (
    PermanentProcessingError,
    TemporaryProcessingError,
)


FONT_DIR = Path(__file__).resolve().parent / "fonts"

REGULAR_FONT = "LectureNotoSans"
BOLD_FONT = "LectureNotoSansBold"

FONT_LOCK = Lock()

HEADING_PATTERN = re.compile(r"^(#{1,6})\s+(.+)$")
LIST_PATTERN = re.compile(r"^([-*+•]|\d+[.)])\s+(.+)$")
BOLD_PATTERN = re.compile(r"\*\*(.+?)\*\*")


def register_fonts() -> None:
    with FONT_LOCK:
        registered = pdfmetrics.getRegisteredFontNames()

        if REGULAR_FONT not in registered:
            pdfmetrics.registerFont(
                TTFont(
                    REGULAR_FONT,
                    str(FONT_DIR / "NotoSans-Regular.ttf"),
                )
            )

        if BOLD_FONT not in registered:
            pdfmetrics.registerFont(
                TTFont(
                    BOLD_FONT,
                    str(FONT_DIR / "NotoSans-Bold.ttf"),
                )
            )

        pdfmetrics.registerFontFamily(
            REGULAR_FONT,
            normal=REGULAR_FONT,
            bold=BOLD_FONT,
            italic=REGULAR_FONT,
            boldItalic=BOLD_FONT,
        )


def format_inline(text: str) -> str:
    safe_text = escape(text)

    return BOLD_PATTERN.sub(
        r"<b>\1</b>",
        safe_text,
    )


class PdfGenerator:
    def __init__(self) -> None:
        register_fonts()

        self.styles = self.create_styles()

    @staticmethod
    def create_styles() -> dict[str, ParagraphStyle]:
        body = ParagraphStyle(
            name="LectureBody",
            fontName=REGULAR_FONT,
            fontSize=11,
            leading=17,
            textColor=colors.HexColor("#253041"),
            spaceAfter=9,
            splitLongWords=True,
        )

        return {
            "title": ParagraphStyle(
                name="LectureTitle",
                parent=body,
                fontName=BOLD_FONT,
                fontSize=23,
                leading=31,
                textColor=colors.HexColor("#172334"),
                spaceAfter=22,
            ),

            "heading": ParagraphStyle(
                name="LectureHeading",
                parent=body,
                fontName=BOLD_FONT,
                fontSize=15,
                leading=21,
                textColor=colors.HexColor("#183B5B"),
                spaceBefore=14,
                spaceAfter=8,
                keepWithNext=True,
            ),

            "subheading": ParagraphStyle(
                name="LectureSubheading",
                parent=body,
                fontName=BOLD_FONT,
                fontSize=12,
                leading=18,
                spaceBefore=10,
                spaceAfter=6,
                keepWithNext=True,
            ),

            "body": body,

            "list": ParagraphStyle(
                name="LectureList",
                parent=body,
                leftIndent=25,
                bulletIndent=5,
                bulletFontName=REGULAR_FONT,
                bulletFontSize=11,
                spaceAfter=5,
            ),
        }

    def build_content(
        self,
        title: str,
        summary: str,
    ) -> list:
        story = [
            Paragraph(
                escape(title),
                self.styles["title"],
            ),
        ]

        paragraph_lines = []

        def flush_paragraph() -> None:
            if not paragraph_lines:
                return

            text = " ".join(paragraph_lines)

            story.append(
                Paragraph(
                    format_inline(text),
                    self.styles["body"],
                )
            )

            paragraph_lines.clear()

        for raw_line in summary.splitlines():
            line = raw_line.strip()

            if not line:
                flush_paragraph()
                continue

            if line in {"---", "***", "___"}:
                flush_paragraph()
                continue

            heading = HEADING_PATTERN.match(line)

            if heading:
                flush_paragraph()

                level = len(heading.group(1))
                text = heading.group(2)

                style_name = (
                    "heading" if level <= 2
                    else "subheading"
                )

                story.append(
                    Paragraph(
                        format_inline(text),
                        self.styles[style_name],
                    )
                )

                continue

            list_item = LIST_PATTERN.match(line)

            if list_item:
                flush_paragraph()

                marker = list_item.group(1)
                text = list_item.group(2)

                if marker in {"-", "*", "+", "•"}:
                    marker = "•"

                story.append(
                    Paragraph(
                        format_inline(text),
                        self.styles["list"],
                        bulletText=marker,
                    )
                )

                continue

            paragraph_lines.append(line)

        flush_paragraph()

        return story

    @staticmethod
    def draw_footer(canvas, document) -> None:
        canvas.saveState()

        page_width, _ = A4

        canvas.setStrokeColor(
            colors.HexColor("#D7DDE5")
        )

        canvas.line(
            document.leftMargin,
            42,
            page_width - document.rightMargin,
            42,
        )

        canvas.setFont(REGULAR_FONT, 9)
        canvas.setFillColor(
            colors.HexColor("#657286")
        )

        canvas.drawRightString(
            page_width - document.rightMargin,
            28,
            str(canvas.getPageNumber()),
        )

        canvas.restoreState()

    def generate(
        self,
        title: str,
        summary: str,
        output_path: Path,
    ) -> Path:
        title = " ".join(title.split())
        summary = summary.strip()

        if not title:
            raise PermanentProcessingError(
                "Не задано название лекции."
            )

        if not summary:
            raise PermanentProcessingError(
                "Конспект лекции не содержит текста."
            )

        output_path = Path(output_path)

        try:
            buffer = BytesIO()

            document = SimpleDocTemplate(
                buffer,
                pagesize=A4,
                rightMargin=48,
                leftMargin=48,
                topMargin=48,
                bottomMargin=60,
                title=title,
                author="Lecture Notes Generator",
            )

            story = self.build_content(
                title,
                summary,
            )

            document.build(
                story,
                onFirstPage=self.draw_footer,
                onLaterPages=self.draw_footer,
            )

            output_path.parent.mkdir(
                parents=True,
                exist_ok=True,
            )

            output_path.write_bytes(
                buffer.getvalue()
            )

        except Exception as error:
            raise TemporaryProcessingError(
                "Не удалось сформировать PDF-конспект."
            ) from error

        return output_path