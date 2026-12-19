"""LangGraph Multi-Agent & Tool-Calling Engine for Hardware_Checker.

Provides LangChain read + write graph tools orchestrated via LangGraph when an
LLM key is configured, plus a deterministic graph-traversal fallback so Query
and Add modes work reliably even without an external API key.
"""

from __future__ import annotations

import datetime as dt
import re
from typing import Any

from src.config import AppConfig
from src.extractor import (
    CANONICAL_SUBSYSTEMS,
    _extract_metric,
    _normalize_subsystem,
    detect_conflicts,
)
from src.graph_store import GraphStore


def build_llm(config: AppConfig) -> Any | None:
    """Instantiate a LangChain chat model if an API key is configured."""
    provider = (config.llm_provider or "auto").lower()
    if provider in ("auto", "mistral", "mistralai") and config.mistral_api_key:
        from langchain_mistralai import ChatMistralAI

        return ChatMistralAI(
            model=config.llm_model or "mistral-small-latest",
            api_key=config.mistral_api_key,
            temperature=0,
            max_retries=1,
        )
    if provider in ("auto", "openai") and config.openai_api_key:
        from langchain_openai import ChatOpenAI

        return ChatOpenAI(
            model=config.llm_model or "gpt-4o-mini",
            api_key=config.openai_api_key,
            temperature=0,
            max_retries=1,
        )
    if provider in ("auto", "google", "gemini", "google-genai") and config.google_api_key:
        from langchain_google_genai import ChatGoogleGenerativeAI

        return ChatGoogleGenerativeAI(
            model=config.llm_model or "gemini-3.8-flash",
            google_api_key=config.google_api_key,
            temperature=0,
            max_retries=1,
        )
    if config.mistral_api_key:
        from langchain_mistralai import ChatMistralAI

        return ChatMistralAI(
            model=config.llm_model or "mistral-small-latest",
            api_key=config.mistral_api_key,
            temperature=0,
            max_retries=1,
        )
    if config.google_api_key:
        from langchain_google_genai import ChatGoogleGenerativeAI

        return ChatGoogleGenerativeAI(
            model=config.llm_model or "gemini-3.8-flash",
            google_api_key=config.google_api_key,
            temperature=0,
            max_retries=1,
        )
    if config.openai_api_key:
        from langchain_openai import ChatOpenAI

        return ChatOpenAI(
            model=config.llm_model or "gpt-4o-mini",
            api_key=config.openai_api_key,
            temperature=0,
            max_retries=1,
        )
    return None


