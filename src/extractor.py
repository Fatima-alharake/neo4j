"""Extraction of Stakeholders, Subsystems, Requirements, and Conflict Detection.

Supports both LLM-structured extraction (via LangChain) and a deterministic
rule-based hardware constraint engine so the system works offline or with any LLM.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from pydantic import BaseModel, Field

from src.graph_store import GraphStore
from src.parsers import ParsedDocument

# Canonical subsystems from the Hardware_Checker schema
CANONICAL_SUBSYSTEMS: dict[str, str] = {
    "Power": "Electrical & Power Distribution",
    "Mechanical/Chassis": "Thermal, Enclosure & Mechanical",
    "Comms/Firmware": "V2I Comms, MCU & Firmware",
    "Security": "Cybersecurity & Compliance",
}

SUBSYSTEM_CONSTRAINTS: list[tuple[str, str, str]] = [
    ("Power", "Comms/Firmware", "12V bus power & voltage stability constrains modem/MCU"),
    ("Power", "Mechanical/Chassis", "Power dissipation drives thermal/enclosure design"),
    ("Mechanical/Chassis", "Power", "Sealed fanless enclosure limits passive thermal dissipation"),
    ("Security", "Comms/Firmware", "Encryption algorithm constrains packet latency budget"),
]


class ExtractedRequirementItem(BaseModel):
    id: str = Field(description="Short requirement ID like REQ-01 or CR-01")
    statement: str = Field(description="Clear requirement or constraint statement")
    metric: str = Field(default="", description="Quantified metric if present, e.g. '<= 12W', '< 450g'")
    stakeholder_name: str = Field(default="Systems Engineering")
    stakeholder_role: str = Field(default="Systems Lead")
    subsystem: str = Field(default="Power")


class ExtractionResult(BaseModel):
    requirements: list[ExtractedRequirementItem] = Field(default_factory=list)


class ConflictItem(BaseModel):
    existing_req_id: str = Field(description="ID of the existing requirement that conflicts")
    reason: str = Field(description="Concise engineering explanation of why they conflict")


class ConflictDetectionResult(BaseModel):
    conflicts: list[ConflictItem] = Field(default_factory=list)


class BatchConflictItem(BaseModel):
    new_req_id: str = Field(description="ID of the newly ingested requirement")
    existing_req_id: str = Field(description="ID of the conflicting existing or peer requirement")
    reason: str = Field(description="Concise engineering explanation of why they conflict")


class BatchConflictDetectionResult(BaseModel):
    conflicts: list[BatchConflictItem] = Field(default_factory=list)


@dataclass
class IngestionSummary:
    source_title: str
    requirements_added: list[str] = field(default_factory=list)
    conflicts_detected: list[tuple[str, str, str]] = field(default_factory=list)


def _normalize_subsystem(raw: str, allow_custom: bool = False) -> str:
    low = raw.lower().strip()
    if allow_custom and raw.strip() and low not in ("power", "mechanical/chassis", "comms/firmware", "security"):
        # Preserve explicit custom subsystem names like Finance, Optics, Braking, etc.
        if any(k in low for k in ("finance", "cost", "budget", "bom", "pricing")):
            return "Finance"
        return raw.strip()[:40]
    if any(k in low for k in ("finance", "cost", "budget", "bom", "eur")):
        return "Finance"
    if any(k in low for k in ("power", "12v", "watt", "24w", "12w", "7.5v", "cold-crank")):
        return "Power"
    if any(k in low for k in ("mech", "enclosure", "chassis", "thermal", "fan", "heatsink", "ip67", "ip69", "450g", "300g", "weight")):
        return "Mechanical/Chassis"
    if any(k in low for k in ("sec", "cyber", "rsa", "encrypt", "hsm", "compliance")):
        return "Security"
    if any(k in low for k in ("comm", "firmware", "v2i", "5g", "dashcam", "latency", "50ms", "85ms", "mcu", "telemetry")):
        return "Comms/Firmware"
    if allow_custom and raw.strip():
        return raw.strip()[:40]
    return "Comms/Firmware"


def _extract_metric(text: str) -> str:
    patterns = [
        r"(<=|>=|<|>)\s*\d+(?:\.\d+)?\s*(?:W|g|ms|V|EUR|deg C|°C)",
        r"\bEUR\s*\d+\b",
        r"\b\d+(?:\.\d+)?\s*(?:W|g|ms|V)\b",
        r"\bIP\d{2}K?\b",
        r"\bRSA-\d+\b",
        r"\b-\d+\s*deg\s*C\b",
    ]
    found: list[str] = []
    for pat in patterns:
        for m in re.finditer(pat, text, flags=re.IGNORECASE):
            val = m.group(0).strip()
            if val not in found:
                found.append(val)
    return ", ".join(found[:3])


def _infer_stakeholder(text: str, filename: str) -> tuple[str, str]:
    low = (text + " " + filename).lower()
    if "client pm" in low or "client_pm" in low:
        return "Client PM", "Client PM"
    if "thermal" in low:
        return "Thermal Lead", "Thermal Lead"
    if "firmware" in low:
        return "Firmware Lead", "Firmware Lead"
    if "security" in low or "cybersecurity" in low:
        return "Safety Lead", "Cybersecurity / Safety Lead"
    if "qa" in low or "lab" in low or "test_report" in low:
        return "QA / Lab Team", "Safety & QA Lead"

    owner_m = re.search(r"\[Owner:\s*([^\]]+)\]", text, flags=re.IGNORECASE)
    if owner_m:
        owner = owner_m.group(1).strip()
        return f"{owner} Lead", f"{owner} Lead"
    return "Systems Lead", "Systems Engineering"


def extract_deterministic(doc: ParsedDocument, existing_reqs: list[dict[str, Any]]) -> ExtractionResult:
    """Deterministic parser for Baseline Specs, Change Requests, and general requirements."""
    lines = [ln.strip() for ln in doc.content.splitlines() if ln.strip()]
    items: list[ExtractedRequirementItem] = []

    # 1) Check for explicit REQ-XX or VII-REQ-XX lines (e.g. Spec_v1.docx or PURE XML)
    req_pattern = re.compile(r"^([A-Z]{2,6}-(?:REQ-)?\d+)\s*(?:\(([^)]+)\))?\s*:\s*(.+)$", re.IGNORECASE)
    for line in lines:
        m = req_pattern.match(line)
        if m:
            req_id = m.group(1).upper()
            domain_hint = m.group(2) or ""
            stmt = re.sub(r"\[Owner:\s*[^\]]+\]", "", m.group(3)).strip()
            owner_m = re.search(r"\[Owner:\s*([^\]]+)\]", m.group(3), flags=re.IGNORECASE)
            owner = owner_m.group(1).strip() if owner_m else domain_hint
            sub = _normalize_subsystem(owner or stmt)
            st_name, st_role = _infer_stakeholder(line, doc.title)
            items.append(
                ExtractedRequirementItem(
                    id=req_id,
                    statement=stmt,
                    metric=_extract_metric(stmt),
                    stakeholder_name=st_name,
                    stakeholder_role=st_role,
                    subsystem=sub,
                )
            )

    if items:
        return ExtractionResult(requirements=items)

    # 2) Single change-request / email / lab-report document
    body_lines = [
        ln
        for ln in lines
        if not re.match(r"^(From|Role|Subsystem|Date|Subject|Channel)\s*:", ln, flags=re.IGNORECASE)
    ]
    # Skip title header line if multiple body lines exist and first looks like a title
    if len(body_lines) > 1 and (
        body_lines[0].startswith("Thermal Engineering")
        or body_lines[0].startswith("Email 05")
        or body_lines[0].startswith("Lab Test Report")
    ):
        statement = " ".join(body_lines[1:]).strip()
    else:
        statement = " ".join(body_lines).strip()

    if not statement:
        statement = doc.content[:300].strip()

    # Generate clean ID from filename or sequence
    stem = re.sub(r"[^A-Za-z0-9]+", "_", doc.title.rsplit(".", 1)[0]).strip("_")
    req_id = stem[:24] if stem else f"REQ-{len(existing_reqs) + 1:02d}"

    st_name, st_role = _infer_stakeholder(doc.content, doc.title)
    sub_match = re.search(r"Subsystem\s*:\s*(.+)", doc.content, flags=re.IGNORECASE)
    if sub_match:
        sub = _normalize_subsystem(sub_match.group(1), allow_custom=True)
    else:
        sub = _normalize_subsystem(statement)

    items.append(
        ExtractedRequirementItem(
            id=req_id,
            statement=statement,
            metric=_extract_metric(statement),
            stakeholder_name=st_name,
            stakeholder_role=st_role,
            subsystem=sub,
        )
    )
    return ExtractionResult(requirements=items)


def detect_conflicts_deterministic(
    new_req: dict[str, Any],
    existing_reqs: list[dict[str, Any]],
) -> list[tuple[str, str, str]]:
    """Detect physical, electrical, thermal, latency, and cost conflicts between requirements.

    Returns list of (req_id_a, req_id_b, reason).
    """
    conflicts: list[tuple[str, str, str]] = []
    new_id = str(new_req.get("id", ""))
    new_stmt = str(new_req.get("statement", "")).lower()

    for ex in existing_reqs:
        ex_id = str(ex.get("id", ""))
        if not ex_id or ex_id == new_id:
            continue
        ex_stmt = str(ex.get("statement", "")).lower()
        pair_reasons: list[str] = []

        # Rule 1: 5G / 4K streaming vs 12W power budget & Fanless <450g enclosure
        if ("5g" in new_stmt and "dashcam" in new_stmt) or ("4k" in new_stmt and "5g" in new_stmt):
            if "12w" in ex_stmt:
                pair_reasons.append("5G + 4K streaming exceeds 12W power budget")
            if "fanless" in ex_stmt or "450g" in ex_stmt:
                pair_reasons.append("5G + 4K thermal load violates fanless <450g enclosure")

        # Reverse direction
        if ("5g" in ex_stmt and "dashcam" in ex_stmt) or ("4k" in ex_stmt and "5g" in ex_stmt):
            if "12w" in new_stmt:
                pair_reasons.append("12W power budget conflicts with 5G + 4K streaming")
            if "7.5v" in new_stmt or "cold-crank" in new_stmt:
                pair_reasons.append("Cold-crank 7.5V drop reboots 5G modem")

        # Rule 2: 24W / active fan / +300g heatsink vs Fanless <450g & 12W & No PCB redesign
        if "24w" in new_stmt or "active cooling fan" in new_stmt or "+300g" in new_stmt:
            if "fanless" in ex_stmt or "450g" in ex_stmt:
                pair_reasons.append("Active fan / +300g heatsink breaks fanless IP67 <450g constraint")
            if "12w" in ex_stmt:
                pair_reasons.append("24W peak power exceeds 12W auxiliary bus limit")
            if "5g" in ex_stmt and "dashcam" in ex_stmt:
                pair_reasons.append("24W thermal load caused by 5G + video encoder")

        # Rule 3: Software RSA-4096 adds 85ms vs 50ms V2I alert budget & RSA-4096 requirement
        if "85ms" in new_stmt and "rsa-4096" in new_stmt:
            if "50ms" in ex_stmt:
                pair_reasons.append("85ms software RSA-4096 breaks 50ms V2I latency budget")
            if "rsa-4096" in ex_stmt and "telemetry" in ex_stmt:
                pair_reasons.append("RSA-4096 CPU overhead causes latency violation")
        if "50ms" in new_stmt and "85ms" in ex_stmt:
            pair_reasons.append("50ms V2I latency budget broken by 85ms RSA-4096")

        # Rule 4: Hardware HSM chip vs BOM <= EUR 180 / No PCB redesigns
        if "hsm" in new_stmt and ("eur 180" in ex_stmt or "no pcb redesign" in ex_stmt):
            pair_reasons.append("Dedicated hardware HSM chip violates EUR 180 BOM & no-PCB-redesign lock")
        if ("eur 180" in new_stmt or "no pcb redesign" in new_stmt):
            if "hsm" in ex_stmt:
                pair_reasons.append("No-PCB-redesign & EUR 180 BOM blocks dedicated hardware HSM chip")
            if "+300g" in ex_stmt or "active cooling fan" in ex_stmt or "24w" in ex_stmt:
                pair_reasons.append("EUR 180 BOM & Q3 lock conflicts with heatsink/fan redesign")
            if "5g" in ex_stmt and "dashcam" in ex_stmt:
                pair_reasons.append("5G + 4K streaming cannot ship under EUR 180 BOM without redesign")

        # Rule 5: Cold-crank -20 deg C 12V bus drops to 7.5V vs REQ-01 (12V) & 5G modem
        if ("7.5v" in new_stmt or "cold-crank" in new_stmt) and ("12v" in ex_stmt and "12w" in ex_stmt):
            pair_reasons.append("Cold-crank 7.5V drop violates 12V auxiliary bus stability")
        if ("7.5v" in new_stmt or "cold-crank" in new_stmt) and "5g" in ex_stmt:
            pair_reasons.append("7.5V bus drop reboots 5G modem during cold-crank")

        # Rule 6: IP69K washdown vs fanless/active cooling fan/IP67 enclosure
        if "ip69k" in new_stmt:
            if "active cooling fan" in ex_stmt or "+300g" in ex_stmt:
                pair_reasons.append("IP69K high-pressure washdown seals conflict with active cooling fan")
            if "ip67" in ex_stmt or "450g" in ex_stmt:
                pair_reasons.append("IP69K washdown enclosure upgrades/impacts IP67 <450g mechanical spec")

        # Rule 7: Generic numeric power/weight/latency check for user-added requirements
        if not pair_reasons:
            new_w = re.search(r"(\d+(?:\.\d+)?)\s*w\b", new_stmt)
            ex_w = re.search(r"<=\s*(\d+(?:\.\d+)?)\s*w\b", ex_stmt)
            if new_w and ex_w and float(new_w.group(1)) > float(ex_w.group(1)):
                pair_reasons.append(f"Power {new_w.group(1)}W exceeds {ex_w.group(1)}W limit")

        if pair_reasons:
            conflicts.append((new_id, ex_id, "; ".join(pair_reasons)))

    return conflicts


def detect_conflicts(
    new_req: dict[str, Any],
    existing_reqs: list[dict[str, Any]],
    llm: Any | None = None,
) -> list[tuple[str, str, str]]:
    """Detect conflicts using the LLM when configured, falling back to deterministic rules."""
    new_id = str(new_req.get("id", ""))
    others = [r for r in existing_reqs if r.get("id") and r.get("id") != new_id]
    if not others:
        return []

    if llm is not None:
        try:
            structured_llm = llm.with_structured_output(ConflictDetectionResult)
            existing_text = "\n".join(
                f"- {r.get('id')}: {r.get('statement')} (Metric: {r.get('metric') or 'N/A'})"
                for r in others
            )
            prompt = (
                "You are a senior hardware systems engineer checking for requirements conflicts.\n"
                "Compare the NEW requirement against the EXISTING requirements below.\n"
                "Identify any physical, electrical, power, thermal, mechanical/weight, latency, "
                "security/compliance, or BOM cost/schedule conflicts.\n"
                "Only report genuine conflicts.\n\n"
                f"NEW REQUIREMENT:\n- {new_id}: {new_req.get('statement')} "
                f"(Metric: {new_req.get('metric') or 'N/A'})\n\n"
                f"EXISTING REQUIREMENTS:\n{existing_text}"
            )
            result: ConflictDetectionResult = structured_llm.invoke(prompt)
            valid_ids = {str(r.get("id")) for r in others}
            return [
                (new_id, c.existing_req_id, c.reason)
                for c in result.conflicts
                if c.existing_req_id in valid_ids
            ]
        except Exception:
            pass

    return detect_conflicts_deterministic(new_req, existing_reqs)


def _chunk_text(text: str, max_chars: int = 12000) -> list[str]:
    """Split long document text along line boundaries into manageable chunks."""
    if len(text) <= max_chars:
        return [text]
    chunks: list[str] = []
    current: list[str] = []
    current_len = 0
    for line in text.splitlines(keepends=True):
        if current_len + len(line) > max_chars and current:
            chunks.append("".join(current))
            current = []
            current_len = 0
        current.append(line)
        current_len += len(line)
    if current:
        chunks.append("".join(current))
    return chunks


def _filter_candidate_requirements(
    new_reqs: list[dict[str, Any]],
    existing_reqs: list[dict[str, Any]],
    max_candidates: int = 60,
) -> list[dict[str, Any]]:
    """Pre-filter existing requirements by subsystem/keyword relevance for large graphs."""
    if len(existing_reqs) <= max_candidates:
        return existing_reqs

    new_subs = {_normalize_subsystem(str(r.get("statement", ""))) for r in new_reqs}
    related_subs = set(new_subs)
    for src, dst, _ in SUBSYSTEM_CONSTRAINTS:
        if src in new_subs:
            related_subs.add(dst)
        if dst in new_subs:
            related_subs.add(src)

    prioritized: list[dict[str, Any]] = []
    others: list[dict[str, Any]] = []
    for ex in existing_reqs:
        ex_sub = _normalize_subsystem(str(ex.get("statement", "")))
        if ex_sub in related_subs:
            prioritized.append(ex)
        else:
            others.append(ex)
    return (prioritized + others)[:max_candidates]


def detect_conflicts_batch(
    new_reqs: list[dict[str, Any]],
    existing_reqs: list[dict[str, Any]],
    llm: Any | None = None,
) -> list[tuple[str, str, str]]:
    """Check a batch of newly ingested requirements against existing requirements in 1 LLM call."""
    if not new_reqs:
        return []

    new_ids = {str(r.get("id", "")) for r in new_reqs if r.get("id")}
    others = [r for r in existing_reqs if r.get("id") and str(r.get("id")) not in new_ids]

    if llm is not None and (others or len(new_reqs) > 1):
        try:
            candidates = _filter_candidate_requirements(new_reqs, others)
            structured_llm = llm.with_structured_output(BatchConflictDetectionResult)
            new_text = "\n".join(
                f"- {r.get('id')}: {r.get('statement')} (Metric: {r.get('metric') or 'N/A'})"
                for r in new_reqs
            )
            existing_text = "\n".join(
                f"- {r.get('id')}: {r.get('statement')} (Metric: {r.get('metric') or 'N/A'})"
                for r in candidates
            ) or "(None)"
            prompt = (
                "You are a senior hardware systems engineer checking for requirements conflicts.\n"
                "Compare ALL NEW requirements below against the EXISTING requirements (and each other).\n"
                "Identify any physical, electrical, power, thermal, mechanical/weight, latency, "
                "security/compliance, or BOM cost/schedule conflicts. Only report genuine conflicts.\n\n"
                f"NEW REQUIREMENTS:\n{new_text}\n\n"
                f"EXISTING REQUIREMENTS:\n{existing_text}"
            )
            result: BatchConflictDetectionResult = structured_llm.invoke(prompt)
            valid_targets = new_ids | {str(r.get("id")) for r in candidates}
            out: list[tuple[str, str, str]] = []
            seen: set[tuple[str, str]] = set()
            for c in result.conflicts:
                if (
                    c.new_req_id in new_ids
                    and c.existing_req_id in valid_targets
                    and c.new_req_id != c.existing_req_id
                ):
                    pair = tuple(sorted((c.new_req_id, c.existing_req_id)))
                    if pair not in seen:
                        seen.add(pair)
                        out.append((c.new_req_id, c.existing_req_id, c.reason))
            return out
        except Exception:
            pass

    # Deterministic fallback across all new requirements
    all_pool = existing_reqs + new_reqs
    out_det: list[tuple[str, str, str]] = []
    seen_det: set[tuple[str, str]] = set()
    for nr in new_reqs:
        for a, b, reason in detect_conflicts_deterministic(nr, all_pool):
            pair = tuple(sorted((a, b)))
            if pair not in seen_det:
                seen_det.add(pair)
                out_det.append((a, b, reason))
    return out_det


def ingest_document(
    store: GraphStore,
    doc: ParsedDocument,
    llm: Any | None = None,
    config: Any | None = None,
) -> IngestionSummary:
    """Parse, chunk & index, extract entities, populate Neo4j/GraphStore, and batch-link conflicts."""
    from src.retriever import chunk_document, embed_texts, find_best_chunk_id

    store.merge_source(doc.title, doc.doc_type, doc.date, content=doc.content)

    rag_chunks = chunk_document(doc.content, doc.title)
    embeddings = embed_texts([c["text"] for c in rag_chunks], config=config) if rag_chunks else None
    for idx, c in enumerate(rag_chunks):
        emb = embeddings[idx] if embeddings and idx < len(embeddings) else None
        store.merge_chunk(
            chunk_id=c["id"],
            source_title=doc.title,
            index=c["index"],
            text=c["text"],
            embedding=emb,
        )

    existing_reqs = store.get_requirements()

    extracted_items: list[ExtractedRequirementItem] = []
    seen_ids: set[str] = set()
    if llm is not None:
        try:
            structured_llm = llm.with_structured_output(ExtractionResult)
            for chunk in _chunk_text(doc.content, max_chars=12000):
                prompt = (
                    "Extract all hardware requirements, change requests, or test findings from this document excerpt. "
                    "Use subsystems from (Power, Mechanical/Chassis, Comms/Firmware, Security) when they fit, "
                    "or assign a concise domain subsystem name (e.g. Optics, Braking, Propulsion, RF/Antenna) "
                    "if the requirement belongs to another engineering domain.\n\n"
                    f"Document Title: {doc.title}\nContent:\n{chunk}"
                )
                res: ExtractionResult = structured_llm.invoke(prompt)
                for item in res.requirements:
                    if item.id not in seen_ids:
                        seen_ids.add(item.id)
                        extracted_items.append(item)
        except Exception:
            extracted_items = []

    if not extracted_items:
        extracted_items = extract_deterministic(doc, existing_reqs).requirements

    summary = IngestionSummary(source_title=doc.title)
    new_req_dicts: list[dict[str, Any]] = []

    for item in extracted_items:
        sub = _normalize_subsystem(item.subsystem, allow_custom=True)
        store.merge_subsystem(sub, CANONICAL_SUBSYSTEMS.get(sub, sub))
        store.merge_stakeholder(item.stakeholder_name, item.stakeholder_role)
        store.link_belongs_to(item.stakeholder_name, sub)

        store.merge_requirement(
            req_id=item.id,
            statement=item.statement,
            metric=item.metric,
            status="Active",
        )
        store.link_requested(item.stakeholder_name, item.id)
        store.link_extracted_from(item.id, doc.title)
        best_chunk_id = find_best_chunk_id(item.statement, rag_chunks)
        if best_chunk_id:
            store.link_supported_by(item.id, best_chunk_id)
        summary.requirements_added.append(item.id)
        new_req_dicts.append(
            {
                "id": item.id,
                "statement": item.statement,
                "metric": item.metric,
            }
        )

    # Batch conflict detection: 1 LLM call per document instead of 1 per requirement
    detected = detect_conflicts_batch(new_req_dicts, existing_reqs, llm=llm)
    for a, b, reason in detected:
        store.link_conflicts_with(a, b, reason)
        summary.conflicts_detected.append((a, b, reason))

    return summary


def _unwrap_llm_text(content: Any) -> str:
    """Extract plain text from string or list-of-blocks LLM responses."""
    if isinstance(content, str):
        return content.strip()
    if isinstance(content, list):
        parts: list[str] = []
        for block in content:
            if isinstance(block, str):
                parts.append(block)
            elif isinstance(block, dict) and block.get("type") == "text":
                txt = block.get("text", "")
                if txt:
                    parts.append(str(txt))
        if parts:
            return "\n".join(parts).strip()
    return str(content).strip()


def propose_conflict_fixes(
    from_id: str,
    from_statement: str,
    to_id: str,
    to_statement: str,
    reason: str,
    llm: Any | None = None,
) -> list[str]:
    """Propose concrete engineering trade-off options to resolve a conflict."""
    if llm is not None:
        try:
            prompt = (
                "You are a principal hardware systems engineer. Propose 3 concise, concrete "
                "engineering trade-off options (with estimated cost, power, weight, or schedule impact) "
                "to resolve the conflict below. Return each option as a short bullet point.\n\n"
                f"Requirement A ({from_id}): {from_statement}\n"
                f"Requirement B ({to_id}): {to_statement}\n"
                f"Conflict Reason: {reason}"
            )
            resp = llm.invoke(prompt)
            text = _unwrap_llm_text(getattr(resp, "content", resp))
            lines = [ln.lstrip("-*• ").strip() for ln in text.splitlines() if ln.strip()]
            if lines:
                return lines[:4]
        except Exception:
            pass

    low = (reason + " " + from_statement + " " + to_statement).lower()
    if "rsa-4096" in low or "50ms" in low or "85ms" in low:
        return [
            "Add a dedicated hardware HSM / crypto accelerator (+EUR 12 BOM, <5ms latency).",
            "Switch telemetry signing to ECDSA P-256 (cuts MCU latency from 85ms to ~12ms, requires compliance waiver).",
            "Relax V2I safety alert budget from 50ms to 100ms for encrypted packets (requires safety sign-off).",
        ]
    if "hsm" in low or "eur 180" in low or "pcb redesign" in low:
        return [
            "Increase unit BOM cap from EUR 180 to EUR 210 to accommodate HSM / thermal upgrades.",
            "Defer 4K streaming + HSM to Rev-B (Q4) and ship telemetry-only Rev-A in Q3.",
            "Offload video encoding to an external dashcam module over USB/Ethernet (no main PCB redesign).",
        ]
    if "24w" in low or "12w" in low or "heatsink" in low or "fanless" in low or "450g" in low:
        return [
            "Drop 4K live streaming to 1080p H.265 event-triggered clips (keeps peak power <= 14W).",
            "Raise mechanical weight cap from 450g to 750g for a passive die-cast aluminum finned chassis (stays fanless IP67).",
            "Upgrade auxiliary power feed to 24V/2A or add an inline DC-DC regulator.",
        ]
    if "7.5v" in low or "cold-crank" in low:
        return [
            "Add a wide-input buck-boost pre-regulator (6V-36V) on the 5G modem rail (+EUR 6 BOM).",
            "Add a supercapacitor hold-up bank to bridge 7.5V cold-crank dips without modem brownout.",
            "Implement graceful 5G modem brownout shedding during -20 deg C cranking events.",
        ]
    if "ip69k" in low:
        return [
            "Use a sealed die-cast IP69K enclosure with hydrophobic ePTFE pressure-equalization vent (no fan).",
            "Restrict IP69K washdown requirement to external connectors only via M12/Deutsch sealed harnesses.",
        ]
    return [
        f"Negotiate a spec waiver on {from_id} or {to_id} with the owning subsystem lead.",
        "Split conflicting capabilities into a phased hardware revision (Rev-A vs Rev-B).",
    ]


def preview_requirement_impact(
    store: GraphStore,
    statement: str,
    llm: Any | None = None,
) -> dict[str, Any]:
    """Simulate adding a requirement without mutating the graph (What-If Preview)."""
    existing = store.get_requirements()
    candidate_id = f"PREVIEW-{len(existing) + 1:02d}"
    metric = _extract_metric(statement)
    subsystem = _normalize_subsystem(statement)

    detected = detect_conflicts(
        {"id": candidate_id, "statement": statement, "metric": metric},
        existing,
        llm=llm,
    )

    impacted_subsystems: set[str] = {subsystem}
    for _, existing_id, _ in detected:
        ctx = store.get_requirement_context(existing_id)
        for s in ctx.get("subsystems", []):
            if s.get("name"):
                impacted_subsystems.add(s["name"])

    return {
        "candidate_id": candidate_id,
        "statement": statement,
        "metric": metric,
        "subsystem": subsystem,
        "conflicts": detected,
        "impacted_subsystems": sorted(impacted_subsystems),
    }
