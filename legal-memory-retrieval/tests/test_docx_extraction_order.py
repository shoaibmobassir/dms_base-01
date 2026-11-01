"""A table stays between the paragraphs it stands between (F07, product-quality findings)."""
import io

from docx import Document

from app.ingest.extractors.docx import DocxExtractor


def _docx() -> bytes:
    d = Document()
    d.add_paragraph("Before the table.")
    t = d.add_table(rows=2, cols=2)
    t.cell(0, 0).text, t.cell(0, 1).text, t.cell(1, 0).text, t.cell(1, 1).text = "Holder", "Shares", "Founders", "2211592"
    d.add_paragraph("After the table.")
    out = io.BytesIO()
    d.save(out)
    return out.getvalue()


def test_a_table_is_read_where_it_stands_and_every_cell_is_kept():
    text = DocxExtractor().extract_bytes(_docx()).text
    assert text.index("Before the table.") < text.index("Holder | Shares") < text.index("After the table.")
    assert "Founders | 2211592" in text
