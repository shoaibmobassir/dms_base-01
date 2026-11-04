"""Which DMS document a Word file is (plan 38, phase 6.1).

A copy taken to edit in Word carries two custom document properties, ``PrecentisDocumentId`` and
``PrecentisVersionId``. The Word pane reads them (Office.js custom properties) to know the document it is working on
and whether a newer version has been saved since; saving back makes a new version of that document. The DMS document
is the identity, never a guess from the file name.

Only ``docProps/custom.xml`` and the two files that point at it are touched; the body is left byte-for-byte.
"""
from __future__ import annotations

import io
import re
import zipfile
from xml.sax.saxutils import escape

DOC_PROP = "PrecentisDocumentId"
VERSION_PROP = "PrecentisVersionId"
_CUSTOM = "docProps/custom.xml"
_CUSTOM_TYPE = "application/vnd.openxmlformats-officedocument.custom-properties+xml"
_CUSTOM_REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/custom-properties"
_FMTID = "{D5CDD505-2E9C-101B-9397-08002B2CF9AE}"  # the standard id every custom property uses
_NS = ('xmlns="http://schemas.openxmlformats.org/officeDocument/2006/custom-properties" '
       'xmlns:vt="http://schemas.openxmlformats.org/officeDocument/2006/docPropsVTypes"')
_PROP = re.compile(r'<property\b[^>]*\bname="([^"]*)"[^>]*>(.*?)</property>', re.S)
_TEXT = re.compile(r"<vt:lpwstr>(.*?)</vt:lpwstr>", re.S)


def _unescape(s: str) -> str:
    return s.replace("&lt;", "<").replace("&gt;", ">").replace("&quot;", '"').replace("&apos;", "'").replace("&amp;", "&")


def read(data: bytes) -> dict[str, str]:
    """The custom text properties of a .docx (empty for anything else)."""
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            if _CUSTOM not in z.namelist():
                return {}
            xml = z.read(_CUSTOM).decode("utf-8", "replace")
    except (zipfile.BadZipFile, KeyError):
        return {}
    out = {}
    for name, inner in _PROP.findall(xml):
        m = _TEXT.search(inner)
        if m:
            out[_unescape(name)] = _unescape(m.group(1))
    return out


def identity(data: bytes) -> tuple[str | None, str | None]:
    props = read(data)
    return props.get(DOC_PROP), props.get(VERSION_PROP)


def stamp(data: bytes, document_id: str, version_id: str) -> bytes:
    """A copy of the .docx carrying the two identity properties (others are kept, ours replaced)."""
    src = zipfile.ZipFile(io.BytesIO(data))
    props = {k: v for k, v in read(data).items() if k not in (DOC_PROP, VERSION_PROP)}
    props[DOC_PROP], props[VERSION_PROP] = document_id, version_id
    body = "".join(
        f'<property fmtid="{_FMTID}" pid="{i}" name="{escape(k, {chr(34): "&quot;"})}"><vt:lpwstr>{escape(v)}</vt:lpwstr></property>'
        for i, (k, v) in enumerate(props.items(), start=2))
    custom = f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n<Properties {_NS}>{body}</Properties>'
    names = src.namelist()
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as dst:
        for info in src.infolist():
            raw = src.read(info.filename)
            if info.filename == _CUSTOM:
                continue
            if info.filename == "[Content_Types].xml" and _CUSTOM not in raw.decode("utf-8", "replace"):
                raw = raw.replace(b"</Types>", f'<Override PartName="/{_CUSTOM}" ContentType="{_CUSTOM_TYPE}"/></Types>'.encode())
            if info.filename == "_rels/.rels" and _CUSTOM_REL.encode() not in raw:
                raw = raw.replace(b"</Relationships>",
                                  f'<Relationship Id="rIdPrecentisCustom" Type="{_CUSTOM_REL}" Target="{_CUSTOM}"/></Relationships>'.encode())
            dst.writestr(info, raw)
        dst.writestr(_CUSTOM, custom)
    if _CUSTOM not in names and "[Content_Types].xml" not in names:
        raise ValueError("not a Word document")
    return out.getvalue()
