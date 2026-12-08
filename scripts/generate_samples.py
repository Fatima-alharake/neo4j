"""Generate the ready-to-use sample specification and 6 change-request files."""

from __future__ import annotations

from pathlib import Path

from docx import Document
from fpdf import FPDF


def _write_docx(path: Path, heading: str, paragraphs: list[str]) -> None:
    doc = Document()
    doc.add_heading(heading, level=1)
    for p in paragraphs:
        doc.add_paragraph(p)
    doc.save(str(path))


def _write_pdf(path: Path, heading: str, lines: list[str]) -> None:
    pdf = FPDF()
    pdf.add_page()
    pdf.set_font("Helvetica", "B", 14)
    pdf.cell(0, 10, heading, ln=True)
    pdf.ln(4)
    pdf.set_font("Helvetica", "", 11)
    for line in lines:
        pdf.multi_cell(0, 7, line)
        pdf.ln(2)
    pdf.output(str(path))


def generate_all(output_dir: Path | None = None) -> list[Path]:
    """Generate Spec_v1.docx and the 6 change-request files in output_dir."""
    target = output_dir or (Path(__file__).resolve().parent.parent / "data" / "sample_specs")
    target.mkdir(parents=True, exist_ok=True)

    created: list[Path] = []

    # 1. Baseline Spec (Spec_v1.docx)
    spec_path = target / "Spec_v1.docx"
    _write_docx(
        spec_path,
        "Baseline Spec (Spec_v1 - On-Board Vehicle Telemetry Unit)",
        [
            "Date: 2026-10-01 | Author: Systems Engineering",
            "REQ-01 (Power): Total unit power draw <= 12W on the 12V auxiliary bus. [Owner: Power]",
            "REQ-02 (Enclosure/Weight): Fanless IP67 enclosure, total weight < 450g. [Owner: Mechanical]",
            "REQ-03 (Latency): V2I safety alerts must transmit within 50ms. [Owner: Comms/Firmware]",
            "REQ-04 (Security): Telemetry packets must use RSA-4096 encryption. [Owner: Cybersecurity]",
        ],
    )
    created.append(spec_path)

    # 2. Email_01_Client_PM.txt
    email1_path = target / "Email_01_Client_PM.txt"
    email1_path.write_text(
        "From: Client PM (Sarah Jenkins)\n"
        "Role: Client PM\n"
        "Subsystem: Comms/Firmware\n"
        "Date: 2026-10-12\n"
        "Subject: Change Request CR-01 - Live 4K Dashcam Streaming\n\n"
        "Client wants live 4K dashcam streaming over 5G added to the unit, not just telemetry.\n",
        encoding="utf-8",
    )
    created.append(email1_path)

    # 3. Email_02_Thermal_Eng.docx
    email2_path = target / "Email_02_Thermal_Eng.docx"
    _write_docx(
        email2_path,
        "Thermal Engineering Assessment - 5G + 4K Streaming",
        [
            "From: Thermal Lead (Marcus Vance)",
            "Role: Thermal Lead",
            "Subsystem: Mechanical/Chassis",
            "Date: 2026-10-14",
            "5G + video encoder pushes peak power to 24W. Sealed IP67 box can't dissipate >15W passively; "
            "we need an active cooling fan or a +300g aluminum heatsink.",
        ],
    )
    created.append(email2_path)

    # 4. Slack_03_Firmware.txt
    slack3_path = target / "Slack_03_Firmware.txt"
    slack3_path.write_text(
        "From: Firmware Lead (Elena Rostova)\n"
        "Role: Firmware Lead\n"
        "Subsystem: Comms/Firmware\n"
        "Date: 2026-10-15\n"
        "Channel: #v2i-firmware\n\n"
        "Software RSA-4096 on current MCU adds 85ms per packet, breaking our 50ms V2I alert budget.\n",
        encoding="utf-8",
    )
    created.append(slack3_path)

    # 5. Email_04_Security.txt
    email4_path = target / "Email_04_Security.txt"
    email4_path.write_text(
        "From: Cybersecurity Lead (David Chen)\n"
        "Role: Safety Lead\n"
        "Subsystem: Security\n"
        "Date: 2026-10-16\n"
        "Subject: Re: RSA-4096 Latency Impact\n\n"
        "Compliance won't let us drop below RSA-4096 unless we add a dedicated hardware HSM chip.\n",
        encoding="utf-8",
    )
    created.append(email4_path)

    # 6. Email_05_Client_PM.pdf
    email5_path = target / "Email_05_Client_PM.pdf"
    _write_pdf(
        email5_path,
        "Email 05 - BOM Cost & Schedule Lock",
        [
            "From: Client PM (Sarah Jenkins)",
            "Role: Client PM | Subsystem: Power | Date: 2026-10-18",
            "Reminder: unit BOM cost must stay under EUR 180 and Q3 delivery is locked - no PCB redesigns.",
        ],
    )
    created.append(email5_path)

    # 7. Test_Report_06_Lab.pdf
    test6_path = target / "Test_Report_06_Lab.pdf"
    _write_pdf(
        test6_path,
        "Lab Test Report 06 - Cold-Crank Power Bus Validation",
        [
            "From: QA / Lab Team (Priya Patel)",
            "Role: Safety Lead | Subsystem: Power | Date: 2026-10-20",
            "Cold-crank test at -20 deg C shows 12V bus drops to 7.5V, rebooting the 5G modem.",
        ],
    )
    created.append(test6_path)

    return created


if __name__ == "__main__":
    files = generate_all()
    for f in files:
        print(f"Generated: {f}")
