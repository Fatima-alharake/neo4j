"""Hardware_Checker: Clean 3-pane Knowledge Graph & Requirements Conflict Workbench."""

from __future__ import annotations

import os
import threading

import streamlit as st
import streamlit.components.v1 as components

from src.agent import HardwareCheckerAgent
from src.config import AppConfig
from src.exporter import generate_audit_markdown, generate_audit_pdf
from src.extractor import (
    CANONICAL_SUBSYSTEMS,
    ingest_document,
    preview_requirement_impact,
    propose_conflict_fixes,
)
from src.gamification import compute_game_state
from src.graph_store import GraphStore
from src.parsers import parse_file, parse_uploaded_file
from src.visualizer import build_graph_html

st.set_page_config(
    page_title="Hardware_Checker",
    page_icon="🛡️",
    layout="wide",
    initial_sidebar_state="collapsed",
)

# Clean light-mode editorial styling inspired by BridgeFinder
st.markdown(
    """
    <style>
      .stApp {
        background-color: #F8F7F4;
        color: #111827;
      }
      .block-container {
        padding-top: 3.6rem;
        padding-bottom: 1.5rem;
        padding-left: 1.5rem;
        padding-right: 1.5rem;
        max-width: 100%;
      }
      .bf-card {
        background: #FFFFFF;
        border: 1px solid #E5E7EB;
        border-radius: 14px;
        padding: 14px 16px;
        margin-bottom: 12px;
      }
      .bf-section-label {
        font-size: 11px;
        font-weight: 700;
        letter-spacing: 0.08em;
        text-transform: uppercase;
        color: #6B7280;
        margin-bottom: 10px;
      }
      .bf-agent-row {
        display: flex;
        align-items: flex-start;
        gap: 8px;
        margin-bottom: 9px;
        font-size: 12.5px;
      }
      .bf-check {
        color: #10B981;
        font-weight: 700;
        font-size: 13px;
        line-height: 1.3;
      }
      .bf-status-pill {
        display: flex;
        align-items: center;
        justify-content: flex-end;
        gap: 10px;
        background: #FFFFFF;
        border: 1px solid #E5E7EB;
        border-radius: 999px;
        padding: 7px 14px;
        font-size: 12px;
        color: #111827;
      }
      .bf-conflict-item {
        background: #FEF2F2;
        border: 1px solid #FECACA;
        border-radius: 10px;
        padding: 9px 11px;
        margin-bottom: 8px;
        font-size: 12px;
        color: #1F2937;
      }
      /* Black pill primary button */
      div.stButton > button[kind="primary"] {
        background-color: #111827;
        color: #FFFFFF;
        border: 1px solid #111827;
        border-radius: 999px;
        font-weight: 600;
      }
      div.stButton > button[kind="primary"]:hover {
        background-color: #1F2937;
        border-color: #1F2937;
      }
      div.stButton > button {
        border-radius: 999px;
      }
      @keyframes bf-spin {
        to { transform: rotate(360deg); }
      }
      .bf-spinner {
        display: inline-block;
        width: 11px;
        height: 11px;
        border: 2px solid #D1D5DB;
        border-top-color: #111827;
        border-radius: 50%;
        animation: bf-spin 0.7s linear infinite;
        vertical-align: middle;
        margin-right: 4px;
      }
    </style>
    """,
    unsafe_allow_html=True,
)

# ------------------------------------------------------------------
# Session State Initialization
# ------------------------------------------------------------------
if "config" not in st.session_state:
    st.session_state.config = AppConfig()

if "store" not in st.session_state:
    cfg: AppConfig = st.session_state.config
    st.session_state.store = GraphStore(
        uri=cfg.neo4j_uri,
        user=cfg.neo4j_user,
        password=cfg.neo4j_password,
        force_memory=True,
    )

if "agent" not in st.session_state:
    st.session_state.agent = HardwareCheckerAgent(
        st.session_state.store,
        st.session_state.config,
        lazy_llm=True,
    )

