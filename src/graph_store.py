"""Neo4j Knowledge Graph store with seamless in-memory fallback.

Implements the exact 4-node, 5-relationship Hardware_Checker schema:
Nodes:
  - (:Stakeholder {name, role})
  - (:Subsystem {name, domain})
  - (:Requirement {id, statement, metric, status})
  - (:Source {title, type, date})
Relationships:
  - (:Stakeholder)-[:BELONGS_TO]->(:Subsystem)
  - (:Subsystem)-[:CONSTRAINS]->(:Subsystem)
  - (:Stakeholder)-[:REQUESTED]->(:Requirement)
  - (:Requirement)-[:EXTRACTED_FROM]->(:Source)
  - (:Requirement)-[:CONFLICTS_WITH]->(:Requirement)
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from neo4j import GraphDatabase


@dataclass
class GraphSnapshot:
    """Normalized graph snapshot for UI rendering and agent reasoning."""

    nodes: list[dict[str, Any]] = field(default_factory=list)
    edges: list[dict[str, Any]] = field(default_factory=list)
    mode: str = "memory"


class GraphStore:
    """Dual-backend graph store: Neo4j (bolt://localhost:7687) or in-memory fallback."""

    def __init__(
        self,
        uri: str = "bolt://localhost:7687",
        user: str = "neo4j",
        password: str = "password",
        force_memory: bool = False,
    ) -> None:
        self.uri = uri
        self.user = user
        self.password = password
        self._driver = None
        self.mode = "memory"
        self.connection_error: str | None = None

        # In-memory store keyed by (label, unique_key)
        self._nodes: dict[tuple[str, str], dict[str, Any]] = {}
        # Edges keyed by (src_label, src_key, rel_type, dst_label, dst_key)
        self._edges: dict[tuple[str, str, str, str, str], dict[str, Any]] = {}

        if not force_memory:
            self._try_connect()

    def _try_connect(self) -> None:
        try:
            driver = GraphDatabase.driver(
                self.uri,
                auth=(self.user, self.password),
                connection_timeout=4.0,
            )
            driver.verify_connectivity()
            self._driver = driver
            self.mode = "neo4j"
            self.connection_error = None
            self.ensure_constraints()
        except Exception as exc:
            self._driver = None
            self.mode = "memory"
            self.connection_error = str(exc)

    def reconnect(self, uri: str, user: str, password: str) -> bool:
        """Attempt to connect (or reconnect) to Neo4j with new credentials."""
        self.close()
        self.uri = uri
        self.user = user
        self.password = password
        self._try_connect()
        return self.mode == "neo4j"

    def close(self) -> None:
        if self._driver is not None:
            try:
                self._driver.close()
            except Exception:
                pass
            self._driver = None

    def ensure_constraints(self) -> None:
        if self._driver is None:
            return
        queries = [
            "CREATE CONSTRAINT IF NOT EXISTS FOR (s:Stakeholder) REQUIRE s.name IS UNIQUE",
            "CREATE CONSTRAINT IF NOT EXISTS FOR (sub:Subsystem) REQUIRE sub.name IS UNIQUE",
            "CREATE CONSTRAINT IF NOT EXISTS FOR (r:Requirement) REQUIRE r.id IS UNIQUE",
            "CREATE CONSTRAINT IF NOT EXISTS FOR (src:Source) REQUIRE src.title IS UNIQUE",
            "CREATE CONSTRAINT IF NOT EXISTS FOR (c:Chunk) REQUIRE c.id IS UNIQUE",
        ]
        with self._driver.session() as session:
            for q in queries:
                try:
                    session.run(q)
                except Exception:
                    pass

    def clear_all(self) -> None:
        if self._driver is not None:
            with self._driver.session() as session:
                session.run("MATCH (n) DETACH DELETE n")
        self._nodes.clear()
        self._edges.clear()

    # ------------------------------------------------------------------
    # Node MERGE operations (4 Node Types)
    # ------------------------------------------------------------------
    def merge_stakeholder(self, name: str, role: str) -> None:
        if self._driver is not None:
            with self._driver.session() as session:
                session.run(
                    "MERGE (s:Stakeholder {name: $name}) "
                    "SET s.role = coalesce($role, s.role)",
                    name=name,
                    role=role,
                )
        self._nodes[("Stakeholder", name)] = {
            "key": f"Stakeholder:{name}",
            "label": "Stakeholder",
            "name": name,
            "role": role,
        }

    def merge_subsystem(self, name: str, domain: str) -> None:
        if self._driver is not None:
            with self._driver.session() as session:
                session.run(
                    "MERGE (sub:Subsystem {name: $name}) "
                    "SET sub.domain = coalesce($domain, sub.domain)",
                    name=name,
                    domain=domain,
                )
        self._nodes[("Subsystem", name)] = {
            "key": f"Subsystem:{name}",
            "label": "Subsystem",
            "name": name,
            "domain": domain,
        }

    def merge_requirement(
        self,
        req_id: str,
        statement: str,
        metric: str = "",
        status: str = "Active",
    ) -> None:
        if self._driver is not None:
            with self._driver.session() as session:
                session.run(
                    "MERGE (r:Requirement {id: $id}) "
                    "SET r.statement = $statement, r.metric = $metric, r.status = $status",
                    id=req_id,
                    statement=statement,
                    metric=metric,
                    status=status,
                )
        self._nodes[("Requirement", req_id)] = {
            "key": f"Requirement:{req_id}",
            "label": "Requirement",
            "id": req_id,
            "statement": statement,
            "metric": metric,
            "status": status,
        }

    def merge_source(self, title: str, source_type: str, date: str, content: str = "") -> None:
        if self._driver is not None:
            with self._driver.session() as session:
                session.run(
                    "MERGE (src:Source {title: $title}) "
                    "SET src.type = $type, src.date = $date, "
                    "src.content = CASE WHEN $content <> '' THEN $content ELSE coalesce(src.content, '') END",
                    title=title,
                    type=source_type,
                    date=date,
                    content=content,
                )
        existing_content = self._nodes.get(("Source", title), {}).get("content", "")
        self._nodes[("Source", title)] = {
            "key": f"Source:{title}",
            "label": "Source",
            "title": title,
            "type": source_type,
            "date": date,
            "content": content or existing_content,
        }

    def merge_chunk(
        self,
        chunk_id: str,
        source_title: str,
        index: int,
        text: str,
        embedding: list[float] | None = None,
    ) -> None:
        """Create/update a (:Chunk) node and link (:Chunk)-[:PART_OF]->(:Source)."""
        if self._driver is not None:
            with self._driver.session() as session:
                session.run(
                    "MERGE (c:Chunk {id: $id}) "
                    "SET c.source_title = $source_title, c.index = $index, c.text = $text, "
                    "c.embedding = CASE WHEN $embedding IS NOT NULL THEN $embedding ELSE c.embedding END "
                    "WITH c "
                    "MATCH (src:Source {title: $source_title}) "
                    "MERGE (c)-[:PART_OF]->(src)",
                    id=chunk_id,
                    source_title=source_title,
                    index=index,
                    text=text,
                    embedding=embedding,
                )
        self._nodes[("Chunk", chunk_id)] = {
            "key": f"Chunk:{chunk_id}",
            "label": "Chunk",
            "id": chunk_id,
            "source_title": source_title,
            "index": index,
            "text": text,
            "embedding": embedding,
        }
        self._edges[("Chunk", chunk_id, "PART_OF", "Source", source_title)] = {
            "source": f"Chunk:{chunk_id}",
            "target": f"Source:{source_title}",
            "type": "PART_OF",
            "props": {},
        }

    def link_supported_by(self, req_id: str, chunk_id: str) -> None:
        """Link (:Requirement)-[:SUPPORTED_BY]->(:Chunk) for source-level citations."""
        if self._driver is not None:
            with self._driver.session() as session:
                session.run(
                    "MATCH (r:Requirement {id: $req_id}), (c:Chunk {id: $chunk_id}) "
                    "MERGE (r)-[:SUPPORTED_BY]->(c)",
                    req_id=req_id,
                    chunk_id=chunk_id,
                )
        self._edges[("Requirement", req_id, "SUPPORTED_BY", "Chunk", chunk_id)] = {
            "source": f"Requirement:{req_id}",
            "target": f"Chunk:{chunk_id}",
            "type": "SUPPORTED_BY",
            "props": {},
        }

    # ------------------------------------------------------------------
    # Relationship MERGE operations (5 Relationship Types)
    # ------------------------------------------------------------------
    def link_belongs_to(self, stakeholder_name: str, subsystem_name: str) -> None:
        if self._driver is not None:
            with self._driver.session() as session:
                session.run(
                    "MATCH (s:Stakeholder {name: $s_name}), (sub:Subsystem {name: $sub_name}) "
                    "MERGE (s)-[:BELONGS_TO]->(sub)",
                    s_name=stakeholder_name,
                    sub_name=subsystem_name,
                )
        self._edges[("Stakeholder", stakeholder_name, "BELONGS_TO", "Subsystem", subsystem_name)] = {
            "source": f"Stakeholder:{stakeholder_name}",
            "target": f"Subsystem:{subsystem_name}",
            "type": "BELONGS_TO",
            "props": {},
        }

    def link_constrains(self, src_subsystem: str, dst_subsystem: str, reason: str = "") -> None:
        if self._driver is not None:
            with self._driver.session() as session:
                session.run(
                    "MATCH (a:Subsystem {name: $a}), (b:Subsystem {name: $b}) "
                    "MERGE (a)-[r:CONSTRAINS]->(b) SET r.reason = $reason",
                    a=src_subsystem,
                    b=dst_subsystem,
                    reason=reason,
                )
        self._edges[("Subsystem", src_subsystem, "CONSTRAINS", "Subsystem", dst_subsystem)] = {
            "source": f"Subsystem:{src_subsystem}",
            "target": f"Subsystem:{dst_subsystem}",
            "type": "CONSTRAINS",
            "props": {"reason": reason} if reason else {},
        }

    def link_requested(self, stakeholder_name: str, req_id: str) -> None:
        if self._driver is not None:
            with self._driver.session() as session:
                session.run(
                    "MATCH (s:Stakeholder {name: $s_name}), (r:Requirement {id: $req_id}) "
                    "MERGE (s)-[:REQUESTED]->(r)",
                    s_name=stakeholder_name,
                    req_id=req_id,
                )
        self._edges[("Stakeholder", stakeholder_name, "REQUESTED", "Requirement", req_id)] = {
            "source": f"Stakeholder:{stakeholder_name}",
            "target": f"Requirement:{req_id}",
            "type": "REQUESTED",
            "props": {},
        }

    def link_extracted_from(self, req_id: str, source_title: str) -> None:
        if self._driver is not None:
            with self._driver.session() as session:
                session.run(
                    "MATCH (r:Requirement {id: $req_id}), (src:Source {title: $title}) "
                    "MERGE (r)-[:EXTRACTED_FROM]->(src)",
                    req_id=req_id,
                    title=source_title,
                )
        self._edges[("Requirement", req_id, "EXTRACTED_FROM", "Source", source_title)] = {
            "source": f"Requirement:{req_id}",
            "target": f"Source:{source_title}",
            "type": "EXTRACTED_FROM",
            "props": {},
        }

    def link_conflicts_with(self, req_id_a: str, req_id_b: str, reason: str = "") -> None:
        if req_id_a == req_id_b:
            return
        if self._driver is not None:
            with self._driver.session() as session:
                session.run(
                    "MATCH (a:Requirement {id: $a}), (b:Requirement {id: $b}) "
                    "MERGE (a)-[c:CONFLICTS_WITH]->(b) "
                    "SET c.reason = $reason, a.status = 'Conflict', b.status = 'Conflict'",
                    a=req_id_a,
                    b=req_id_b,
                    reason=reason,
                )
        self._edges[("Requirement", req_id_a, "CONFLICTS_WITH", "Requirement", req_id_b)] = {
            "source": f"Requirement:{req_id_a}",
            "target": f"Requirement:{req_id_b}",
            "type": "CONFLICTS_WITH",
            "props": {"reason": reason} if reason else {},
        }
        if ("Requirement", req_id_a) in self._nodes:
            self._nodes[("Requirement", req_id_a)]["status"] = "Conflict"
        if ("Requirement", req_id_b) in self._nodes:
            self._nodes[("Requirement", req_id_b)]["status"] = "Conflict"

    def resolve_conflict(self, req_id_a: str, req_id_b: str) -> None:
        """Remove a CONFLICTS_WITH edge and restore Active status if no conflicts remain."""
        if self._driver is not None:
            with self._driver.session() as session:
                session.run(
                    "MATCH (a:Requirement {id: $a})-[c:CONFLICTS_WITH]-(b:Requirement {id: $b}) "
                    "DELETE c",
                    a=req_id_a,
                    b=req_id_b,
                )
                for rid in (req_id_a, req_id_b):
                    session.run(
                        "MATCH (r:Requirement {id: $id}) "
                        "WHERE NOT (r)-[:CONFLICTS_WITH]-() "
                        "SET r.status = 'Active'",
                        id=rid,
                    )

        for key in (
            ("Requirement", req_id_a, "CONFLICTS_WITH", "Requirement", req_id_b),
            ("Requirement", req_id_b, "CONFLICTS_WITH", "Requirement", req_id_a),
        ):
            self._edges.pop(key, None)

        remaining = self.get_conflicts()
        still_conflicted = {c["from_id"] for c in remaining} | {c["to_id"] for c in remaining}
        for rid in (req_id_a, req_id_b):
            if ("Requirement", rid) in self._nodes and rid not in still_conflicted:
                self._nodes[("Requirement", rid)]["status"] = "Active"

    def delete_requirement(self, req_id: str) -> bool:
        """Delete a Requirement node and its relationships, updating neighbor conflict statuses."""
        existed = ("Requirement", req_id) in self._nodes
        if self._driver is not None:
            with self._driver.session() as session:
                res = session.run(
                    "MATCH (r:Requirement {id: $id}) "
                    "WITH r, count(r) AS cnt "
                    "DETACH DELETE r "
                    "RETURN cnt",
                    id=req_id,
                )
                rec = res.single()
                if rec and rec["cnt"] > 0:
                    existed = True
                session.run(
                    "MATCH (r:Requirement) "
                    "WHERE NOT (r)-[:CONFLICTS_WITH]-() "
                    "SET r.status = 'Active'"
                )

        r_key = f"Requirement:{req_id}"
        self._nodes.pop(("Requirement", req_id), None)
        self._edges = {
            k: v
            for k, v in self._edges.items()
            if v["source"] != r_key and v["target"] != r_key
        }
        remaining = self.get_conflicts()
        still_conflicted = {c["from_id"] for c in remaining} | {c["to_id"] for c in remaining}
        for (lbl, nid), node in self._nodes.items():
            if lbl == "Requirement" and nid not in still_conflicted:
                node["status"] = "Active"
        return existed

    def clear_conflicts_for(self, req_id: str) -> None:
        """Remove all CONFLICTS_WITH edges attached to req_id and refresh statuses."""
        if self._driver is not None:
            with self._driver.session() as session:
                session.run(
                    "MATCH (r:Requirement {id: $id})-[c:CONFLICTS_WITH]-() DELETE c",
                    id=req_id,
                )
                session.run(
                    "MATCH (r:Requirement) "
                    "WHERE NOT (r)-[:CONFLICTS_WITH]-() "
                    "SET r.status = 'Active'"
                )

        r_key = f"Requirement:{req_id}"
        self._edges = {
            k: v
            for k, v in self._edges.items()
            if not (v["type"] == "CONFLICTS_WITH" and (v["source"] == r_key or v["target"] == r_key))
        }
        remaining = self.get_conflicts()
        still_conflicted = {c["from_id"] for c in remaining} | {c["to_id"] for c in remaining}
        for (lbl, nid), node in self._nodes.items():
            if lbl == "Requirement" and nid not in still_conflicted:
                node["status"] = "Active"

    # ------------------------------------------------------------------
    # Query & Inspection helpers
    # ------------------------------------------------------------------
    @staticmethod
    def _node_key(labels: list[str], props: dict[str, Any]) -> tuple[str, str]:
        label = labels[0] if labels else "Node"
        if label in ("Requirement", "Chunk"):
            return label, str(props.get("id", ""))
        if label == "Source":
            return label, str(props.get("title", ""))
        return label, str(props.get("name", ""))

    def get_snapshot(self) -> GraphSnapshot:
        """Return all nodes and edges in normalized form."""
        if self._driver is not None:
            nodes: list[dict[str, Any]] = []
            edges: list[dict[str, Any]] = []
            with self._driver.session() as session:
                res_n = session.run("MATCH (n) RETURN labels(n) AS labels, properties(n) AS props")
                for rec in res_n:
                    labels = rec["labels"]
                    props = dict(rec["props"])
                    lbl, uid = self._node_key(labels, props)
                    nodes.append({"key": f"{lbl}:{uid}", "label": lbl, **props})

                res_e = session.run(
                    "MATCH (a)-[r]->(b) "
                    "RETURN labels(a) AS la, properties(a) AS pa, type(r) AS rtype, "
                    "properties(r) AS rprops, labels(b) AS lb, properties(b) AS pb"
                )
                for rec in res_e:
                    la, ua = self._node_key(rec["la"], dict(rec["pa"]))
                    lb, ub = self._node_key(rec["lb"], dict(rec["pb"]))
                    edges.append(
                        {
                            "source": f"{la}:{ua}",
                            "target": f"{lb}:{ub}",
                            "type": rec["rtype"],
                            "props": dict(rec["rprops"] or {}),
                        }
                    )
            return GraphSnapshot(nodes=nodes, edges=edges, mode="neo4j")

        return GraphSnapshot(
            nodes=list(self._nodes.values()),
            edges=list(self._edges.values()),
            mode="memory",
        )

    def get_requirements(self) -> list[dict[str, Any]]:
        snap = self.get_snapshot()
        return [n for n in snap.nodes if n.get("label") == "Requirement"]

    def get_chunks(self, source_title: str | None = None) -> list[dict[str, Any]]:
        """Return Chunk nodes, optionally filtered by source document title."""
        snap = self.get_snapshot()
        chunks = [n for n in snap.nodes if n.get("label") == "Chunk"]
        if source_title is not None:
            chunks = [c for c in chunks if c.get("source_title") == source_title]
        return sorted(chunks, key=lambda c: (str(c.get("source_title", "")), int(c.get("index", 0))))

    def get_conflicts(self) -> list[dict[str, Any]]:
        snap = self.get_snapshot()
        node_map = {n["key"]: n for n in snap.nodes}
        conflicts: list[dict[str, Any]] = []
        for e in snap.edges:
            if e["type"] == "CONFLICTS_WITH":
                src = node_map.get(e["source"], {})
                dst = node_map.get(e["target"], {})
                conflicts.append(
                    {
                        "from_id": src.get("id", e["source"]),
                        "from_statement": src.get("statement", ""),
                        "to_id": dst.get("id", e["target"]),
                        "to_statement": dst.get("statement", ""),
                        "reason": e.get("props", {}).get("reason", ""),
                    }
                )
        return conflicts

    def get_requirement_context(self, req_id: str) -> dict[str, Any]:
        """Return stakeholder, subsystem, source, and conflicts for a requirement."""
        snap = self.get_snapshot()
        node_map = {n["key"]: n for n in snap.nodes}
        r_key = f"Requirement:{req_id}"
        req = node_map.get(r_key, {})
        stakeholders = []
        subsystems = []
        sources = []
        conflicts = []

        for e in snap.edges:
            if e["type"] == "REQUESTED" and e["target"] == r_key:
                st = node_map.get(e["source"], {})
                if st:
                    stakeholders.append(st)
                    for e2 in snap.edges:
                        if e2["type"] == "BELONGS_TO" and e2["source"] == e["source"]:
                            sub = node_map.get(e2["target"], {})
                            if sub and sub not in subsystems:
                                subsystems.append(sub)
            elif e["type"] == "EXTRACTED_FROM" and e["source"] == r_key:
                src = node_map.get(e["target"], {})
                if src:
                    sources.append(src)
            elif e["type"] == "CONFLICTS_WITH" and (e["source"] == r_key or e["target"] == r_key):
                other_key = e["target"] if e["source"] == r_key else e["source"]
                other = node_map.get(other_key, {})
                conflicts.append(
                    {
                        "other_id": other.get("id", other_key),
                        "other_statement": other.get("statement", ""),
                        "reason": e.get("props", {}).get("reason", ""),
                    }
                )

        return {
            "requirement": req,
            "stakeholders": stakeholders,
            "subsystems": subsystems,
            "sources": sources,
            "conflicts": conflicts,
        }

    def run_cypher(self, query: str, params: dict[str, Any] | None = None) -> list[dict[str, Any]]:
        """Execute a read/write Cypher query when connected to Neo4j."""
        if self._driver is None:
            return [{"info": "In-memory fallback mode active; Cypher execution requires Neo4j."}]
        with self._driver.session() as session:
            res = session.run(query, **(params or {}))
            return [dict(r) for r in res]
