"""Plan 21 S8: text from spreadsheets, slides, RTF, email files and pictures; zip uploads."""
from __future__ import annotations

import io
import shutil
import zipfile

import pytest

from app.ingest import upload_policy
from app.ingest.extractors import office
from app.ingest.extractors.dispatch import extract_from_bytes
from app.ingest.upload_policy import UploadRejected, check_type, expand_zip

MB = 1024 * 1024


# ── builders ─────────────────────────────────────────────────────────────────

def _xlsx(sheets: dict[str, list[list]]) -> bytes:
    from openpyxl import Workbook

    book = Workbook()
    book.remove(book.active)
    for name, rows in sheets.items():
        sheet = book.create_sheet(name)
        for row in rows:
            sheet.append(row)
    out = io.BytesIO()
    book.save(out)
    return out.getvalue()


def _pptx(slides: list[tuple[list[str], list[str]]]) -> bytes:
    """A minimal presentation: each slide is (paragraphs, notes paragraphs)."""
    ns = 'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main"'

    def body(paragraphs: list[str]) -> str:
        return "".join(f"<a:p><a:r><a:t>{t}</a:t></a:r></a:p>" for t in paragraphs)

    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        z.writestr("[Content_Types].xml", "<Types/>")
        # Written out of order on purpose: slide 10 must come after slide 2, not after slide 1.
        for n, (paragraphs, notes) in reversed(list(enumerate(slides, start=1))):
            z.writestr(f"ppt/slides/slide{n}.xml", f"<p:sld {ns}><p:cSld><p:spTree><p:sp><p:txBody>{body(paragraphs)}</p:txBody></p:sp></p:spTree></p:cSld></p:sld>")
            if notes:
                z.writestr(f"ppt/notesSlides/notesSlide{n}.xml", f"<p:notes {ns}><p:cSld><p:spTree><p:sp><p:txBody>{body(notes)}</p:txBody></p:sp></p:spTree></p:cSld></p:notes>")
    return out.getvalue()


def _zip(entries: dict[str, bytes], encrypted: set[str] = frozenset()) -> io.BytesIO:
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for name, data in entries.items():
            z.writestr(zipfile.ZipInfo(name), data)
    raw = bytearray(out.getvalue())
    # Python will not write a password-protected entry, so mark the entry as one in the zip's directory
    # (bit 0 of the "general purpose" flags), which is all expand_zip looks at before skipping it.
    for name in encrypted:
        encoded = name.encode()
        at = 0
        while (at := raw.find(b"PK\x01\x02", at)) != -1:
            length = int.from_bytes(raw[at + 28:at + 30], "little")
            if bytes(raw[at + 46:at + 46 + length]) == encoded:
                raw[at + 8] |= 0x1
            at += 4
    return io.BytesIO(bytes(raw))


# ── spreadsheets and slides ──────────────────────────────────────────────────

def test_a_spreadsheet_is_read_sheet_by_sheet():
    data = _xlsx({"Cap table": [["Holder", "Shares", "Percent"], ["Horizon Seed", 125000, 12.5], [None, None, None], ["Founders", 600000, 60]],
                  "Notes": [["Vesting cliff is twelve months"]]})
    doc = extract_from_bytes("cap-table.xlsx", data)
    assert doc.source_format == "xlsx" and doc.page_count == 2
    assert doc.pages[0].text.splitlines() == ["Cap table", "Holder\tShares\tPercent", "Horizon Seed\t125000\t12.5", "Founders\t600000\t60"]
    assert "Vesting cliff is twelve months" in doc.pages[1].text


def test_a_huge_spreadsheet_is_cut_not_refused(monkeypatch):
    monkeypatch.setattr(office, "MAX_CELLS", 50)
    doc = extract_from_bytes("dump.xlsx", _xlsx({"Data": [[f"r{i}", i, i * 2] for i in range(200)]}))
    assert "not indexed" in doc.text and doc.text.count("\n") < 40


def test_slides_are_read_in_order_with_their_notes():
    slides = [([f"Slide {n} title", f"Point for slide {n}"], [f"Speaker note {n}"] if n in (2, 10) else []) for n in range(1, 11)]
    doc = extract_from_bytes("pitch.pptx", _pptx(slides))
    assert doc.source_format == "pptx" and doc.page_count == 10
    assert [p.text.splitlines()[0] for p in doc.pages] == [f"Slide {n} title" for n in range(1, 11)]
    assert doc.pages[1].text.endswith("Notes:\nSpeaker note 2") and "Notes" not in doc.pages[0].text


# ── RTF ──────────────────────────────────────────────────────────────────────