if "bg_status" not in st.session_state:
    st.session_state.bg_status = {"neo4j": "connecting", "llm": "connecting", "done": False}
    st.session_state.bg_synced = False

    def _connect_backends(
        bg_store: GraphStore,
        bg_agent: HardwareCheckerAgent,
        bg_cfg: AppConfig,
        status: dict[str, object],
    ) -> None:
        try:
            ok = bg_store.reconnect(bg_cfg.neo4j_uri, bg_cfg.neo4j_user, bg_cfg.neo4j_password)
            status["neo4j"] = "neo4j" if ok else "memory"
        except Exception:
            status["neo4j"] = "memory"
        try:
            bg_agent.refresh_llm(bg_cfg)
            status["llm"] = "active" if bg_agent.llm is not None else "fallback"
        except Exception:
            status["llm"] = "fallback"
        status["done"] = True

    threading.Thread(
        target=_connect_backends,
        args=(
            st.session_state.store,
            st.session_state.agent,
            st.session_state.config,
            st.session_state.bg_status,
        ),
        daemon=True,
    ).start()

if "resolved_count" not in st.session_state:
    st.session_state.resolved_count = 0

if "chat_queries" not in st.session_state:
    st.session_state.chat_queries = 0

if "focus_subsystem" not in st.session_state:
    st.session_state.focus_subsystem = "All"

if "whatif_preview" not in st.session_state:
    st.session_state.whatif_preview = None

if "fix_proposals" not in st.session_state:
    st.session_state.fix_proposals = {}

def _default_messages() -> list[dict[str, str]]:
    return [
        {
            "role": "assistant",
            "content": (
                "Load **Spec_v1 + 6 Change Requests** (in the **Documents** tab) or upload your own "
                "`.pdf`, `.docx`, `.txt`, or `.xml` specs, then ask a question or add a requirement above."
            ),
        }
    ]


if "messages" not in st.session_state:
    st.session_state.messages = _default_messages()

store: GraphStore = st.session_state.store
agent: HardwareCheckerAgent = st.session_state.agent
cfg: AppConfig = st.session_state.config

snapshot = store.get_snapshot()
reqs = [n for n in snapshot.nodes if n.get("label") == "Requirement"]
conflicts = store.get_conflicts()
sources = [n for n in snapshot.nodes if n.get("label") == "Source"]

game = compute_game_state(
    snapshot,
    resolved_count=st.session_state.resolved_count,
    chat_queries=st.session_state.chat_queries,
)

# ------------------------------------------------------------------
# Top Bar: Brand + Search/Query Input + Analyze / What-If + Status Pill
# ------------------------------------------------------------------
top_brand, top_input, top_btn, top_whatif, top_xp = st.columns([1.25, 3.55, 0.85, 0.85, 1.75], gap="small")

with top_brand:
    st.markdown(
        "<div style='display:flex; align-items:center; gap:8px; padding-top:6px;'>"
        "<span style='font-size:20px;'>🛡️</span>"
        "<span style='font-size:17px; font-weight:700; color:#111827;'>Hardware_Checker</span>"
        "</div>",
        unsafe_allow_html=True,
    )

with top_input:
    query_text = st.text_input(
        "Query or Add Requirement",
        placeholder="Ask about conflicts or type 'Add requirement: Device must operate in IP69K washdown environments.'",
        label_visibility="collapsed",
        key="top_query_input",
    )

with top_btn:
    analyze_clicked = st.button("Analyze", type="primary", use_container_width=True)

with top_whatif:
    whatif_clicked = st.button("What-If", help="Preview conflicts before committing to the graph", use_container_width=True)

