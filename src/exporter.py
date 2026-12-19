"""Export Hardware_Checker Conflict Audit Reports to Markdown and PDF."""

from __future__ import annotations

import datetime as dt
from typing import Any

from src.graph_store import GraphSnapshot


def _ascii_safe(text: str) -> str:
    """Convert common Unicode symbols so core PDF fonts render cleanly."""
    replacements = {
        "—": "-",
        "–": "-",
        "↔": "<->",
        "→": "->",
        "≤": "<=",
        "≥": ">=",
        "°": " deg ",
        "•": "*",
        "’": "'",
        "‘": "'",
        "“": '"',
        "”": '"',
    }
    for k, v in replacements.items():
        text = text.replace(k, v)
    return text.encode("latin-1", errors="replace").decode("latin-1")


def generate_audit_markdown(
    snapshot: GraphSnapshot,
    conflicts: list[dict[str, Any]],
) -> str:
    """Generate a formatted Markdown design-review audit report."""
    reqs = [n for n in snapshot.nodes if n.get("label") == "Requirement"]
    sources = [n for n in snapshot.nodes if n.get("label") == "Source"]
    subsystems = [n for n in snapshot.nodes if n.get("label") == "Subsystem"]

    lines = [
        "# Hardware_Checker - Conflict Audit Report",
        f"**Generated:** {dt.datetime.now().strftime('%Y-%m-%d %H:%M')}",
        f"**Graph Backend:** {snapshot.mode}",
        "",
        "## Executive Summary",
        f"- **Requirements:** {len(reqs)}",
        f"- **Active Conflicts:** {len(conflicts)}",
        f"- **Subsystems:** {len(subsystems)}",
        f"- **Ingested Sources:** {len(sources)}",
        "",
        "## Active Conflicts (CONFLICTS_WITH)",
    ]

    if not conflicts:
        lines.append("- None. All requirements are currently consistent.")
    else:
        for idx, c in enumerate(conflicts, start=1):
            lines.append(
                f"{idx}. **{c['from_id']} <-> {c['to_id']}**: {c['reason']}"
            )

    lines.extend(["", "## Requirements Inventory"])
    if not reqs:
        lines.append("- No requirements ingested.")
    else:
        lines.append("| ID | Status | Metric | Statement |")
        lines.append("|---|---|---|---|")
        for r in reqs:
            stmt = str(r.get("statement", "")).replace("|", "/")
            lines.append(
                f"| {r.get('id', '')} | {r.get('status', '')} | {r.get('metric', '') or '-'} | {stmt} |"
            )

    return "\n".join(lines) + "\n"


def generate_audit_pdf(
    snapshot: GraphSnapshot,
    conflicts: list[dict[str, Any]],
) -> bytes:
    """Generate a formatted PDF Conflict Audit Report."""
    from fpdf import FPDF, XPos, YPos

    reqs = [n for n in snapshot.nodes if n.get("label") == "Requirement"]
    sources = [n for n in snapshot.nodes if n.get("label") == "Source"]

    pdf = FPDF()
    pdf.set_auto_page_break(auto=True, margin=15)
    pdf.add_page()

    pdf.set_font("Helvetica", "B", 16)
    pdf.cell(0, 10, "Hardware_Checker - Conflict Audit Report", new_x=XPos.LMARGIN, new_y=YPos.NEXT)

    pdf.set_font("Helvetica", "", 10)
    pdf.cell(
        0,
        6,
        _ascii_safe(
            f"Generated: {dt.datetime.now().strftime('%Y-%m-%d %H:%M')} | "
            f"Requirements: {len(reqs)} | Conflicts: {len(conflicts)} | Sources: {len(sources)}"
        ),
        new_x=XPos.LMARGIN,
        new_y=YPos.NEXT,
    )
    pdf.ln(4)

    pdf.set_font("Helvetica", "B", 12)
    pdf.cell(0, 8, "Active Conflicts", new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    pdf.set_font("Helvetica", "", 10)
    if not conflicts:
        pdf.multi_cell(0, 6, "No active conflicts detected.")
    else:
        for idx, c in enumerate(conflicts, start=1):
            pdf.multi_cell(
                0,
                6,
                _ascii_safe(f"{idx}. [{c['from_id']} <-> {c['to_id']}] {c['reason']}"),
            )
            pdf.ln(1)

    pdf.ln(4)
    pdf.set_font("Helvetica", "B", 12)
    pdf.cell(0, 8, "Requirements Inventory", new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    pdf.set_font("Helvetica", "", 9.5)
    for r in reqs:
        pdf.multi_cell(
            0,
            5.5,
            _ascii_safe(
                f"- {r.get('id', '')} ({r.get('status', '')}): {r.get('statement', '')}"
            ),
        )
        pdf.ln(1)

    return bytes(pdf.output())
