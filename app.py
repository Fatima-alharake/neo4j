"""Hardware_Checker Streamlit UI: Spacious Tabbed Workbench for Graph, Chat, and Documents."""

from __future__ import annotations

import os

import streamlit as st
import streamlit.components.v1 as components

from src.agent import HardwareCheckerAgent
from src.config import AppConfig
from src.extractor import ingest_document
from src.graph_store import GraphStore
from src.parsers import parse_file, parse_uploaded_file
from src.visualizer import build_graph_html

st.set_page_config(
    page_title="Hardware_Checker | Conflict Knowledge Graph",
    page_icon="🔴",
    layout="wide",
)

# Subtle layout polish so the workspace uses full screen height & width cleanly
st.markdown(
    """
    <style>
      .block-container {
        padding-top: 1.5rem;
        padding-bottom: 1.5rem;
        max-width: 100%;
      }
      div[data-testid="stMetric"] {
        background: rgba(30, 41, 59, 0.45);
        border: 1px solid rgba(71, 85, 105, 0.45);
        border-radius: 10px;
        padding: 10px 14px;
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

if "messages" not in st.session_state:
    st.session_state.messages = [
        {
            "role": "assistant",
            "content": (
                "Welcome to **Hardware_Checker**! Load the sample `Spec_v1` + 6 change requests "
                "from the sidebar (or upload your own `.pdf`, `.docx`, `.txt`, `.xml` specs), "
                "then ask me about conflicts or add new requirements on the fly."
            ),
        }
    ]

store: GraphStore = st.session_state.store
agent: HardwareCheckerAgent = st.session_state.agent
cfg: AppConfig = st.session_state.config

# ------------------------------------------------------------------
# Sidebar: Neo4j, LLM, Sample Dataset, & Multi-Format Ingestion
# ------------------------------------------------------------------
with st.sidebar:
    st.title("⚙️ Hardware_Checker")

    if store.mode == "neo4j":
        st.success(f"🟢 Connected to Neo4j ({store.uri})")
    else:
        st.warning("🟡 In-Memory Fallback Mode (Neo4j offline)")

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
    st.subheader("📦 Ready-to-Use Example")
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
        st.success(f"Ingested {len(ordered_names)} files ({total_reqs} reqs, {total_conflicts} conflicts).")
        st.rerun()

    if st.button("Clear Knowledge Graph", use_container_width=True):
        store.clear_all()
        st.info("Knowledge graph cleared.")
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
        st.success(f"Ingested {len(uploaded)} file(s): +{added} requirements, {conflicts_found} conflicts.")
        st.rerun()

# ------------------------------------------------------------------
# Top Metrics Bar
# ------------------------------------------------------------------
snapshot = store.get_snapshot()
reqs = [n for n in snapshot.nodes if n.get("label") == "Requirement"]
conflicts = store.get_conflicts()
subsystems = [n for n in snapshot.nodes if n.get("label") == "Subsystem"]
sources = [n for n in snapshot.nodes if n.get("label") == "Source"]

st.markdown("## Hardware_Checker — Requirements Conflict Knowledge Graph")

m1, m2, m3, m4 = st.columns(4)
m1.metric("Requirements", len(reqs))
m2.metric("🔴 Active Conflicts", len(conflicts))
m3.metric("Subsystems", len(subsystems))
m4.metric("Ingested Sources", len(sources))

# ------------------------------------------------------------------
# Spacious Full-Width Tabs
# ------------------------------------------------------------------
tab_graph, tab_chat, tab_docs = st.tabs(
    ["🕸️ Visual Conflict Graph & Inspector", "💬 AI Conflict Chatbot", "📄 Documents & Conflicts Table"]
)

with tab_graph:
    if snapshot.nodes:
        html = build_graph_html(snapshot, height="640px")
        components.html(html, height=650, scrolling=False)
    else:
        st.info("Graph is empty. Click **Load Spec_v1 + 6 Change Requests** in the sidebar to begin.")

with tab_chat:
    q_col1, q_col2, _ = st.columns([1.2, 1.2, 2.0])
    sample_query = None
    with q_col1:
        if st.button("Query: Can we ship 5G < EUR 180?", use_container_width=True):
            sample_query = "What is the current state and can we ship 5G streaming under EUR 180?"
    with q_col2:
        if st.button("Add: IP69K washdown requirement", use_container_width=True):
            sample_query = "Add requirement: Device must operate in IP69K washdown environments."

    chat_container = st.container(height=470)
    with chat_container:
        for msg in st.session_state.messages:
            with st.chat_message(msg["role"]):
                st.markdown(msg["content"])

    user_prompt = st.chat_input("Ask about conflicts or type 'Add requirement: ...'")
    active_prompt = sample_query or user_prompt
    if active_prompt:
        st.session_state.messages.append({"role": "user", "content": active_prompt})
        reply = agent.chat(active_prompt)
        st.session_state.messages.append({"role": "assistant", "content": reply})
        st.rerun()

with tab_docs:
    col_c, col_s = st.columns([1, 1], gap="large")
    with col_c:
        st.subheader(f"🔴 Conflict Matrix ({len(conflicts)})")
        if conflicts:
            for c in conflicts:
                st.error(f"**{c['from_id']}** `-[:CONFLICTS_WITH]->` **{c['to_id']}**\n\n{c['reason']}")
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