with top_xp:
    bg_status = st.session_state.bg_status

    def _render_status_pill() -> None:
        if not bg_status["done"]:
            neo_txt = (
                "<span class='bf-spinner'></span>Neo4j"
                if bg_status["neo4j"] == "connecting"
                else ("🟢 Neo4j" if bg_status["neo4j"] == "neo4j" else "🟡 In-Memory")
            )
            llm_txt = (
                "<span class='bf-spinner'></span>LLM"
                if bg_status["llm"] == "connecting"
                else ("🤖 LLM Active" if bg_status["llm"] == "active" else "⚙️ Rule Engine")
            )
        else:
            neo_txt = "🟢 Neo4j" if store.mode == "neo4j" else "🟡 In-Memory"
            llm_txt = "🤖 LLM Active" if agent.llm is not None else "⚙️ Rule Engine"

        st.markdown(
            f"""
            <div class="bf-status-pill">
              <span style="font-weight:600;">{neo_txt}</span>
              <span style="color:#D1D5DB;">|</span>
              <span style="font-weight:600;">{llm_txt}</span>
              <span style="color:#D1D5DB;">|</span>
              <span style="color:{'#DC2626' if conflicts else '#059669'}; font-weight:600;">{len(conflicts)} Conflicts</span>
            </div>
            """,
            unsafe_allow_html=True,
        )

    if not bg_status["done"]:
        @st.fragment(run_every=1)
        def _poll_connection_status() -> None:
            _render_status_pill()
            if bg_status["done"] and not st.session_state.get("bg_synced"):
                st.session_state.bg_synced = True
                st.rerun()

        _poll_connection_status()
    else:
        _render_status_pill()

if analyze_clicked and query_text.strip():
    st.session_state.whatif_preview = None
    st.session_state.messages.append({"role": "user", "content": query_text.strip()})
    reply = agent.chat(query_text.strip())
    st.session_state.messages.append({"role": "assistant", "content": reply})
    st.session_state.chat_queries += 1
    st.rerun()

if whatif_clicked and query_text.strip():
    clean_stmt = query_text.strip()
    for prefix in ("add requirement:", "new requirement:", "add constraint:"):
        if clean_stmt.lower().startswith(prefix):
            clean_stmt = clean_stmt[len(prefix):].strip()
            break
    st.session_state.whatif_preview = preview_requirement_impact(store, clean_stmt, llm=agent.llm)
    st.rerun()

st.write("")

# Compact horizontal Agents status strip
db_label = "Neo4j" if store.mode == "neo4j" else "In-Memory Graph"
st.markdown(
    f"""
    <div class="bf-card" style="display:flex; flex-wrap:wrap; justify-content:space-between; align-items:center; gap:12px; padding:10px 16px;">
      <div style="font-size:12px;"><span class="bf-check">✓</span> <b>Document Parser</b> <span style="color:#6B7280;">· {len(sources)} source(s)</span></div>
      <div style="font-size:12px;"><span class="bf-check">✓</span> <b>Graph Builder</b> <span style="color:#6B7280;">· {len(reqs)} reqs ({db_label})</span></div>
      <div style="font-size:12px;"><span class="bf-check">✓</span> <b>Conflict Analyst</b> <span style="color:#6B7280;">· {len(conflicts)} conflict(s) · Readiness {game.ship_hp}%</span></div>
      <div style="font-size:12px;"><span class="bf-check">✓</span> <b>Synthesis</b> <span style="color:#6B7280;">· Ready for query &amp; updates</span></div>
    </div>
    """,
    unsafe_allow_html=True,
)

# ------------------------------------------------------------------
# 2-Pane Workspace Layout (Graph | Right Inspector Tabs)
# ------------------------------------------------------------------
col_center, col_right = st.columns([1.65, 1.05], gap="large")

# === LEFT/MAIN PANE: Interactive Requirement Graph ===
with col_center:
    if snapshot.nodes:
        html = build_graph_html(
            snapshot,
            height="640px",
        )
        components.html(html, height=650, scrolling=False)
    else:
        st.markdown(
            """
            <div class="bf-card" style="height:610px; display:flex; flex-direction:column; align-items:center; justify-content:center; text-align:center;">
              <div style="font-size:28px; margin-bottom:8px;">🕸️</div>
              <div style="font-weight:700; font-size:16px; color:#111827;">Knowledge Graph is Empty</div>
              <div style="color:#6B7280; font-size:13px; max-width:360px; margin-top:6px;">
                Open the <b>Documents</b> tab on the right and click <b>Load Spec_v1 + 6 Change Requests</b> (or upload your own PDF, DOCX, TXT, or XML files).
              </div>
            </div>
            """,
            unsafe_allow_html=True,
        )

