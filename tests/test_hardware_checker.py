"""End-to-end tests for Hardware_Checker parsers, graph store, conflict engine, and agent."""

from __future__ import annotations

from pathlib import Path

from scripts.generate_samples import generate_all, generate_pure_xml_sample
from src.agent import HardwareCheckerAgent, _extract_message_text
from src.exporter import generate_audit_markdown, generate_audit_pdf
from src.extractor import (
    _chunk_text,
    _filter_candidate_requirements,
    _unwrap_llm_text,
    detect_conflicts_batch,
    ingest_document,
    preview_requirement_impact,
    propose_conflict_fixes,
)
from src.gamification import compute_game_state
from src.graph_store import GraphStore
from src.parsers import parse_bytes, parse_file
from src.visualizer import build_graph_html


def test_generate_and_ingest_samples(tmp_path: Path) -> None:
    files = generate_all(tmp_path)
    assert len(files) == 7

    store = GraphStore(force_memory=True)
    ordered = [
        "Spec_v1.docx",
        "Email_01_Client_PM.txt",
        "Email_02_Thermal_Eng.docx",
        "Slack_03_Firmware.txt",
        "Email_04_Security.txt",
        "Email_05_Client_PM.pdf",
        "Test_Report_06_Lab.pdf",
    ]
    for name in ordered:
        doc = parse_file(tmp_path / name)
        assert doc.content, f"Empty content for {name}"
        ingest_document(store, doc)

    reqs = store.get_requirements()
    assert len(reqs) >= 10  # 4 baseline + 6 change requests
    conflicts = store.get_conflicts()
    assert len(conflicts) >= 5, f"Expected >=5 conflicts, got {conflicts}"

    # Verify visualizer renders RED conflict edges
    html = build_graph_html(store.get_snapshot())
    assert "CONFLICTS_WITH" in html
    assert "#DC2626" in html


def test_xml_parser() -> None:
    xml_data = b"<spec><req id='R1'>Power draw &lt;= 10W</req></spec>"
    doc = parse_bytes(xml_data, "sample_pure.xml")
    assert "Power draw <= 10W" in doc.content


def test_agent_query_and_add_modes(tmp_path: Path) -> None:
    generate_all(tmp_path)
    store = GraphStore(force_memory=True)
    for f in sorted(tmp_path.iterdir()):
        ingest_document(store, parse_file(f))

    agent = HardwareCheckerAgent(store)

    # Query mode
    q_reply = agent.chat("What is the current state and can we ship 5G streaming under EUR 180?")
    assert "NO" in q_reply
    assert "CONFLICTS_WITH" in q_reply

    # Add mode
    before_count = len(store.get_requirements())
    add_reply = agent.chat("Add requirement: Device must operate in IP69K washdown environments.")
    after_count = len(store.get_requirements())
    assert after_count == before_count + 1
    assert "Added" in add_reply

    # Update mode
    upd_reply = agent.chat("Update REQ-01 to Total unit power draw <= 30W on the 12V auxiliary bus.")
    assert "Updated" in upd_reply

    # Remove mode
    rm_reply = agent.chat("Remove requirement REQ-02")
    assert "Removed" in rm_reply
    assert len(store.get_requirements()) == before_count


def test_gamification_and_resolve_conflict(tmp_path: Path) -> None:
    generate_all(tmp_path)
    store = GraphStore(force_memory=True)
    for f in sorted(tmp_path.iterdir()):
        ingest_document(store, parse_file(f))

    game_before = compute_game_state(store.get_snapshot(), resolved_count=0, chat_queries=1)
    assert game_before.ship_hp < 100
    assert len(game_before.quests) >= 5
    assert game_before.xp > 0

    first_q = game_before.quests[0]
    store.resolve_conflict(first_q.from_id, first_q.to_id)
    game_after = compute_game_state(store.get_snapshot(), resolved_count=1, chat_queries=1)
    assert len(game_after.quests) == len(game_before.quests) - 1
    assert game_after.ship_hp > game_before.ship_hp


def test_whatif_fixes_export_and_pure_xml(tmp_path: Path) -> None:
    generate_all(tmp_path)
    pure_xml = generate_pure_xml_sample(tmp_path / "pure")
    assert pure_xml.exists()

    store = GraphStore(force_memory=True)
    for f in sorted(tmp_path.glob("*.*")):
        ingest_document(store, parse_file(f))

    # What-If Preview should NOT mutate graph
    before = len(store.get_requirements())
    pv = preview_requirement_impact(store, "Device must operate in IP69K washdown environments.")
    assert len(store.get_requirements()) == before
    assert len(pv["conflicts"]) >= 1

    # AI Fix Proposals
    fixes = propose_conflict_fixes("REQ-04", "RSA-4096", "REQ-03", "50ms latency", "85ms RSA-4096 breaks 50ms")
    assert len(fixes) >= 2

    # Export Markdown & PDF
    snap = store.get_snapshot()
    conflicts = store.get_conflicts()
    md = generate_audit_markdown(snap, conflicts)
    pdf_bytes = generate_audit_pdf(snap, conflicts)
    assert "Conflict Audit Report" in md
    assert pdf_bytes.startswith(b"%PDF")

    # PURE XML ingestion (4 separate VII-REQ-* nodes)
    pure_doc = parse_file(pure_xml)
    res = ingest_document(store, pure_doc)
    assert len(res.requirements_added) == 4


