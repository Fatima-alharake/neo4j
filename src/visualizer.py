"""Interactive PyVis graph visualizer with RED conflict highlighting."""

from __future__ import annotations

from pyvis.network import Network

from src.graph_store import GraphSnapshot

NODE_COLORS = {
    "Stakeholder": {"background": "#2563EB", "border": "#1D4ED8"},
    "Subsystem": {"background": "#7C3AED", "border": "#5B21B6"},
    "Source": {"background": "#D97706", "border": "#B45309"},
    "Requirement_OK": {"background": "#059669", "border": "#047857"},
    "Requirement_CONFLICT": {"background": "#DC2626", "border": "#991B1B"},
}

EDGE_COLORS = {
    "CONFLICTS_WITH": "#EF4444",
    "CONSTRAINS": "#A78BFA",
    "REQUESTED": "#60A5FA",
    "BELONGS_TO": "#94A3B8",
    "EXTRACTED_FROM": "#FBBF24",
}


def build_graph_html(snapshot: GraphSnapshot, height: str = "620px") -> str:
    """Render GraphSnapshot into an interactive PyVis HTML string."""
    net = Network(
        height=height,
        width="100%",
        directed=True,
        bgcolor="#0F172A",
        font_color="#F8FAFC",
        cdn_resources="in_line",
    )
    net.barnes_hut(
        gravity=-4500,
        central_gravity=0.3,
        spring_length=160,
        spring_strength=0.04,
        damping=0.09,
    )

    # Identify all requirement keys involved in any CONFLICTS_WITH edge
    conflicting_keys: set[str] = set()
    for edge in snapshot.edges:
        if edge.get("type") == "CONFLICTS_WITH":
            conflicting_keys.add(edge["source"])
            conflicting_keys.add(edge["target"])

    for node in snapshot.nodes:
        key = node["key"]
        label_type = node.get("label", "Node")

        if label_type == "Requirement":
            is_conflict = key in conflicting_keys or node.get("status") == "Conflict"
            palette = NODE_COLORS["Requirement_CONFLICT" if is_conflict else "Requirement_OK"]
            short_id = node.get("id", key)
            stmt = node.get("statement", "")
            metric = node.get("metric", "")
            display_label = f"{short_id}\n{'[CONFLICT]' if is_conflict else ''}".strip()
            title = (
                f"<b>Requirement: {short_id}</b><br>"
                f"Status: {'CONFLICT' if is_conflict else node.get('status', 'Active')}<br>"
                f"Metric: {metric or 'N/A'}<br>"
                f"Statement: {stmt}"
            )
            shape = "box"
            size = 26 if is_conflict else 22
        elif label_type == "Stakeholder":
            palette = NODE_COLORS["Stakeholder"]
            display_label = node.get("name", key)
            title = f"<b>Stakeholder: {display_label}</b><br>Role: {node.get('role', '')}"
            shape = "dot"
            size = 20
        elif label_type == "Subsystem":
            palette = NODE_COLORS["Subsystem"]
            display_label = node.get("name", key)
            title = f"<b>Subsystem: {display_label}</b><br>Domain: {node.get('domain', '')}"
            shape = "diamond"
            size = 24
        else:  # Source
            palette = NODE_COLORS["Source"]
            display_label = node.get("title", key)
            title = (
                f"<b>Source: {display_label}</b><br>"
                f"Type: {node.get('type', '')}<br>"
                f"Date: {node.get('date', '')}"
            )
            shape = "triangle"
            size = 18

        net.add_node(
            key,
            label=display_label,
            title=title,
            shape=shape,
            size=size,
            color=palette,
            borderWidth=3 if key in conflicting_keys else 1.5,
            font={"color": "#F8FAFC", "size": 12, "face": "Inter, Arial, sans-serif"},
        )

    for edge in snapshot.edges:
        rtype = edge.get("type", "RELATED")
        is_conflict = rtype == "CONFLICTS_WITH"
        color = EDGE_COLORS.get(rtype, "#64748B")
        reason = edge.get("props", {}).get("reason", "")
        tooltip = f"{rtype}" + (f": {reason}" if reason else "")
        net.add_edge(
            edge["source"],
            edge["target"],
            label=rtype,
            title=tooltip,
            color=color,
            width=4.0 if is_conflict else 1.5,
            dashes=False if is_conflict else (rtype == "CONSTRAINS"),
            font={"color": "#FCA5A5" if is_conflict else "#94A3B8", "size": 10, "align": "middle"},
            arrows="to",
        )

    return net.generate_html()