def test_rtf_keeps_the_words_and_drops_the_formatting():
    rtf = (rb"{\rtf1\ansi\deff0{\fonttbl{\f0 Times New Roman;}}{\colortbl;\red0\green0\blue0;}{\*\generator Riched20;}"
           rb"\f0\fs24 LEGAL NOTICE\par Dear Sir,\par We act for \b Acme Technologies\b0  (\ldblquote our client\rdblquote ).\par "
           # an em dash as RTF writes it: backslash, "u8212", then "?" as the fallback for old readers
           rb"Caf\'e9 " + b"\x5c" + b"u8212? " + rb"braces \{ and \} \tab end.\par{\pict\wmetafile8 0102030405}\page Second page.}")
    text = office.rtf_to_text(rtf)
    assert text.splitlines()[:3] == ["LEGAL NOTICE", "Dear Sir,", "We act for Acme Technologies (“our client”)."]
    assert "Café — braces { and } \tend." in text   # the space after \tab only ends the control word
    assert "Times New Roman" not in text and "Riched20" not in text and "0102030405" not in text
    doc = extract_from_bytes("notice.rtf", rtf)
    assert doc.page_count == 2 and doc.pages[1].text == "Second page."


# ── email files ──────────────────────────────────────────────────────────────

def _eml(html: bool = False) -> bytes:
    from email.message import EmailMessage

    msg = EmailMessage()
    msg["From"] = "Opposing Counsel <counsel@otherside.example>"
    msg["To"] = "a.associate@firm.example"
    msg["Cc"] = "partner@firm.example"
    msg["Subject"] = "Revised settlement proposal — ABC v XYZ"
    msg["Date"] = "Mon, 02 Mar 2026 10:15:00 +0530"
    if html:
        msg.set_content("plain fallback")
        msg.add_alternative("<html><head><style>p{color:red}</style></head><body><p>Please see the <b>revised</b> terms.</p>"
                            "<script>track()</script><div>Regards,<br>Counsel</div></body></html>", subtype="html")
    else:
        msg.set_content("Please see the revised terms.\n\nRegards,\nCounsel")
    msg.add_attachment(b"%PDF-1.4 fake", maintype="application", subtype="pdf", filename="Settlement v3.pdf")
    return msg.as_bytes()


def test_an_email_file_reads_as_headers_body_and_attachment_names():
    doc = extract_from_bytes("proposal.eml", _eml())
    assert doc.source_format == "email" and doc.mime_type == "message/rfc822"
    lines = doc.text.splitlines()
    assert lines[0] == "From: Opposing Counsel <counsel@otherside.example>"
    assert "Subject: Revised settlement proposal — ABC v XYZ" in lines and "Attachments: Settlement v3.pdf" in lines
    assert "Please see the revised terms." in doc.text and "fake" not in doc.text


def test_an_html_only_reading_drops_scripts_and_styles():
    text = office.html_to_text("<html><head><style>p{color:red}</style></head><body><p>Please see the <b>revised</b> terms.</p>"
                               "<script>track()</script><div>Regards,<br>Counsel</div></body></html>")
    assert "Please see the revised terms." in text and "Regards,\nCounsel" in text
    assert "track()" not in text and "color:red" not in text


# ── pictures ─────────────────────────────────────────────────────────────────

def test_ocr_languages_are_limited_to_what_the_server_has():
    if shutil.which("tesseract") is None:
        pytest.skip("tesseract is not installed")
    assert "eng" in office.ocr_languages("eng+zzz").split("+") and "zzz" not in office.ocr_languages("eng+zzz")
    assert office.ocr_languages("zzz") == "eng"          # never nothing


def test_a_picture_of_text_is_read():
    if shutil.which("tesseract") is None:
        pytest.skip("tesseract is not installed")
    pil = pytest.importorskip("PIL.Image")
    from PIL import ImageDraw, ImageFont

    image = pil.new("RGB", (1400, 300), "white")
    draw = ImageDraw.Draw(image)
    try:
        font = ImageFont.truetype("/System/Library/Fonts/Supplemental/Arial.ttf", 64)
    except OSError:
        pytest.skip("no font to draw the test picture with")
    draw.text((40, 100), "AFFIDAVIT OF SERVICE 4471", fill="black", font=font)
    out = io.BytesIO()
    image.save(out, format="PNG")
    doc = extract_from_bytes("scan.png", out.getvalue(), ocr_languages="eng")
    assert doc.source_format == "image" and "AFFIDAVIT" in doc.text.upper() and "4471" in doc.text


def test_a_file_that_cannot_be_read_is_still_stored():
    doc = extract_from_bytes("broken.xlsx", b"PK\x03\x04 this is not really a workbook")
    assert doc.source_format == "binary" and "broken.xlsx" in doc.text and doc.page_count == 1
    assert extract_from_bytes("photo.png", b"\x89PNG\r\n\x1a\n not an image").source_format == "binary"


# ── what may be uploaded ─────────────────────────────────────────────────────