# === RIGHT PANE: Answer, Documents, Resolve, Conflicts ===
with col_right:
    tab_ans, tab_docs, tab_res, tab_conf = st.tabs(
        [
            "Answer",
            f"Documents ({len(sources)})",
            f"Resolve ({len(conflicts)})",
            f"Conflicts ({len(conflicts)})",
        ]
    )

    with tab_ans:
        if st.session_state.whatif_preview:
            pv = st.session_state.whatif_preview
            with st.container(border=True):
                st.markdown(f"**🔍 What-If Impact Preview** (`{pv['subsystem']}`)")
                st.caption(pv["statement"])
                if pv["conflicts"]:
                    st.error(
                        f"⚠️ Would trigger **{len(pv['conflicts'])} conflict(s)** "
                        f"(Impacted: {', '.join(pv['impacted_subsystems'])}):"
                    )
                    for _, ex_id, reason in pv["conflicts"]:
                        st.markdown(f"- 🔴 **{ex_id}**: {reason}")
                else:
                    st.success("✅ No conflicts predicted against existing requirements.")
                b_commit, b_dismiss = st.columns(2)
                with b_commit:
                    if st.button("Commit to Graph", type="primary", use_container_width=True):
                        reply = agent.chat(f"Add requirement: {pv['statement']}")
                        st.session_state.messages.append({"role": "user", "content": f"Add requirement: {pv['statement']}"})
                        st.session_state.messages.append({"role": "assistant", "content": reply})
                        st.session_state.whatif_preview = None
                        st.rerun()
                with b_dismiss:
                    if st.button("Dismiss Preview", use_container_width=True):
                        st.session_state.whatif_preview = None
                        st.rerun()

        c1, c2 = st.columns(2)
        quick_q = None
        with c1:
            if st.button("Ship 5G < EUR 180?", use_container_width=True):
                quick_q = "What is the current state and can we ship 5G streaming under EUR 180?"
        with c2:
            if st.button("+ Add IP69K Req", use_container_width=True):
                quick_q = "Add requirement: Device must operate in IP69K washdown environments."

        if quick_q:
            st.session_state.messages.append({"role": "user", "content": quick_q})
            reply = agent.chat(quick_q)
            st.session_state.messages.append({"role": "assistant", "content": reply})
            st.session_state.chat_queries += 1
            st.rerun()

        chat_box = st.container(height=495)
        with chat_box:
            for msg in st.session_state.messages:
                with st.chat_message(msg["role"]):
                    st.markdown(msg["content"])

    with tab_docs:
        if st.button("Load Spec_v1 + 6 Change Requests", type="primary", use_container_width=True):
            sample_dir = cfg.sample_specs_dir
            if not sample_dir.exists() or not list(sample_dir.iterdir()):
                from scripts.generate_samples import generate_all

                generate_all(sample_dir)

            ordered_names = [
                "Spec_v1.docx",
                "Email_01_Client_PM.txt",
                "Email_02_Thermal_Eng.docx",
                "Slack_03_Firmware.txt",
                "Email_04_Security.txt",
                "Email_05_Client_PM.pdf",
                "Test_Report_06_Lab.pdf",
            ]
            for name in ordered_names:
                fpath = sample_dir / name
                if fpath.exists():
                    doc = parse_file(fpath)
                    ingest_document(store, doc, llm=agent.llm, config=cfg)
            st.rerun()

        if st.button("Load PURE VII DUAP (.xml) Sample", use_container_width=True):
            from scripts.generate_samples import generate_pure_xml_sample

            pure_path = generate_pure_xml_sample(cfg.sample_specs_dir.parent / "pure_samples")
            doc = parse_file(pure_path)
            ingest_document(store, doc, llm=agent.llm, config=cfg)
            st.rerun()

        uploaded = st.file_uploader(
            "Upload PDF, DOCX, TXT, or XML",
            type=["pdf", "docx", "txt", "xml"],
            accept_multiple_files=True,
        )
        if uploaded and st.button("Ingest Uploaded Files", use_container_width=True):
            for uf in uploaded:
                doc = parse_uploaded_file(uf, uf.name)
                ingest_document(store, doc, llm=agent.llm, config=cfg)
            st.rerun()

        st.divider()
        if sources:
            selected_title = st.selectbox(
                "Read ingested document",
                [s.get("title", "") for s in sources],
            )
            chosen = next((s for s in sources if s.get("title") == selected_title), None)
            if chosen:
                st.caption(f"{chosen.get('type')} · {chosen.get('date')}")
                st.code(chosen.get("content") or "(No text stored)", language="text")
        else:
            st.caption("No documents ingested yet.")

    with tab_res:
        if not conflicts:
            st.success("All conflicts resolved. Readiness: 100%.")
        else:
            req_map = {r.get("id"): r.get("statement", "") for r in reqs}
            for idx, c in enumerate(conflicts):
                pair_key = f"{c['from_id']}__{c['to_id']}"
                with st.container(border=True):
                    st.markdown(f"**{c['from_id']} ↔ {c['to_id']}**")
                    st.caption(c["reason"])
                    if pair_key in st.session_state.fix_proposals:
                        st.info("**Suggested Engineering Trade-Offs:**")
                        for opt in st.session_state.fix_proposals[pair_key]:
                            st.markdown(f"- {opt}")
                    b_fix, b_res = st.columns(2)
                    with b_fix:
                        if st.button(
                            "💡 AI Fix Proposal",
                            key=f"fix_{idx}_{pair_key}",
                            use_container_width=True,
                        ):
                            st.session_state.fix_proposals[pair_key] = propose_conflict_fixes(
                                c["from_id"],
                                req_map.get(c["from_id"], ""),
                                c["to_id"],
                                req_map.get(c["to_id"], ""),
                                c["reason"],
                                llm=agent.llm,
                            )
                            st.rerun()
                    with b_res:
                        if st.button(
                            "Mark Resolved",
                            key=f"res_{idx}_{pair_key}",
                            use_container_width=True,
                        ):
                            store.resolve_conflict(c["from_id"], c["to_id"])
                            st.session_state.resolved_count += 1
                            st.session_state.fix_proposals.pop(pair_key, None)
                            st.rerun()

        if st.button("Clear Graph & Reset", use_container_width=True):
            store.clear_all()
            st.session_state.resolved_count = 0
            st.session_state.chat_queries = 0
            st.session_state.focus_subsystem = "All"
            st.session_state.whatif_preview = None
            st.session_state.fix_proposals = {}
            st.session_state.messages = _default_messages()
            st.rerun()

    with tab_conf:
        st.markdown(
            f'<div class="bf-section-label">Conflicts ({len(conflicts)})</div>',
            unsafe_allow_html=True,
        )
        ex1, ex2 = st.columns(2)
        with ex1:
            st.download_button(
                "Export Audit (.md)",
                data=generate_audit_markdown(snapshot, conflicts),
                file_name="hardware_checker_audit.md",
                mime="text/markdown",
                use_container_width=True,
            )
        with ex2:
            st.download_button(
                "Export Audit (.pdf)",
                data=generate_audit_pdf(snapshot, conflicts),
                file_name="hardware_checker_audit.pdf",
                mime="application/pdf",
                use_container_width=True,
            )
        st.write("")
        if not conflicts:
            st.caption("No active conflicts.")
        else:
            for c in conflicts:
                st.markdown(
                    f"""
                    <div class="bf-conflict-item">
                      <b style="color:#DC2626;">{c['from_id']} ↔ {c['to_id']}</b><br>
                      <span style="color:#4B5563;">{c['reason']}</span>
                    </div>
                    """,
                    unsafe_allow_html=True,
                )
