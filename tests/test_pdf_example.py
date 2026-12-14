"""Tests for PdfExample document loading."""

from __future__ import annotations

import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from pypdf import PdfWriter

from soda_mmqc.core.examples import EXAMPLE_FACTORY, PdfExample

FAKE_HTML = "<html><body><p>Test manuscript</p></body></html>"


class TestPdfExample(unittest.TestCase):
    def setUp(self):
        self.temp_dir = Path(tempfile.mkdtemp())
        self.content_dir = self.temp_dir / "test-doc" / "content"
        self.content_dir.mkdir(parents=True)

    def tearDown(self):
        shutil.rmtree(self.temp_dir)

    def _write_pdf(self, name: str = "manuscript.pdf") -> Path:
        writer = PdfWriter()
        writer.add_blank_page(width=200, height=200)
        target = self.content_dir / name
        with target.open("wb") as handle:
            writer.write(handle)
        return target

    def test_load_from_source_reads_a_real_pdf(self):
        pdf_path = self._write_pdf()
        with patch("soda_mmqc.core.examples.EXAMPLES_DIR", self.temp_dir):
            example = PdfExample("test-doc")
            example.load_from_source()

        self.assertEqual(example.doc_id, "test-doc")
        self.assertEqual(example.pdf_file_path, pdf_path)
        self.assertIsInstance(example.content, str)
        self.assertEqual(example.supporting_files(), {})

    @patch("soda_mmqc.core.examples.document_to_html", return_value=FAKE_HTML)
    def test_factory_create_pdf_example(self, mock_document_to_html):
        pdf_path = self._write_pdf()
        with patch("soda_mmqc.core.examples.EXAMPLES_DIR", self.temp_dir):
            example = EXAMPLE_FACTORY.create("test-doc", "pdf")

        mock_document_to_html.assert_called_once_with(pdf_path)
        self.assertIsInstance(example, PdfExample)
        self.assertEqual(example.example_class_name, "pdf")
        self.assertEqual(
            example.input_parts(), [{"kind": "text", "text": FAKE_HTML}]
        )

    def test_raises_when_no_pdf(self):
        with patch("soda_mmqc.core.examples.EXAMPLES_DIR", self.temp_dir):
            with self.assertRaises(FileNotFoundError):
                PdfExample("test-doc").load_from_source()

    @patch("soda_mmqc.core.examples.document_to_html")
    def test_raises_when_multiple_pdf(self, mock_document_to_html):
        self._write_pdf("a.pdf")
        self._write_pdf("b.pdf")
        with patch("soda_mmqc.core.examples.EXAMPLES_DIR", self.temp_dir):
            with self.assertRaises(ValueError) as ctx:
                PdfExample("test-doc").load_from_source()

        self.assertIn("Expected exactly one .pdf", str(ctx.exception))
        mock_document_to_html.assert_not_called()


if __name__ == "__main__":
    unittest.main()