@pytest.mark.parametrize("name,head", [("scan.png", b"\x89PNG\r\n\x1a\n...."), ("photo.jpg", b"\xff\xd8\xff\xe0...."), ("photo.JPEG", b"\xff\xd8\xff\xe1...."),
                                       ("fax.tif", b"II*\x00...."), ("fax.tiff", b"MM\x00*...."), ("deck.ppt", b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1")])
def test_pictures_and_legacy_slides_are_accepted(name, head):
    check_type(name, head)


@pytest.mark.parametrize("name,head", [("scan.png", b"\xff\xd8\xff\xe0"), ("photo.jpg", b"%PDF-1.4"), ("clip.gif", b"GIF89a"), ("movie.mp4", b"\x00\x00\x00 ftyp")])
def test_a_wrong_or_unknown_picture_type_is_refused(name, head):
    with pytest.raises(UploadRejected):
        check_type(name, head)


# ── zip uploads ──────────────────────────────────────────────────────────────

def test_a_zip_unpacks_into_its_folders_under_its_own_name():
    archive = _zip({
        "Pleadings/plaint.txt": b"plaint text",
        "Pleadings/Annexures/a1.pdf": b"%PDF-1.4 annexure",
        "notes.txt": b"notes",
        "__MACOSX/Pleadings/._plaint.txt": b"junk",
        "Pleadings/.DS_Store": b"junk",
        "empty/": b"",
    })
    files, skipped = expand_zip("Matter bundle.zip", archive, max_file_bytes=MB, max_total_bytes=10 * MB)
    assert [p for p, _ in files] == ["Matter bundle/Pleadings/plaint.txt", "Matter bundle/Pleadings/Annexures/a1.pdf", "Matter bundle/notes.txt"]
    assert files[0][1].read() == b"plaint text" and skipped == []


def test_a_zip_says_what_it_left_out_and_why():
    archive = _zip({
        "ok.txt": b"fine",
        "../escape.txt": b"x",
        "payload.exe": b"MZ\x90\x00",
        "renamed.pdf": b"PK\x03\x04 not a pdf",
        "nested.zip": b"PK\x03\x04",
        "blank.txt": b"",
        "big.txt": b"x" * 5000,
        "secret.txt": b"locked",
    }, encrypted={"secret.txt"})
    files, skipped = expand_zip("mixed.zip", archive, max_file_bytes=4000, max_total_bytes=MB)
    assert [p for p, _ in files] == ["mixed/ok.txt"]
    reasons = {s["path"]: s["reason"] for s in skipped}
    assert reasons["../escape.txt"] == "unsafe path"
    assert "not accepted" in reasons["payload.exe"] and "does not match" in reasons["renamed.pdf"]
    assert "zip inside a zip" in reasons["nested.zip"] and reasons["blank.txt"] == "empty file"
    assert "larger than" in reasons["big.txt"] and reasons["secret.txt"] == "password-protected"


def test_a_zip_that_is_too_big_or_not_a_zip_is_refused(monkeypatch):
    with pytest.raises(UploadRejected, match="not a readable zip"):
        expand_zip("fake.zip", io.BytesIO(b"this is not a zip"), max_file_bytes=MB, max_total_bytes=MB)
    with pytest.raises(UploadRejected, match="unpacks to more than"):
        expand_zip("bomb.zip", _zip({f"f{i}.txt": b"a" * 100_000 for i in range(30)}), max_file_bytes=MB, max_total_bytes=MB)
    monkeypatch.setattr(upload_policy, "ZIP_MAX_ENTRIES", 3)
    with pytest.raises(UploadRejected, match="at most 3 per zip"):
        expand_zip("many.zip", _zip({f"f{i}.txt": b"a" for i in range(4)}), max_file_bytes=MB, max_total_bytes=MB)


def test_uploading_a_zip_files_each_document_in_its_folder(client, walls, batch_cleanup):
    from tests.conftest import as_member

    w = walls[0]
    archive = _zip({"Evidence/exhibit-a.txt": b"exhibit a zip upload test", "Evidence/Witness/statement.txt": b"statement zip upload test",
                    "virus.exe": b"MZ\x90\x00"})
    r = client.post("/api/uploads/batches", data={"matter_id": w.matter_id, "folder_prefix": "Inbound"}, headers=as_member(w.insider),
                    files=[("files", ("bundle.zip", archive, "application/zip"))])
    assert r.status_code == 200, r.text
    body = r.json()
    batch_cleanup.append(body["batch_id"])
    assert sorted(f["relative_path"] for f in body["files"]) == ["bundle/Evidence/Witness/statement.txt", "bundle/Evidence/exhibit-a.txt"]
    assert [(s["path"], s["zip"]) for s in body["left_out"]] == [("virus.exe", "bundle.zip")]

    assert client.post(f"/api/uploads/batches/{body['batch_id']}/run", headers=as_member(w.insider)).status_code == 200
    from app.db.connection import connect

    with connect() as conn:
        rows = {r["title"]: r["folder_path"] for r in conn.execute(
            "SELECT d.title, d.folder_path FROM upload_batch_files f JOIN documents d ON d.document_id = f.document_id WHERE f.batch_id = %s",
            (body["batch_id"],)).fetchall()}
    assert rows == {"exhibit-a.txt": "Inbound/bundle/Evidence", "statement.txt": "Inbound/bundle/Evidence/Witness"}

    only_junk = client.post("/api/uploads/batches", data={"matter_id": w.matter_id}, headers=as_member(w.insider),
                            files=[("files", ("junk.zip", _zip({"a.exe": b"MZ"}), "application/zip"))])
    assert only_junk.status_code == 400 and "no files" in only_junk.json()["detail"]
