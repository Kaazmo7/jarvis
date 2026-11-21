"""Read previews of user-selected documents without opening or executing them."""
from contextlib import closing
from io import BytesIO
from itertools import islice
from zipfile import ZipFile

from pydantic import BaseModel, Field

MAX_DOCUMENT_BYTES = 10 * 1024 * 1024
MAX_TEXT = 24000


class FileContext(BaseModel):
    title: str = Field(min_length=1, max_length=1024)
    content: str = Field(min_length=1, max_length=MAX_TEXT)


def _office_limits(data):
    with ZipFile(data) as archive:
        entries = archive.infolist()
        if len(entries) > 2500 or sum(entry.file_size for entry in entries) > 30 * 1024 * 1024:
            raise ValueError("This document expands beyond the preview limit.")
    data.seek(0)


def _pages(data):
    from pypdf import PdfReader

    document = PdfReader(data)
    if document.is_encrypted:
        raise ValueError("Unlock the PDF before attaching it.")
    for index, page in enumerate(islice(document.pages, 40), 1):
        if text := page.extract_text().strip():
            yield f"Page {index}\n{text}"
    if len(document.pages) > 40:
        yield None


def _word(data):
    from docx import Document
    from docx.table import Table

    for block in Document(data).iter_inner_content():
        if isinstance(block, Table):
            for row in block.rows:
                yield " | ".join(cell.text for cell in row.cells)
        else:
            yield block.text


def _sheets(data):
    from openpyxl import load_workbook

    with closing(load_workbook(data, read_only=True, data_only=True, keep_links=False)) as workbook:
        for sheet in workbook.worksheets[:20]:
            yield f"Sheet: {sheet.title}"
            for row in sheet.iter_rows(max_row=min(sheet.max_row or 300, 300), max_col=min(sheet.max_column or 35, 35),
                                       values_only=True):
                if any(value is not None for value in row):
                    yield "\t".join("" if value is None else str(value) for value in row).rstrip()
        if len(workbook.worksheets) > 20 or any(
            (sheet.max_row or 0) > 300 or (sheet.max_column or 0) > 35 for sheet in workbook.worksheets
        ):
            yield None


def _slides(data):
    from pptx import Presentation

    slides = Presentation(data).slides
    for index, slide in enumerate(islice(slides, 60), 1):
        parts = []
        for shape in slide.shapes:
            if shape.has_text_frame and shape.text.strip():
                parts.append(shape.text)
            elif shape.has_table:
                parts.extend(" | ".join(cell.text for cell in row.cells) for row in shape.table.rows)
        if parts:
            yield f"Slide {index}\n" + "\n".join(parts)
    if len(slides) > 60:
        yield None


READERS = {"pdf": _pages, "docx": _word, "xlsx": _sheets, "pptx": _slides}


def preview(kind: str, content: bytes) -> dict:
    reader = READERS[kind]
    data = BytesIO(content)
    if kind != "pdf":
        _office_limits(data)
    text = []
    remaining = MAX_TEXT
    truncated = False
    for block in reader(data):
        if block is None:
            truncated = True
            break
        block = block.replace("\0", "").strip()
        if not block:
            continue
        if text:
            block = "\n\n" + block
        text.append(block[:remaining])
        if len(block) > remaining:
            truncated = True
            break
        remaining -= len(block)
    joined = "".join(text).strip()
    if not joined:
        raise ValueError("No readable text was found. Scanned PDFs need a text layer.")
    return {"content": joined, "truncated": truncated}