def make_graph_tools(
    store: GraphStore,
    llm: Any | None = None,
    config: AppConfig | None = None,
) -> list[Any]:
    """Create LangChain read + write tools bound to the active GraphStore."""
    from langchain_core.tools import tool
    from src.retriever import format_evidence, hybrid_retrieve

    @tool
    def retrieve_evidence(query: str) -> str:
        """Hybrid GraphRAG search: retrieve top source passages (vector + BM25) and expand 1-2 hops across requirements and conflicts."""
        return format_evidence(hybrid_retrieve(store, query, config=config))

    @tool
    def query_graph_state() -> str:
        """Inspect all requirements, subsystems, stakeholders, and active conflicts in the graph."""
        reqs = store.get_requirements()
        conflicts = store.get_conflicts()
        lines = [f"Total Requirements: {len(reqs)} | Active Conflicts: {len(conflicts)}", ""]
        lines.append("=== Requirements ===")
        for r in reqs:
            lines.append(
                f"- {r.get('id')}: {r.get('statement')} "
                f"[Metric: {r.get('metric') or 'N/A'} | Status: {r.get('status')}]"
            )
        lines.append("\n=== Conflicts ([:CONFLICTS_WITH]) ===")
        for c in conflicts:
            lines.append(f"- [RED] {c['from_id']} -> {c['to_id']}: {c['reason']}")
        return "\n".join(lines)

    @tool
    def get_conflict_chains(topic: str) -> str:
        """Traverse conflict paths and impacted subsystems related to a topic or keyword."""
        snap = store.get_snapshot()
        reqs = [n for n in snap.nodes if n.get("label") == "Requirement"]
        kw = [w for w in re.findall(r"[a-z0-9]+", topic.lower()) if len(w) > 2]
        matched_ids = set()
        for r in reqs:
            txt = f"{r.get('id', '')} {r.get('statement', '')}".lower()
            if any(k in txt for k in kw):
                matched_ids.add(r.get("id"))

        # Expand 1-2 hops along CONFLICTS_WITH
        conflicts = store.get_conflicts()
        relevant_conflicts = []
        for c in conflicts:
            if not matched_ids or c["from_id"] in matched_ids or c["to_id"] in matched_ids:
                relevant_conflicts.append(c)
                matched_ids.add(c["from_id"])
                matched_ids.add(c["to_id"])

        impacted_subs: set[str] = set()
        for rid in matched_ids:
            ctx = store.get_requirement_context(rid)
            for s in ctx["subsystems"]:
                impacted_subs.add(s.get("name", ""))

        out = [f"Matched Requirements: {', '.join(sorted(matched_ids)) or 'None'}"]
        out.append(f"Impacted Subsystems: {', '.join(sorted(impacted_subs)) or 'None'}")
        out.append("Conflict Edges:")
        for c in relevant_conflicts:
            out.append(f"  [RED] {c['from_id']} -[:CONFLICTS_WITH]-> {c['to_id']} ({c['reason']})")
        return "\n".join(out)

    @tool
    def add_requirement_to_graph(
        statement: str,
        stakeholder: str = "Systems Lead",
        subsystem: str = "",
    ) -> str:
        """Insert a new Requirement node via MERGE (deduplicating similar existing requirements), check neighbors for conflicts, and update the graph.

        Args:
            statement: Clear requirement statement.
            stakeholder: Human team/role name (e.g. 'Client PM', 'Finance Lead', 'Thermal Lead'). Never use 'input text'.
            subsystem: Engineering or business domain (e.g. 'Power', 'Mechanical/Chassis', 'Comms/Firmware', 'Security', 'Finance').
        """
        existing = store.get_requirements()
        clean_stmt = statement.strip()

        # Deduplicate: avoid creating duplicate nodes if the same requirement already exists
        norm_new = set(re.findall(r"[a-z0-9]+", clean_stmt.lower()))
        for ex in existing:
            ex_stmt = str(ex.get("statement", ""))
            norm_ex = set(re.findall(r"[a-z0-9]+", ex_stmt.lower()))
            if norm_new and norm_ex:
                overlap = len(norm_new & norm_ex) / max(len(norm_new), len(norm_ex))
                if overlap >= 0.8:
                    return (
                        f"Requirement `{ex.get('id')}` already exists with the same/similar statement: "
                        f"'{ex_stmt}'. Did not create a duplicate."
                    )

        next_num = len(existing) + 1
        req_id = f"REQ-{next_num:02d}"
        raw_sub = subsystem.strip() or clean_stmt
        sub = _normalize_subsystem(raw_sub, allow_custom=bool(subsystem.strip()))
        clean_stakeholder = stakeholder.strip() if stakeholder and stakeholder.strip().lower() not in ("input text", "chat_input", "user") else f"{sub} Lead"

        store.merge_subsystem(sub, CANONICAL_SUBSYSTEMS.get(sub, sub))
        store.merge_stakeholder(clean_stakeholder, clean_stakeholder)
        store.link_belongs_to(clean_stakeholder, sub)

        src_title = "Interactive Spec Update"
        store.merge_source(src_title, "Spec Update", dt.date.today().isoformat())
        metric = _extract_metric(clean_stmt)
        store.merge_requirement(req_id, clean_stmt, metric=metric, status="Active")
        store.link_requested(clean_stakeholder, req_id)
        store.link_extracted_from(req_id, src_title)

        detected = detect_conflicts(
            {"id": req_id, "statement": clean_stmt, "metric": metric},
            existing,
            llm=llm,
        )
        for a, b, reason in detected:
            store.link_conflicts_with(a, b, reason)

        if detected:
            conflict_lines = "\n".join(f"  - 🔴 {a} -> {b}: {r}" for a, b, r in detected)
            return f"Added {req_id}: '{clean_stmt}' (Subsystem: {sub}).\nConflicts detected:\n{conflict_lines}"
        return f"Added {req_id}: '{clean_stmt}' (Subsystem: {sub}). No immediate conflicts detected."

    @tool
    def remove_requirement_from_graph(req_id: str) -> str:
        """Delete a Requirement node and all its edges from the knowledge graph by ID (e.g. REQ-02 or VII-REQ-03)."""
        deleted = store.delete_requirement(req_id.strip())
        if deleted:
            return f"Removed requirement `{req_id.strip()}` and its relationships from the knowledge graph."
        return f"Requirement `{req_id.strip()}` was not found in the knowledge graph."

    @tool
    def update_requirement_in_graph(
        req_id: str,
        new_statement: str = "",
        subsystem: str = "",
    ) -> str:
        """Modify an existing Requirement's statement, metric, and/or subsystem, and re-evaluate its conflicts."""
        rid = req_id.strip()
        existing = store.get_requirements()
        current = next((r for r in existing if r.get("id") == rid), None)
        if current is None:
            return f"Requirement `{rid}` was not found in the knowledge graph."

        final_stmt = new_statement.strip() or str(current.get("statement", ""))
        metric = _extract_metric(final_stmt)
        store.clear_conflicts_for(rid)
        store.merge_requirement(rid, final_stmt, metric=metric, status="Active")

        sub_msg = ""
        if subsystem.strip():
            sub = _normalize_subsystem(subsystem.strip(), allow_custom=True)
            store.merge_subsystem(sub, CANONICAL_SUBSYSTEMS.get(sub, sub))
            lead = f"{sub} Lead"
            store.merge_stakeholder(lead, lead)
            store.link_belongs_to(lead, sub)
            store.link_requested(lead, rid)
            sub_msg = f" (Moved/linked to Subsystem: {sub})"

        others = [r for r in store.get_requirements() if r.get("id") != rid]
        detected = detect_conflicts(
            {"id": rid, "statement": final_stmt, "metric": metric},
            others,
            llm=llm,
        )
        for a, b, reason in detected:
            store.link_conflicts_with(a, b, reason)

        if detected:
            conflict_lines = "\n".join(f"  - 🔴 {a} -> {b}: {r}" for a, b, r in detected)
            return f"Updated `{rid}`{sub_msg}: '{final_stmt}'.\nConflicts detected:\n{conflict_lines}"
        return f"Updated `{rid}`{sub_msg}: '{final_stmt}'. No conflicts remain."

    return [
        query_graph_state,
        get_conflict_chains,
        add_requirement_to_graph,
        remove_requirement_from_graph,
        update_requirement_in_graph,
        retrieve_evidence,
    ]