def test_extract_message_text_blocks() -> None:
    blocks = [
        {"type": "text", "text": "Clean answer text.", "extras": {"signature": "abc123"}},
    ]
    assert _extract_message_text(blocks) == "Clean answer text."
    assert _extract_message_text("Plain string") == "Plain string"


def test_chunking_and_batch_conflict_detection() -> None:
    long_text = "\n".join(f"REQ-{i:02d}: Power draw <= 12W" for i in range(1, 200))
    chunks = _chunk_text(long_text, max_chars=1000)
    assert len(chunks) > 1
    assert "".join(chunks) == long_text

    many_existing = [{"id": f"EX-{i:02d}", "statement": f"Power limit {i}W"} for i in range(80)]
    filtered = _filter_candidate_requirements(
        [{"id": "NEW-01", "statement": "Total power 24W"}],
        many_existing,
        max_candidates=25,
    )
    assert len(filtered) == 25

    batch_conflicts = detect_conflicts_batch(
        [{"id": "NEW-5G", "statement": "Client wants live 4K dashcam streaming over 5G"}],
        [{"id": "REQ-01", "statement": "Total unit power draw <= 12W on the 12V auxiliary bus."}],
    )
    assert len(batch_conflicts) == 1
    assert batch_conflicts[0][0] == "NEW-5G"
    assert batch_conflicts[0][1] == "REQ-01"


def test_custom_subsystem_preserved() -> None:
    store = GraphStore(force_memory=True)
    doc = parse_bytes(
        b"Subsystem: Optics & LiDAR\nLiDAR sensor must achieve 150m range in fog.",
        "Optics_Spec.txt",
    )
    ingest_document(store, doc)
    subs = {n.get("name") for n in store.get_snapshot().nodes if n.get("label") == "Subsystem"}
    assert "Optics & LiDAR" in subs

    # Deduplication & Finance subsystem
    agent = HardwareCheckerAgent(store)
    r1 = agent.chat("Add requirement: Unit BOM cost must stay under EUR 180.")
    r2 = agent.chat("Add requirement: Unit BOM cost must stay under EUR 180.")
    assert "Added" in r1
    assert "already exists" in r2
    subs2 = {n.get("name") for n in store.get_snapshot().nodes if n.get("label") == "Subsystem"}
    assert "Finance" in subs2

    # Unwrap list-of-blocks response in extractor
    assert _unwrap_llm_text([{"type": "text", "text": "Option 1", "extras": {"signature": "x"}}]) == "Option 1"


def test_hybrid_graphrag_chunking_and_retrieval() -> None:
    from src.retriever import chunk_document, format_evidence, hybrid_retrieve

    long_text = "\n".join(
        [
            "Thermal Lab Report: Passive cooling chassis reached 92C during 5G modem stress test.",
            "Power budget note: Total unit power draw <= 12W on the 12V auxiliary bus.",
        ]
        + [f"Filler calibration line {i} for thermal chamber verification." for i in range(20)]
    )
    chunks = chunk_document(long_text, "Lab_Thermal.txt", chunk_size=220, overlap=40)
    assert len(chunks) >= 2
    assert chunks[0]["id"] == "Lab_Thermal.txt::chunk-0"

    store = GraphStore(force_memory=True)
    doc1 = parse_bytes(
        b"Total unit power draw <= 12W on the 12V auxiliary bus.",
        "Spec_v1.txt",
    )
    doc2 = parse_bytes(
        b"Client wants live 4K dashcam streaming over 5G (~15W modem draw).",
        "Email_01_Client_PM.txt",
    )
    ingest_document(store, doc1)
    ingest_document(store, doc2)

    snap = store.get_snapshot()
    chunk_nodes = [n for n in snap.nodes if n.get("label") == "Chunk"]
    assert len(chunk_nodes) >= 2
    supported_edges = [e for e in snap.edges if e.get("type") == "SUPPORTED_BY"]
    assert len(supported_edges) >= 2

    # Ensure visualizer skips Chunk nodes
    html = build_graph_html(snap)
    assert "::chunk-0" not in html

    # Hybrid retrieval returns cited chunks + linked requirements + conflicts
    result = hybrid_retrieve(store, "5G streaming power draw")
    assert result["chunks"]
    assert result["requirements"]
    assert result["conflicts"]
    evidence_text = format_evidence(result)
    assert "chunk 0" in evidence_text
    assert "CONFLICTS_WITH" in evidence_text

    # Agent fallback includes cited source passages
    agent = HardwareCheckerAgent(store)
    reply = agent.chat("What is the current state and can we ship 5G streaming?")
    assert "Cited Evidence" in reply
    assert "chunk 0" in reply
