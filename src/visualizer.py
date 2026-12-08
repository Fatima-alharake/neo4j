"""Interactive PyVis graph visualizer with zoom controls and click-to-inspect document viewer."""

from __future__ import annotations

import json
from typing import Any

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


def build_graph_html(snapshot: GraphSnapshot, height: str = "500px") -> str:
    """Render GraphSnapshot into an interactive PyVis HTML string with zoom & node-click inspector."""
    net = Network(
        height=height,
        width="100%",
        directed=True,
        bgcolor="#0F172A",
        font_color="#F8FAFC",
        cdn_resources="in_line",
    )

    net.set_options(
        json.dumps(
            {
                "physics": {
                    "enabled": True,
                    "barnesHut": {
                        "gravitationalConstant": -4500,
                        "centralGravity": 0.3,
                        "springLength": 160,
                        "springConstant": 0.04,
                        "damping": 0.09,
                    },
                },
                "interaction": {
                    "zoomView": True,
                    "dragView": True,
                    "dragNodes": True,
                    "hover": True,
                    "navigationButtons": True,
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

    raw_html = net.generate_html()

    # Build lookup data for the interactive Node & Email/Document Inspector
    nodes_map: dict[str, dict[str, Any]] = {n["key"]: n for n in snapshot.nodes}
    payload_json = json.dumps({"nodes": nodes_map, "edges": snapshot.edges}).replace("</", "<\\/")

    inspector_injection = f"""
<style>
  html, body {{
    margin: 0;
    padding: 0;
    background: #0F172A;
    color: #F8FAFC;
    font-family: Inter, system-ui, -apple-system, sans-serif;
  }}
  .hc-toolbar {{
    display: flex;
    align-items: center;
    justify-content: space-between;
    padding: 6px 10px;
    background: #1E293B;
    border-bottom: 1px solid #334155;
    font-size: 12px;
  }}
  .hc-btn {{
    background: #334155;
    color: #F8FAFC;
    border: 1px solid #475569;
    border-radius: 6px;
    padding: 4px 10px;
    cursor: pointer;
    font-size: 12px;
    margin-right: 4px;
  }}
  .hc-btn:hover {{ background: #475569; }}
  .hc-inspector {{
    background: #1E293B;
    border-top: 2px solid #334155;
    padding: 12px 14px;
    font-size: 13px;
    min-height: 150px;
    max-height: 220px;
    overflow-y: auto;
  }}
  .hc-badge {{
    display: inline-block;
    padding: 2px 8px;
    border-radius: 999px;
    font-size: 11px;
    font-weight: 600;
    margin-right: 8px;
  }}
  .hc-badge-conflict {{ background: #991B1B; color: #FECACA; }}
  .hc-badge-ok {{ background: #065F46; color: #A7F3D0; }}
  .hc-badge-source {{ background: #92400E; color: #FDE68A; }}
  .hc-badge-stakeholder {{ background: #1E40AF; color: #BFDBFE; }}
  .hc-badge-subsystem {{ background: #5B21B6; color: #DDD6FE; }}
  .hc-chip {{
    display: inline-block;
    background: #0F172A;
    border: 1px solid #475569;
    color: #93C5FD;
    border-radius: 6px;
    padding: 2px 8px;
    margin: 3px 4px 3px 0;
    cursor: pointer;
    font-size: 12px;
  }}
  .hc-chip-red {{
    border-color: #EF4444;
    color: #FCA5A5;
  }}
  .hc-chip:hover {{ background: #334155; }}
  .hc-doc-box {{
    margin-top: 8px;
    background: #0F172A;
    border: 1px solid #334155;
    border-radius: 6px;
    padding: 8px 10px;
    white-space: pre-wrap;
    font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
    font-size: 12px;
    color: #E2E8F0;
    max-height: 120px;
    overflow-y: auto;
  }}
</style>
<div class="hc-toolbar">
  <div>
    <button class="hc-btn" onclick="hcZoom(1.25)">➕ Zoom In</button>
    <button class="hc-btn" onclick="hcZoom(0.8)">➖ Zoom Out</button>
    <button class="hc-btn" onclick="hcFit()">🎯 Fit Graph</button>
  </div>
  <span style="color:#94A3B8;">Scroll/pinch to zoom · Drag to pan · Click any node to open its Email / Spec / Conflicts</span>
</div>
<div id="hc-inspector" class="hc-inspector">
  <span style="color:#94A3B8;">👆 Click any node in the graph above to jump to its Email, Spec, Requirement details, or Red Conflicts.</span>
</div>
<script>
  const HC_DATA = {payload_json};

  function hcZoom(factor) {{
    if (typeof network === 'undefined') return;
    const scale = network.getScale();
    network.moveTo({{ scale: scale * factor, animation: {{ duration: 250 }} }});
  }}

  function hcFit() {{
    if (typeof network === 'undefined') return;
    network.fit({{ animation: {{ duration: 300 }} }});
  }}

  function hcJump(nodeKey) {{
    if (typeof network === 'undefined') return;
    network.selectNodes([nodeKey]);
    network.focus(nodeKey, {{ scale: 1.25, animation: {{ duration: 350 }} }});
    hcRenderInspector(nodeKey);
  }}

  function hcEscape(str) {{
    return String(str || '')
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;');
  }}

  function hcRenderInspector(nodeKey) {{
    const box = document.getElementById('hc-inspector');
    const node = HC_DATA.nodes[nodeKey];
    if (!node) return;

    const label = node.label || 'Node';
    const related = HC_DATA.edges.filter(e => e.source === nodeKey || e.target === nodeKey);

    let html = '';
    if (label === 'Source') {{
      html += `<span class="hc-badge hc-badge-source">SOURCE: ${{hcEscape(node.type)}}</span>`;
      html += `<b>${{hcEscape(node.title)}}</b> <span style="color:#94A3B8;">(${{hcEscape(node.date)}})</span>`;
      const extracted = related.filter(e => e.type === 'EXTRACTED_FROM').map(e => e.source);
      if (extracted.length) {{
        html += `<div style="margin-top:6px;">Extracted Requirements: ` +
          extracted.map(k => `<span class="hc-chip" onclick="hcJump('${{k}}')">${{hcEscape(HC_DATA.nodes[k]?.id || k)}}</span>`).join('') +
          `</div>`;
      }}
      html += `<div class="hc-doc-box">${{hcEscape(node.content || '(No raw text stored for this source)')}}</div>`;
    }} else if (label === 'Requirement') {{
      const conflicts = related.filter(e => e.type === 'CONFLICTS_WITH');
      const isConflict = conflicts.length > 0 || node.status === 'Conflict';
      html += `<span class="hc-badge ${{isConflict ? 'hc-badge-conflict' : 'hc-badge-ok'}}">${{isConflict ? 'CONFLICT' : 'ACTIVE'}}</span>`;
      html += `<b>${{hcEscape(node.id)}}</b>`;
      if (node.metric) html += ` <span style="color:#94A3B8;">[${{hcEscape(node.metric)}}]</span>`;
      html += `<div style="margin-top:4px;">${{hcEscape(node.statement)}}</div>`;

      const sources = related.filter(e => e.type === 'EXTRACTED_FROM').map(e => e.target);
      const stakeholders = related.filter(e => e.type === 'REQUESTED').map(e => e.source);

      if (stakeholders.length || sources.length) {{
        html += `<div style="margin-top:6px;">`;
        stakeholders.forEach(k => {{
          html += `<span class="hc-chip" onclick="hcJump('${{k}}')">👤 ${{hcEscape(HC_DATA.nodes[k]?.name || k)}}</span>`;
        }});
        sources.forEach(k => {{
          html += `<span class="hc-chip" onclick="hcJump('${{k}}')">📄 Open ${{hcEscape(HC_DATA.nodes[k]?.title || k)}}</span>`;
        }});
        html += `</div>`;
      }}

      if (conflicts.length) {{
        html += `<div style="margin-top:6px;"><b>🔴 Conflicts:</b> `;
        conflicts.forEach(c => {{
          const other = c.source === nodeKey ? c.target : c.source;
          const otherId = HC_DATA.nodes[other]?.id || other;
          const reason = c.props?.reason || '';
          html += `<span class="hc-chip hc-chip-red" onclick="hcJump('${{other}}')" title="${{hcEscape(reason)}}">⚡ ${{hcEscape(otherId)}}</span>`;
        }});
        html += `</div>`;
      }}

      if (sources.length && HC_DATA.nodes[sources[0]]?.content) {{
        html += `<div class="hc-doc-box"><b>Source (${{hcEscape(HC_DATA.nodes[sources[0]].title)}}):</b>\n${{hcEscape(HC_DATA.nodes[sources[0]].content)}}</div>`;
      }}
    }} else if (label === 'Stakeholder') {{
      html += `<span class="hc-badge hc-badge-stakeholder">STAKEHOLDER</span>`;
      html += `<b>${{hcEscape(node.name)}}</b> <span style="color:#94A3B8;">(${{hcEscape(node.role)}})</span>`;
      const reqs = related.filter(e => e.type === 'REQUESTED').map(e => e.target);
      if (reqs.length) {{
        html += `<div style="margin-top:6px;">Requested Requirements: ` +
          reqs.map(k => `<span class="hc-chip" onclick="hcJump('${{k}}')">${{hcEscape(HC_DATA.nodes[k]?.id || k)}}</span>`).join('') +
          `</div>`;
      }}
    }} else {{
      html += `<span class="hc-badge hc-badge-subsystem">SUBSYSTEM</span>`;
      html += `<b>${{hcEscape(node.name)}}</b> <span style="color:#94A3B8;">(${{hcEscape(node.domain)}})</span>`;
      const subs = related.filter(e => e.type === 'CONSTRAINS');
      if (subs.length) {{
        html += `<div style="margin-top:6px;">Constraints: ` +
          subs.map(e => {{
            const other = e.source === nodeKey ? e.target : e.source;
            return `<span class="hc-chip" onclick="hcJump('${{other}}')">${{hcEscape(HC_DATA.nodes[other]?.name || other)}}</span>`;
          }}).join('') +
          `</div>`;
      }}
    }}

    box.innerHTML = html;
  }}

  window.addEventListener('load', function() {{
    const toolbar = document.querySelector('.hc-toolbar');
    const netDiv = document.getElementById('mynetwork');
    if (toolbar && netDiv && netDiv.parentNode) {{
      netDiv.parentNode.insertBefore(toolbar, netDiv);
    }}
    if (typeof network !== 'undefined') {{
      network.on('click', function(params) {{
        if (params.nodes && params.nodes.length > 0) {{
          hcRenderInspector(params.nodes[0]);
        }}
      }});
      network.on('doubleClick', function(params) {{
        if (params.nodes && params.nodes.length > 0) {{
          hcJump(params.nodes[0]);
        }}
      }});
    }}
  }});
</script>
"""

    return raw_html.replace("</body>", inspector_injection + "\n</body>")
