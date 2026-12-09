"""Hardware_Checker Gamified Mission Control UI."""

from __future__ import annotations

import os

import streamlit as st
import streamlit.components.v1 as components

from src.agent import HardwareCheckerAgent
from src.config import AppConfig
from src.extractor import ingest_document
from src.gamification import compute_game_state
from src.graph_store import GraphStore
from src.parsers import parse_file, parse_uploaded_file
from src.visualizer import build_graph_html

st.set_page_config(
    page_title="Hardware_Checker | Mission Control",
    page_icon="🛡️",
    layout="wide",
)

st.markdown(
    """
    <style>
      .block-container {
        padding-top: 3.75rem;
        padding-bottom: 1.5rem;
        max-width: 100%;
      }
      .hud-card {
        background: linear-gradient(145deg, rgba(15, 23, 42, 0.92), rgba(30, 41, 59, 0.85));
        border: 1px solid rgba(71, 85, 105, 0.55);
        border-radius: 12px;
        padding: 14px 16px;
        height: 100%;
      }
      .hud-title {
        font-size: 11px;
        text-transform: uppercase;
        letter-spacing: 0.08em;
        color: #94A3B8;
        margin-bottom: 6px;
        font-weight: 600;
      }
      .bar-bg {
        width: 100%;
        height: 10px;
        background: #0F172A;
        border-radius: 999px;
        overflow: hidden;
        border: 1px solid #334155;
        margin: 6px 0;
      }
      .badge-pill {
        display: inline-block;
        background: rgba(30, 58, 138, 0.45);
        border: 1px solid rgba(96, 165, 250, 0.5);
        color: #DBEAFE;
        border-radius: 999px;
        padding: 2px 9px;
        font-size: 11px;
        margin: 3px 4px 0 0;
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
    )

if "agent" not in st.session_state:
    st.session_state.agent = HardwareCheckerAgent(
        st.session_state.store,
        st.session_state.config,
    )

if "resolved_count" not in st.session_state:
    st.session_state.resolved_count = 0

if "chat_queries" not in st.session_state:
    st.session_state.chat_queries = 0

if "pending_chat" not in st.session_state:
    st.session_state.pending_chat = None

if "messages" not in st.session_state:
    st.session_state.messages = [
        {
            "role": "assistant",
            "content": (
                "Welcome to **Hardware_Checker Mission Control**! Load the sample `Spec_v1` + 6 change requests "
                "from the sidebar (or upload `.pdf`, `.docx`, `.txt`, `.xml` specs) to scan for hardware conflicts, "
                "earn XP, and restore your subsystem shields."
            ),
        }
    ]

store: GraphStore = st.session_state.store
agent: HardwareCheckerAgent = st.session_state.agent
cfg: AppConfig = st.session_state.config

# ------------------------------------------------------------------
# Sidebar: Neo4j, LLM, Sample Mission, & Multi-Format Ingestion
# ------------------------------------------------------------------
with st.sidebar:
    st.title("🛡️ Mission Control")

    if store.mode == "neo4j":
        st.success(f"🟢 Neo4j Online ({store.uri})")
    else:
        st.warning("🟡 In-Memory Mode (Neo4j offline)")

    with st.expander("Neo4j Connection", expanded=False):
        uri = st.text_input("Bolt URI", value=store.uri)
        user = st.text_input("Username", value=store.user)
        password = st.text_input("Password", value=store.password, type="password")
        if st.button("Connect / Reconnect"):
            ok = store.reconnect(uri, user, password)
            if ok:
                st.success("Connected to Neo4j!")
            else:
                st.error(f"Could not connect: {store.connection_error}")
            st.rerun()

    with st.expander("LLM Settings (Optional)", expanded=False):
        provider = st.selectbox("Provider", ["auto", "openai", "google"], index=0)
        openai_key = st.text_input("OpenAI API Key", value=cfg.openai_api_key, type="password")
        google_key = st.text_input("Google API Key", value=cfg.google_api_key, type="password")
        if st.button("Apply LLM Settings"):
            cfg.llm_provider = provider
            cfg.openai_api_key = openai_key
            cfg.google_api_key = google_key
            if openai_key:
                os.environ["OPENAI_API_KEY"] = openai_key
            if google_key:
                os.environ["GOOGLE_API_KEY"] = google_key
            agent.refresh_llm(cfg)
            st.success("LLM settings updated.")

    st.divider()
    st.subheader("🚀 Quick Mission")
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
        total_reqs = 0
        total_conflicts = 0
        for name in ordered_names:
            fpath = sample_dir / name
            if fpath.exists():
                doc = parse_file(fpath)
                res = ingest_document(store, doc, llm=agent.llm)
                total_reqs += len(res.requirements_added)
                total_conflicts += len(res.conflicts_detected)
        st.success(f"Scanned {len(ordered_names)} files: {total_reqs} reqs, {total_conflicts} conflicts!")
        st.rerun()

    if st.button("Reset Mission & Graph", use_container_width=True):
        store.clear_all()
        st.session_state.resolved_count = 0
        st.session_state.chat_queries = 0
        st.info("Mission reset.")
        st.rerun()

    st.divider()
    st.subheader("📄 Multi-Format Ingestion")
    uploaded = st.file_uploader(
        "Upload PDF, DOCX, TXT, or XML specs",
        type=["pdf", "docx", "txt", "xml"],
        accept_multiple_files=True,
    )
    if uploaded and st.button("Ingest Uploaded Files", use_container_width=True):
        added = 0
        conflicts_found = 0
        for uf in uploaded:
            doc = parse_uploaded_file(uf, uf.name)
            res = ingest_document(store, doc, llm=agent.llm)
            added += len(res.requirements_added)
            conflicts_found += len(res.conflicts_detected)
        st.success(f"Ingested {len(uploaded)} file(s): +{added} reqs, {conflicts_found} conflicts.")
        st.rerun()

# ------------------------------------------------------------------
# Compute Live Gamification State & Render HUD
# ------------------------------------------------------------------
snapshot = store.get_snapshot()
reqs = [n for n in snapshot.nodes if n.get("label") == "Requirement"]
conflicts = store.get_conflicts()
sources = [n for n in snapshot.nodes if n.get("label") == "Source"]

game = compute_game_state(
    snapshot,
    resolved_count=st.session_state.resolved_count,
    chat_queries=st.session_state.chat_queries,
)

hud1, hud2, hud3 = st.columns([1.15, 1.15, 1.7], gap="medium")

with hud1:
    badges_html = "".join(
        f'<span class="badge-pill" title="{desc}">{label}</span>'
        for label, desc in game.badges
    ) or '<span style="color:#64748B; font-size:12px;">Ingest specs to unlock badges</span>'
    st.markdown(
        f"""
        <div class="hud-card">
          <div class="hud-title">Engineer Rank · Level {game.level}</div>
          <div style="font-size:18px; font-weight:700; color:#F8FAFC;">{game.rank_title}</div>
          <div style="font-size:12px; color:#93C5FD; margin-top:2px;">{game.xp} XP / {game.next_level_xp} XP</div>
          <div class="bar-bg">
            <div style="width:{int(game.level_progress * 100)}%; height:100%; background:#3B82F6;"></div>
          </div>
          <div style="margin-top:6px;">{badges_html}</div>
        </div>
        """,
        unsafe_allow_html=True,
    )

with hud2:
    st.markdown(
        f"""
        <div class="hud-card">
          <div class="hud-title">Unit Ship-Readiness HP</div>
          <div style="display:flex; justify-content:space-between; align-items:baseline;">
            <span style="font-size:26px; font-weight:800; color:{game.ship_color};">{game.ship_hp}%</span>
            <span style="font-size:12px; font-weight:700; color:{game.ship_color};">{game.ship_status}</span>
          </div>
          <div class="bar-bg">
            <div style="width:{game.ship_hp}%; height:100%; background:{game.ship_color};"></div>
          </div>
          <div style="font-size:12px; color:#94A3B8; margin-top:8px;">
            📋 {len(reqs)} Requirements · 🔴 {len(conflicts)} Active Conflicts · 📄 {len(sources)} Sources
          </div>
        </div>
        """,
        unsafe_allow_html=True,
    )

with hud3:
    shield_rows = ""
    for sh in game.shields:
        shield_rows += (
            f'<div style="display:flex; align-items:center; gap:8px; margin-bottom:5px;">'
            f'<span style="width:145px; font-size:12px; color:#E2E8F0;">{sh.icon} {sh.name}</span>'
            f'<div class="bar-bg" style="flex:1; margin:0;">'
            f'<div style="width:{sh.integrity}%; height:100%; background:{sh.status_color};"></div>'
            f'</div>'
            f'<span style="width:38px; text-align:right; font-size:12px; font-weight:600; color:{sh.status_color};">{sh.integrity}%</span>'
            f'</div>'
        )
    st.markdown(
        f"""
        <div class="hud-card">
          <div class="hud-title">Subsystem Shield Integrity</div>
          {shield_rows}
        </div>
        """,
        unsafe_allow_html=True,
    )

st.write("")

# ------------------------------------------------------------------
# Spacious 4-Tab Workspace
# ------------------------------------------------------------------
tab_graph, tab_quests, tab_chat, tab_docs = st.tabs(
    [
        "🕸️ Tactical Conflict Graph",
        f"🎯 Conflict Quests ({len(game.quests)})",
        "💬 AI Stress-Test Lab",
        "📄 Intel & Specs",
    ]
)

with tab_graph:
    if snapshot.nodes:
        html = build_graph_html(snapshot, height="620px")
        components.html(html, height=630, scrolling=False)
    else:
        st.info("Graph is empty. Click **Load Spec_v1 + 6 Change Requests** in the sidebar to start the mission.")

with tab_quests:
    if not reqs:
        st.info("No active mission yet. Load specs from the sidebar to scan for conflicts.")
    elif not game.quests:
        st.success("🎉 Zero active conflicts! Your hardware build is 100% Ship-Ready.")
    else:
        st.caption("Resolve or waive conflicts to heal your Ship-Readiness HP and earn +50 XP per quest.")
        q_cols = st.columns(2, gap="medium")
        for idx, quest in enumerate(game.quests):
            with q_cols[idx % 2]:
                with st.container(border=True):
                    st.markdown(f"**{quest.quest_id} · {quest.severity}** — `+{quest.xp_reward} XP`")
                    st.markdown(f"#### {quest.title}")
                    st.error(quest.reason)
                    b1, b2 = st.columns(2)
                    with b1:
                        if st.button(
                            f"✅ Resolve (+{quest.xp_reward} XP)",
                            key=f"res_{quest.quest_id}_{quest.from_id}_{quest.to_id}",
                            use_container_width=True,
                        ):
                            store.resolve_conflict(quest.from_id, quest.to_id)
                            st.session_state.resolved_count += 1
                            st.toast(f"Quest {quest.quest_id} resolved! +{quest.xp_reward} XP", icon="🛡️")
                            st.rerun()
                    with b2:
                        if st.button(
                            "🤖 Ask AI Strategy",
                            key=f"ai_{quest.quest_id}_{quest.from_id}_{quest.to_id}",
                            use_container_width=True,
                        ):
                            st.session_state.pending_chat = (
                                f"How should we resolve the conflict between {quest.from_id} and {quest.to_id}: {quest.reason}?"
                            )
                            st.info("Sent to AI Stress-Test Lab! Switch to the **💬 AI Stress-Test Lab** tab.")

with tab_chat:
    q_col1, q_col2, _ = st.columns([1.2, 1.2, 2.0])
    sample_query = None
    with q_col1:
        if st.button("🧪 Stress Test: Ship 5G < EUR 180?", use_container_width=True):
            sample_query = "What is the current state and can we ship 5G streaming under EUR 180?"
    with q_col2:
        if st.button("➕ Add Req: IP69K washdown", use_container_width=True):
            sample_query = "Add requirement: Device must operate in IP69K washdown environments."

    chat_container = st.container(height=440)
    with chat_container:
        for msg in st.session_state.messages:
            with st.chat_message(msg["role"]):
                st.markdown(msg["content"])

    user_prompt = st.chat_input("Ask about conflicts or type 'Add requirement: ...'")
    active_prompt = sample_query or user_prompt or st.session_state.pending_chat
    if active_prompt:
        st.session_state.pending_chat = None
        st.session_state.messages.append({"role": "user", "content": active_prompt})
        reply = agent.chat(active_prompt)
        st.session_state.messages.append({"role": "assistant", "content": reply})
        st.session_state.chat_queries += 1
        st.rerun()

with tab_docs:
    col_c, col_s = st.columns([1, 1], gap="large")
    with col_c:
        st.subheader(f"🔴 Conflict Matrix ({len(conflicts)})")
        if conflicts:
            for idx, c in enumerate(conflicts):
                c1, c2 = st.columns([4, 1])
                with c1:
                    st.error(f"**{c['from_id']}** `-[:CONFLICTS_WITH]->` **{c['to_id']}**\n\n{c['reason']}")
                with c2:
                    if st.button("✅ Resolve", key=f"doc_res_{idx}_{c['from_id']}_{c['to_id']}", use_container_width=True):
                        store.resolve_conflict(c["from_id"], c["to_id"])
                        st.session_state.resolved_count += 1
                        st.toast(f"Resolved {c['from_id']} ↔ {c['to_id']} (+50 XP)", icon="🛡️")
                        st.rerun()
        else:
            st.success("No conflicts detected.")

    with col_s:
        st.subheader(f"📄 Ingested Emails, Specs & Reports ({len(sources)})")
        if sources:
            selected_title = st.selectbox(
                "Select a source document to read",
                [s.get("title", "") for s in sources],
            )
            chosen = next((s for s in sources if s.get("title") == selected_title), None)
            if chosen:
                st.caption(f"Type: {chosen.get('type')} · Date: {chosen.get('date')}")
                st.code(chosen.get("content") or "(No text stored)", language="text")
        else:
            st.info("No documents ingested yet.")

    if reqs:
        st.subheader(f"📋 All Requirements ({len(reqs)})")
        st.dataframe(
            [
                {
                    "ID": r.get("id"),
                    "Status": r.get("status"),
                    "Metric": r.get("metric"),
                    "Statement": r.get("statement"),
                }
                for r in reqs
            ],
            use_container_width=True,
            hide_index=True,
        )
