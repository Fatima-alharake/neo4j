"""Multi-format document parsers for PDF, DOCX, TXT, and XML specifications."""

from __future__ import annotations

import datetime as dt
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from pathlib import Path
from typing import BinaryIO


@dataclass
class ParsedDocument:
    """Normalized representation of an ingested hardware specification or note."""

    title: str
    doc_type: str
    date: str
    content: str
    metadata: dict[str, str] = field(default_factory=dict)


def _infer_doc_type(filename: str) -> str:
    lower = filename.lower()
    if "email" in lower:
        return "Email"
    if "slack" in lower:
        return "Slack Note"
    if "test" in lower or "lab" in lower or "report" in lower:
        return "Lab Report"
    if "spec" in lower:
        return "Baseline Spec"
    suffix = Path(filename).suffix.lstrip(".").upper()
    return suffix or "Document"


def parse_pdf_bytes(data: bytes, filename: str) -> str:
    """Extract text from PDF bytes using pdfplumber, falling back to pypdf."""
    import io

    import pdfplumber

    text_parts: list[str] = []
    try:
        with pdfplumber.open(io.BytesIO(data)) as pdf:
            for page in pdf.pages:
                extracted = page.extract_text()
                if extracted:
                    text_parts.append(extracted)
    except Exception:
        text_parts = []

    if not text_parts:
        from pypdf import PdfReader

        reader = PdfReader(io.BytesIO(data))
        for page in reader.pages:
            extracted = page.extract_text()
            if extracted:
                text_parts.append(extracted)

    return "\n".join(text_parts).strip()


def parse_docx_bytes(data: bytes) -> str:
    """Extract paragraphs and table rows from DOCX bytes."""
    import io

    from docx import Document

    doc = Document(io.BytesIO(data))
    parts: list[str] = []
    for para in doc.paragraphs:
        if para.text.strip():
            parts.append(para.text.strip())
    for table in doc.tables:
        for row in table.rows:
            cells = [c.text.strip() for c in row.cells if c.text.strip()]
            if cells:
                parts.append(" | ".join(cells))
    return "\n".join(parts).strip()


def parse_xml_bytes(data: bytes) -> str:
    """Extract readable requirement text from XML (including PURE ReqIF/XML specs)."""
    text = data.decode("utf-8", errors="replace")
    try:
        root = ET.fromstring(text)
    except ET.ParseError:
        return text.strip()

    lines: list[str] = []
    # Handle structured <requirement id="..."> elements cleanly
    req_elems = [el for el in root.iter() if el.tag.split("}")[-1].lower() in ("requirement", "req")]
    if req_elems:
        for idx, req_el in enumerate(req_elems, start=1):
            req_id = req_el.attrib.get("id") or f"REQ-{idx:02d}"
            sub = ""
            owner = ""
            stmt = ""
            for child in req_el:
                ctag = child.tag.split("}")[-1].lower()
                ctext = (child.text or "").strip()
                if ctag == "subsystem":
                    sub = ctext
                elif ctag == "stakeholder":
                    owner = ctext
                elif ctag in ("statement", "description", "text"):
                    stmt = ctext
            if not stmt:
                stmt = " ".join((t or "").strip() for t in req_el.itertext() if (t or "").strip())
            prefix = f"{req_id} ({sub})" if sub else req_id
            suffix = f" [Owner: {owner}]" if owner else ""
            lines.append(f"{prefix}: {stmt}{suffix}")
        return "\n".join(lines).strip()

    for elem in root.iter():
        tag = elem.tag.split("}")[-1]
        elem_text = (elem.text or "").strip()
        if elem_text:
            lines.append(f"[{tag}] {elem_text}")
    return "\n".join(lines).strip() if lines else text.strip()


def parse_file(file_path: str | Path) -> ParsedDocument:
    """Parse a local file (.pdf, .docx, .txt, .xml) into a ParsedDocument."""
    path = Path(file_path)
    data = path.read_bytes()
    mtime = dt.datetime.fromtimestamp(path.stat().st_mtime).strftime("%Y-%m-%d")
    return parse_bytes(data, path.name, default_date=mtime)


def parse_bytes(
    data: bytes,
    filename: str,
    default_date: str | None = None,
) -> ParsedDocument:
    """Parse raw file bytes into a ParsedDocument based on file extension."""
    suffix = Path(filename).suffix.lower()
    if suffix == ".pdf":
        content = parse_pdf_bytes(data, filename)
    elif suffix == ".docx":
        content = parse_docx_bytes(data)
    elif suffix == ".xml":
        content = parse_xml_bytes(data)
    else:
        content = data.decode("utf-8", errors="replace").strip()

    date_str = default_date or dt.date.today().isoformat()
    return ParsedDocument(
        title=filename,
        doc_type=_infer_doc_type(filename),
        date=date_str,
        content=content,
        metadata={"extension": suffix or ".txt"},
    )


def parse_uploaded_file(uploaded_file: BinaryIO, filename: str) -> ParsedDocument:
    """Parse a file-like object (e.g., Streamlit UploadedFile)."""
    raw = uploaded_file.read()
    return parse_bytes(raw, filename)
