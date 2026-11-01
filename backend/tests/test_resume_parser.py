import pytest

import app.resume_parser as parser


def test_normal_pdf_extraction(monkeypatch):
    class FakePage:
        def extract_text(self):
            return "John Smith\njohn@example.com"

    class FakeReader:
        is_encrypted = False
        pages = [FakePage()]

    monkeypatch.setattr(parser, "PdfReader", lambda content: FakeReader())

    def unexpected_ocr(content):
        raise AssertionError("OCR should not run for readable PDFs")

    monkeypatch.setattr(parser, "extract_text_with_ocr", unexpected_ocr)

    result = parser.extract_text("resume.pdf", b"fake pdf")

    assert "John Smith" in result
    assert "john@example.com" in result


def test_scanned_pdf_uses_ocr_fallback(monkeypatch):
    class FakePage:
        def extract_text(self):
            return ""

    class FakeReader:
        is_encrypted = False
        pages = [FakePage()]

    monkeypatch.setattr(parser, "PdfReader", lambda content: FakeReader())

    ocr_called = []

    def fake_ocr(content):
        ocr_called.append(True)
        return "Jane Doe\njane@example.com"

    monkeypatch.setattr(parser, "extract_text_with_ocr", fake_ocr)

    result = parser.extract_text("scanned.pdf", b"fake scanned pdf")

    assert result == "Jane Doe\njane@example.com"
    assert ocr_called == [True]


def test_pdf_extraction_removes_null_characters(monkeypatch):
    class FakePage:
        def extract_text(self):
            return "John\x00 Smith\njohn@example.com"

    class FakeReader:
        is_encrypted = False
        pages = [FakePage()]

    monkeypatch.setattr(parser, "PdfReader", lambda content: FakeReader())

    result = parser.extract_text("resume.pdf", b"fake pdf")

    assert "\x00" not in result
    assert "John Smith" in result


def test_docx_extraction(monkeypatch):
    class FakeParagraph:
        def __init__(self, text):
            self.text = text

    class FakeDocument:
        paragraphs = [
            FakeParagraph("Jane Doe"),
            FakeParagraph("jane@example.com"),
        ]
        tables = []

    monkeypatch.setattr(parser, "Document", lambda content: FakeDocument())

    result = parser.extract_text("resume.docx", b"fake docx")

    assert "Jane Doe" in result
    assert "jane@example.com" in result


def test_unsupported_file_format():
    with pytest.raises(ValueError, match="Only PDF and DOCX"):
        parser.extract_text("resume.txt", b"unsupported content")