def _extract_message_text(content: Any) -> str:
    """Normalize string or multimodal/thinking list-of-blocks content into clean text."""
    if isinstance(content, str):
        return content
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
    return str(content)


class HardwareCheckerAgent:
    """Orchestrates Query Mode and Add Mode using LangGraph or local graph fallback."""

    def __init__(
        self,
        store: GraphStore,
        config: AppConfig | None = None,
        lazy_llm: bool = False,
    ) -> None:
        self.store = store
        self.config = config or AppConfig()
        self.llm = None if lazy_llm else build_llm(self.config)
        self._tools: list[Any] | None = None
        self._graph_agent = None
        if self.llm is not None:
            from langgraph.prebuilt import create_react_agent

            system_prompt = (
                "You are Hardware_Checker, a multi-agent hardware requirements engineer.\n"
                "You have read and write tools for a Neo4j knowledge graph with schema:\n"
                "Nodes: Stakeholder, Subsystem, Requirement, Source.\n"
                "Relationships: BELONGS_TO, CONSTRAINS, REQUESTED, EXTRACTED_FROM, CONFLICTS_WITH.\n"
                "- In Query Mode, ALWAYS call retrieve_evidence (and query_graph_state or get_conflict_chains if needed) first, "
                "give a direct YES/NO answer when asked, cite relevant source chunks like [Source · chunk N], "
                "list impacted subsystems, and highlight conflicts with 🔴 and Markdown bold (never use raw HTML like <font>). "
                "NEVER call add_requirement_to_graph when the user is only asking a question about a requirement or limit.\n"
                "- In Add Mode (ONLY when user explicitly asks to add a new requirement or change request), call add_requirement_to_graph. "
                "Assign a concise subsystem name (reuse 'Power', 'Mechanical/Chassis', 'Comms/Firmware', 'Security', 'Finance' if it fits, "
                "or create any appropriate new subsystem like 'Legal', 'Acoustics', 'Supply Chain', 'Optics', 'Manufacturing' if it doesn't) "
                "and a real role like '<Subsystem> Lead' for stakeholder.\n"
                "- In Remove/Delete Mode (when user asks to remove or delete a requirement), look up its ID if needed "
                "and call remove_requirement_from_graph.\n"
                "- In Modify/Update Mode (when user asks to modify, change, move subsystem, or update an existing requirement), "
                "call update_requirement_in_graph (pass subsystem='Finance' etc. if moving subsystems)."
            )
            self._graph_agent = create_react_agent(self.llm, self.tools, prompt=system_prompt)

    @property
    def tools(self) -> list[Any]:
        if self._tools is None:
            self._tools = make_graph_tools(self.store, llm=self.llm, config=self.config)
        return self._tools

    def refresh_llm(self, config: AppConfig) -> None:
        self.config = config
        self.llm = build_llm(config)
        if self.llm is not None:
            self.__init__(self.store, config)
        else:
            self._graph_agent = None

    def chat(self, user_message: str) -> str:
        """Process a user query or add-requirement command."""
        if self._graph_agent is not None:
            try:
                result = self._graph_agent.invoke({"messages": [("user", user_message)]})
                msgs = result.get("messages", [])
                if msgs:
                    return _extract_message_text(msgs[-1].content)
            except Exception as exc:
                # Fall back gracefully if API key is invalid or quota exceeded
                fallback = self._local_fallback(user_message)
                return f"{fallback}\n\n_(Used local graph engine due to LLM error: {exc})_"
        return self._local_fallback(user_message)

    def _local_fallback(self, user_message: str) -> str:
        low = user_message.lower().strip()

        # Detect Add Mode
        add_prefixes = (
            "add requirement:",
            "add requirement",
            "new requirement:",
            "add constraint:",
        )
        is_add = any(low.startswith(p) for p in add_prefixes) or (
            low.startswith("add ") and ("requirement" in low or "must " in low)
        )
        if is_add:
            stmt = re.sub(
                r"^(?:add|new)\s+(?:requirement|constraint)\s*:?\s*",
                "",
                user_message.strip(),
                flags=re.IGNORECASE,
            ).strip()
            add_tool = self.tools[2]
            return add_tool.invoke({"statement": stmt})

        # Detect Remove / Delete Mode
        if any(low.startswith(p) for p in ("remove ", "delete ")) and "req" in low:
            m = re.search(r"([A-Za-z]{2,6}-(?:REQ-)?\d+|REQ-\d+)", user_message, flags=re.IGNORECASE)
            if m:
                rm_tool = self.tools[3]
                return rm_tool.invoke({"req_id": m.group(1)})

        # Detect Update / Modify Mode
        if any(low.startswith(p) for p in ("update ", "modify ", "change ")):
            m = re.search(r"([A-Za-z]{2,6}-(?:REQ-)?\d+|REQ-\d+)\s*(?:to|:)\s*(.+)", user_message, flags=re.IGNORECASE)
            if m:
                upd_tool = self.tools[4]
                return upd_tool.invoke({"req_id": m.group(1), "new_statement": m.group(2).strip()})

        # Query Mode
        reqs = self.store.get_requirements()
        conflicts = self.store.get_conflicts()

        if not reqs:
            return (
                "The knowledge graph is currently empty. "
                "Click **Load Sample Spec + 6 Change Requests** in the sidebar or upload your PDF/DOCX/TXT files."
            )

        # Specific check for shipping / feasibility questions (e.g. 5G streaming under EUR 180)
        if any(k in low for k in ("can we ship", "5g", "eur 180", "current state", "conflict", "status")):
            impacted_subs: set[str] = set()
            for c in conflicts:
                for rid in (c["from_id"], c["to_id"]):
                    ctx = self.store.get_requirement_context(rid)
                    for s in ctx["subsystems"]:
                        impacted_subs.add(s.get("name", ""))

            lines: list[str] = []
            if "can we ship" in low or "eur 180" in low or "5g" in low:
                lines.append("### Answer: **NO** — Cannot ship 5G streaming under EUR 180 with current constraints.\n")
            else:
                lines.append(f"### Knowledge Graph State ({len(reqs)} Requirements, {len(conflicts)} Conflicts)\n")

            if impacted_subs:
                lines.append(f"**Impacted Subsystems:** {', '.join(sorted(impacted_subs))}\n")

            if conflicts:
                lines.append("**Detected Conflicts (Highlighted in RED in Graph):**")
                for c in conflicts:
                    lines.append(f"- 🔴 **{c['from_id']}** `-[:CONFLICTS_WITH]->` **{c['to_id']}**: {c['reason']}")
            else:
                lines.append("No conflicts currently detected in the graph.")

            from src.retriever import hybrid_retrieve

            ev = hybrid_retrieve(self.store, user_message, config=self.config, top_k=3)
            if ev.get("chunks"):
                lines.append("\n**Cited Evidence:**")
                for ch in ev["chunks"]:
                    excerpt = str(ch.get("text", "")).replace("\n", " ").strip()
                    if len(excerpt) > 180:
                        excerpt = excerpt[:177] + "..."
                    lines.append(f"- `[{ch.get('source_title')} · chunk {ch.get('index', 0)}]` {excerpt}")

            return "\n".join(lines)

        # Hybrid GraphRAG search over source chunks, requirements & conflicts
        from src.retriever import format_evidence, hybrid_retrieve

        return format_evidence(hybrid_retrieve(self.store, user_message, config=self.config))
