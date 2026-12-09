"""Interactive light-mode vis-network graph visualizer with pan/zoom and node inspector."""

from __future__ import annotations

import json
from typing import Any

from pyvis.network import Network

from src.graph_store import GraphSnapshot

NODE_COLORS = {
    "Stakeholder": {"background": "#A7F3D0", "border": "#059669"},
    "Subsystem": {"background": "#111827", "border": "#111827"},
    "Source": {"background": "#FDE68A", "border": "#D97706"},
    "Requirement_OK": {"background": "#BAE6FD", "border": "#0284C7"},
    "Requirement_CONFLICT": {"background": "#FECACA", "border": "#DC2626"},
}

EDGE_COLORS = {
    "CONFLICTS_WITH": "#DC2626",
    "CONSTRAINS": "#6366F1",
    "REQUESTED": "#94A3B8",
    "BELONGS_TO": "#CBD5E1",
    "EXTRACTED_FROM": "#D97706",
}


def build_graph_html(
    snapshot: GraphSnapshot,
    height: str = "600px",
    focus_subsystem: str | None = None,
) -> str:
    """Render GraphSnapshot into a clean light-mode interactive graph with click-to-inspect."""
    net = Network(
        height=height,
        width="100%",
        directed=True,
        bgcolor="#FFFFFF",
        font_color="#111827",
        cdn_resources="in_line",
    )

    net.set_options(
        json.dumps(
            {
                "physics": {
                    "enabled": True,
                    "stabilization": {"enabled": True, "iterations": 150},
                    "barnesHut": {
                        "gravitationalConstant": -5000,
                        "centralGravity": 0.28,
                        "springLength": 165,
                        "springConstant": 0.04,
                        "damping": 0.12,
                    },
                },
                "interaction": {
                    "dragView": True,
                    "dragNodes": True,
                    "zoomView": True,
                    "hover": True,
                    "selectable": True,
                    "navigationButtons": False,
                    "keyboard": {"enabled": True, "bindToWindow": False},
                    "zoomSpeed": 1.0,
                },
            }
        )
    )

    conflicting_keys: set[str] = set()
    for edge in snapshot.edges:
        if edge.get("type") == "CONFLICTS_WITH":
            conflicting_keys.add(edge["source"])
            conflicting_keys.add(edge["target"])

    for node in snapshot.nodes:
        key = node["key"]
        label_type = node.get("label", "Node")
        font_color = "#111827"

        if label_type == "Requirement":
            is_conflict = key in conflicting_keys or node.get("status") == "Conflict"
            palette = NODE_COLORS["Requirement_CONFLICT" if is_conflict else "Requirement_OK"]
            short_id = node.get("id", key)
            stmt = node.get("statement", "")
            metric = node.get("metric", "")
            display_label = f"{short_id}"
            title = (
                f"<b>{short_id}</b> ({'CONFLICT' if is_conflict else 'Active'})<br>"
                f"Metric: {metric or 'N/A'}<br>{stmt}"
            )
            shape = "dot"
            size = 20 if is_conflict else 16
        elif label_type == "Stakeholder":
            palette = NODE_COLORS["Stakeholder"]
            display_label = node.get("name", key)
            title = f"<b>Stakeholder: {display_label}</b><br>{node.get('role', '')}"
            shape = "dot"
            size = 15
        elif label_type == "Subsystem":
            palette = NODE_COLORS["Subsystem"]
            display_label = node.get("name", key)
            title = f"<b>Subsystem: {display_label}</b><br>{node.get('domain', '')}"
            shape = "dot"
            size = 22
        else:  # Source
            palette = NODE_COLORS["Source"]
            display_label = node.get("title", key)
            title = f"<b>Source: {display_label}</b><br>{node.get('type', '')} · {node.get('date', '')}"
            shape = "dot"
            size = 14

        is_dimmed = (
            focus_subsystem
            and focus_subsystem != "All"
            and label_type == "Subsystem"
            and node.get("name") != focus_subsystem
        )

        net.add_node(
            key,
            label=display_label,
            title=title,
            shape=shape,
            size=size,
            color=palette,
            borderWidth=3 if key in conflicting_keys else 2,
            opacity=0.35 if is_dimmed else 1.0,
            font={"color": font_color, "size": 12, "face": "Inter, system-ui, sans-serif"},
        )

    for edge in snapshot.edges:
        rtype = edge.get("type", "RELATED")
        is_conflict = rtype == "CONFLICTS_WITH"
        color = EDGE_COLORS.get(rtype, "#CBD5E1")
        reason = edge.get("props", {}).get("reason", "")
        tooltip = f"{rtype}" + (f": {reason}" if reason else "")
        net.add_edge(
            edge["source"],
            edge["target"],
            label=rtype if is_conflict else "",
            title=tooltip,
            color=color,
            width=3.5 if is_conflict else 1.3,
            dashes=False if is_conflict else (rtype == "CONSTRAINS"),
            font={"color": "#DC2626", "size": 10, "align": "middle"},
            arrows="to",
        )

    raw_html = net.generate_html()
    nodes_map: dict[str, dict[str, Any]] = {n["key"]: n for n in snapshot.nodes}
    payload_json = json.dumps({"nodes": nodes_map, "edges": snapshot.edges}).replace("</", "<\\/")

    layout_injection = f"""
<style>
  * {{ box-sizing: border-box; }}
  html, body {{
    margin: 0;
    padding: 0;
    height: 100%;
    overflow: hidden;
    background: #FFFFFF;
    color: #111827;
    font-family: Inter, system-ui, -apple-system, sans-serif;
  }}
  .card {{
    border: none !important;
    background: transparent !important;
    margin: 0 !important;
    padding: 0 !important;
  }}
  .hc-wrap {{
    position: relative;
    width: 100%;
    height: {height};
    background-color: #FFFFFF;
    background-image: radial-gradient(#E5E7EB 1px, transparent 1px);
    background-size: 18px 18px;
    border-radius: 12px;
    overflow: hidden;
    cursor: grab;
  }}
  .hc-wrap:active {{ cursor: grabbing; }}
  #mynetwork {{
    width: 100% !important;
    height: 100% !important;
    border: none !important;
    background: transparent !important;
  }}
  .hc-top-pills {{
    position: absolute;
    top: 12px;
    left: 12px;
    z-index: 20;
    display: flex;
    gap: 6px;
  }}
  .hc-pill {{
    background: #FFFFFF;
    color: #374151;
    border: 1px solid #E5E7EB;
    border-radius: 999px;
    padding: 5px 12px;
    cursor: pointer;
    font-size: 12px;
    font-weight: 500;
    box-shadow: 0 1px 2px rgba(0,0,0,0.04);
  }}
  .hc-pill:hover {{ background: #F3F4F6; }}
  .hc-pill-dark {{
    background: #111827;
    color: #FFFFFF;
    border-color: #111827;
  }}
  .hc-pill-dark:hover {{ background: #1F2937; }}
  .hc-legend {{
    position: absolute;
    bottom: 12px;
    left: 12px;
    z-index: 20;
    display: flex;
    gap: 12px;
    background: rgba(255, 255, 255, 0.94);
    border: 1px solid #E5E7EB;
    padding: 6px 12px;
    border-radius: 999px;
    font-size: 11px;
    color: #374151;
    pointer-events: none;
  }}
  .hc-drawer {{
    display: none;
    position: absolute;
    bottom: 12px;
    right: 12px;
    width: 340px;
    max-height: 300px;
    overflow-y: auto;
    z-index: 30;
    background: #FFFFFF;
    border: 1px solid #E5E7EB;
    border-radius: 12px;
    padding: 12px 14px;
    box-shadow: 0 10px 25px rgba(17, 24, 39, 0.12);
    font-size: 12.5px;
    line-height: 1.45;
  }}
  .hc-drawer-close {{
    float: right;
    cursor: pointer;
    border: none;
    background: #F3F4F6;
    border-radius: 999px;
    width: 22px;
    height: 22px;
    font-size: 12px;
    color: #374151;
  }}
  .hc-chip {{
    display: inline-block;
    background: #F3F4F6;
    border: 1px solid #E5E7EB;
    color: #1F2937;
    border-radius: 6px;
    padding: 2px 8px;
    margin: 3px 4px 0 0;
    cursor: pointer;
    font-size: 11.5px;
  }}
  .hc-chip-red {{
    background: #FEF2F2;
    border-color: #FCA5A5;
    color: #B91C1C;
  }}
  .hc-doc-box {{
    margin-top: 8px;
    background: #F9FAFB;
    border: 1px solid #E5E7EB;
    border-radius: 8px;
    padding: 8px 10px;
    white-space: pre-wrap;
    font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
    font-size: 11px;
    color: #1F2937;
    max-height: 130px;
    overflow-y: auto;
  }}
</style>
<div class="hc-wrap" id="hc-wrap">
  <div class="hc-top-pills">
    <button class="hc-pill hc-pill-dark" onclick="hcFit()">Overview</button>
    <button class="hc-pill" onclick="hcZoom(1.25)">Zoom +</button>
    <button class="hc-pill" onclick="hcZoom(0.8)">Zoom −</button>
    <button class="hc-pill" id="hc-phys-btn" onclick="hcTogglePhysics()">Freeze</button>
  </div>
  <div class="hc-legend">
    <span><b style="color:#DC2626;">●</b> Conflict</span>
    <span><b style="color:#0284C7;">●</b> Requirement</span>
    <span><b style="color:#059669;">●</b> Stakeholder</span>
    <span><b style="color:#111827;">●</b> Subsystem</span>
    <span><b style="color:#D97706;">●</b> Source</span>
  </div>
  <div id="hc-drawer" class="hc-drawer"></div>
</div>
<script>
  const HC_DATA = {payload_json};
  let hcPhysicsOn = true;

  function hcZoom(factor) {{
    if (typeof network === 'undefined') return;
    network.moveTo({{ scale: network.getScale() * factor, animation: {{ duration: 200 }} }});
  }}

  function hcFit() {{
    if (typeof network === 'undefined') return;
    network.fit({{ animation: {{ duration: 280 }} }});
  }}

  function hcTogglePhysics() {{
    if (typeof network === 'undefined') return;
    hcPhysicsOn = !hcPhysicsOn;
    network.setOptions({{ physics: {{ enabled: hcPhysicsOn }} }});
    document.getElementById('hc-phys-btn').textContent = hcPhysicsOn ? 'Freeze' : 'Unfreeze';
  }}

  function hcJump(nodeKey) {{
    if (typeof network === 'undefined') return;
    network.selectNodes([nodeKey]);
    network.focus(nodeKey, {{ scale: 1.25, animation: {{ duration: 300 }} }});
    hcShowDrawer(nodeKey);
  }}

  function hcCloseDrawer() {{
    document.getElementById('hc-drawer').style.display = 'none';
  }}

  function hcEscape(str) {{
    return String(str || '').replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
  }}

  function hcShowDrawer(nodeKey) {{
    const box = document.getElementById('hc-drawer');
    const node = HC_DATA.nodes[nodeKey];
    if (!node) return;
    const label = node.label || 'Node';
    const related = HC_DATA.edges.filter(e => e.source === nodeKey || e.target === nodeKey);

    let html = `<button class="hc-drawer-close" onclick="hcCloseDrawer()">✕</button>`;
    if (label === 'Source') {{
      html += `<div style="font-size:11px; color:#D97706; font-weight:600;">SOURCE · ${{hcEscape(node.type)}}</div>`;
      html += `<div style="font-weight:700; font-size:14px; margin-bottom:4px;">${{hcEscape(node.title)}}</div>`;
      const extracted = related.filter(e => e.type === 'EXTRACTED_FROM').map(e => e.source);
      if (extracted.length) {{
        html += `<div>` + extracted.map(k => `<span class="hc-chip" onclick="hcJump('${{k}}')">${{hcEscape(HC_DATA.nodes[k]?.id || k)}}</span>`).join('') + `</div>`;
      }}
      html += `<div class="hc-doc-box">${{hcEscape(node.content || '(No text stored)')}}</div>`;
    }} else if (label === 'Requirement') {{
      const conflicts = related.filter(e => e.type === 'CONFLICTS_WITH');
      const isConflict = conflicts.length > 0 || node.status === 'Conflict';
      html += `<div style="font-size:11px; font-weight:600; color:${{isConflict ? '#DC2626' : '#0284C7'}};">${{isConflict ? 'CONFLICT DETECTED' : 'REQUIREMENT'}}</div>`;
      html += `<div style="font-weight:700; font-size:14px;">${{hcEscape(node.id)}}</div>`;
      html += `<div style="margin:4px 0;">${{hcEscape(node.statement)}}</div>`;
      const sources = related.filter(e => e.type === 'EXTRACTED_FROM').map(e => e.target);
      sources.forEach(k => {{
        html += `<span class="hc-chip" onclick="hcJump('${{k}}')">📄 ${{hcEscape(HC_DATA.nodes[k]?.title || k)}}</span>`;
      }});
      conflicts.forEach(c => {{
        const other = c.source === nodeKey ? c.target : c.source;
        const otherId = HC_DATA.nodes[other]?.id || other;
        html += `<span class="hc-chip hc-chip-red" onclick="hcJump('${{other}}')">⚡ ${{hcEscape(otherId)}}</span>`;
      }});
      if (sources.length && HC_DATA.nodes[sources[0]]?.content) {{
        html += `<div class="hc-doc-box">${{hcEscape(HC_DATA.nodes[sources[0]].content)}}</div>`;
      }}
    }} else if (label === 'Stakeholder') {{
      html += `<div style="font-size:11px; color:#059669; font-weight:600;">STAKEHOLDER</div>`;
      html += `<div style="font-weight:700; font-size:14px;">${{hcEscape(node.name)}}</div>`;
      html += `<div style="color:#6B7280;">${{hcEscape(node.role)}}</div>`;
      const reqs = related.filter(e => e.type === 'REQUESTED').map(e => e.target);
      if (reqs.length) {{
        html += `<div style="margin-top:6px;">` + reqs.map(k => `<span class="hc-chip" onclick="hcJump('${{k}}')">${{hcEscape(HC_DATA.nodes[k]?.id || k)}}</span>`).join('') + `</div>`;
      }}
    }} else {{
      html += `<div style="font-size:11px; color:#111827; font-weight:600;">SUBSYSTEM</div>`;
      html += `<div style="font-weight:700; font-size:14px;">${{hcEscape(node.name)}}</div>`;
      html += `<div style="color:#6B7280;">${{hcEscape(node.domain)}}</div>`;
    }}

    box.innerHTML = html;
    box.style.display = 'block';
  }}

  window.addEventListener('load', function() {{
    const wrap = document.getElementById('hc-wrap');
    const netDiv = document.getElementById('mynetwork');
    if (wrap && netDiv) {{
      wrap.appendChild(netDiv);
      document.querySelectorAll('.card').forEach(c => {{
        if (!c.contains(wrap)) c.remove();
      }});
    }}
    if (typeof network !== 'undefined') {{
      network.once('stabilizationIterationsDone', function() {{
        network.fit({{ animation: false }});
      }});
      network.on('click', function(params) {{
        if (params.nodes && params.nodes.length > 0) {{
          hcShowDrawer(params.nodes[0]);
        }}
      }});
    }}
  }});
</script>
"""
    return raw_html.replace("</body>", layout_injection + "\n</body>")
