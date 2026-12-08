"""Interactive vis-network graph visualizer with smooth pan/zoom and side-panel inspector."""

from __future__ import annotations

import json
from typing import Any

from pyvis.network import Network

from src.graph_store import GraphSnapshot

NODE_COLORS = {
    "Stakeholder": {"background": "#2563EB", "border": "#60A5FA"},
    "Subsystem": {"background": "#7C3AED", "border": "#A78BFA"},
    "Source": {"background": "#D97706", "border": "#FBBF24"},
    "Requirement_OK": {"background": "#059669", "border": "#34D399"},
    "Requirement_CONFLICT": {"background": "#DC2626", "border": "#FCA5A5"},
}

EDGE_COLORS = {
    "CONFLICTS_WITH": "#EF4444",
    "CONSTRAINS": "#A78BFA",
    "REQUESTED": "#60A5FA",
    "BELONGS_TO": "#94A3B8",
    "EXTRACTED_FROM": "#FBBF24",
}


def build_graph_html(snapshot: GraphSnapshot, height: str = "640px") -> str:
    """Render GraphSnapshot into a spacious split-view HTML (graph + side inspector)."""
    net = Network(
        height=height,
        width="100%",
        directed=True,
        bgcolor="#0B1120",
        font_color="#F8FAFC",
        cdn_resources="in_line",
    )

    net.set_options(
        json.dumps(
            {
                "physics": {
                    "enabled": True,
                    "stabilization": {"enabled": True, "iterations": 150},
                    "barnesHut": {
                        "gravitationalConstant": -5500,
                        "centralGravity": 0.25,
                        "springLength": 180,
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
            font={"color": "#F8FAFC", "size": 13, "face": "Inter, Arial, sans-serif"},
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
    background: #0B1120;
    color: #F8FAFC;
    font-family: Inter, system-ui, -apple-system, sans-serif;
  }}
  .card {{
    border: none !important;
    background: transparent !important;
    margin: 0 !important;
    padding: 0 !important;
  }}
  .hc-shell {{
    display: flex;
    width: 100%;
    height: {height};
    border: 1px solid #1E293B;
    border-radius: 10px;
    overflow: hidden;
    background: #0B1120;
  }}
  .hc-canvas-wrap {{
    position: relative;
    flex: 1 1 70%;
    height: 100%;
    min-width: 0;
    cursor: grab;
  }}
  .hc-canvas-wrap:active {{
    cursor: grabbing;
  }}
  #mynetwork {{
    width: 100% !important;
    height: 100% !important;
    border: none !important;
  }}
  .hc-floating-bar {{
    position: absolute;
    top: 12px;
    left: 12px;
    z-index: 20;
    display: flex;
    gap: 6px;
    background: rgba(15, 23, 42, 0.88);
    backdrop-filter: blur(6px);
    padding: 6px 8px;
    border-radius: 8px;
    border: 1px solid #334155;
  }}
  .hc-legend {{
    position: absolute;
    bottom: 12px;
    left: 12px;
    z-index: 20;
    display: flex;
    gap: 12px;
    background: rgba(15, 23, 42, 0.88);
    backdrop-filter: blur(6px);
    padding: 6px 12px;
    border-radius: 8px;
    border: 1px solid #334155;
    font-size: 11px;
    color: #CBD5E1;
    pointer-events: none;
  }}
  .hc-btn {{
    background: #1E293B;
    color: #F8FAFC;
    border: 1px solid #475569;
    border-radius: 6px;
    padding: 5px 10px;
    cursor: pointer;
    font-size: 12px;
    font-weight: 500;
  }}
  .hc-btn:hover {{ background: #334155; }}
  .hc-inspector {{
    flex: 0 0 340px;
    height: 100%;
    background: #111827;
    border-left: 1px solid #1E293B;
    padding: 16px;
    overflow-y: auto;
    font-size: 13px;
    line-height: 1.5;
  }}
  .hc-inspector h3 {{
    margin: 0 0 8px 0;
    font-size: 14px;
    color: #F8FAFC;
  }}
  .hc-badge {{
    display: inline-block;
    padding: 2px 9px;
    border-radius: 999px;
    font-size: 11px;
    font-weight: 600;
    margin-bottom: 8px;
  }}
  .hc-badge-conflict {{ background: #991B1B; color: #FECACA; }}
  .hc-badge-ok {{ background: #065F46; color: #A7F3D0; }}
  .hc-badge-source {{ background: #92400E; color: #FDE68A; }}
  .hc-badge-stakeholder {{ background: #1E40AF; color: #BFDBFE; }}
  .hc-badge-subsystem {{ background: #5B21B6; color: #DDD6FE; }}
  .hc-chip {{
    display: inline-block;
    background: #1E293B;
    border: 1px solid #475569;
    color: #93C5FD;
    border-radius: 6px;
    padding: 3px 9px;
    margin: 4px 4px 0 0;
    cursor: pointer;
    font-size: 12px;
  }}
  .hc-chip-red {{
    border-color: #EF4444;
    color: #FCA5A5;
    background: rgba(153, 27, 27, 0.25);
  }}
  .hc-chip:hover {{ background: #334155; }}
  .hc-doc-box {{
    margin-top: 12px;
    background: #0B1120;
    border: 1px solid #334155;
    border-radius: 8px;
    padding: 10px 12px;
    white-space: pre-wrap;
    font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
    font-size: 12px;
    color: #E2E8F0;
    max-height: 280px;
    overflow-y: auto;
  }}
</style>
<div class="hc-shell" id="hc-shell">
  <div class="hc-canvas-wrap" id="hc-canvas-wrap">
    <div class="hc-floating-bar">
      <button class="hc-btn" onclick="hcZoom(1.25)">➕ Zoom In</button>
      <button class="hc-btn" onclick="hcZoom(0.8)">➖ Zoom Out</button>
      <button class="hc-btn" onclick="hcFit()">🎯 Fit</button>
      <button class="hc-btn" id="hc-phys-btn" onclick="hcTogglePhysics()">❄️ Freeze Layout</button>
    </div>
    <div class="hc-legend">
      <span>🔴 Conflict Req</span>
      <span>🟢 Active Req</span>
      <span>🔵 Stakeholder</span>
      <span>🟣 Subsystem</span>
      <span>🟠 Source Doc</span>
    </div>
  </div>
  <div id="hc-inspector" class="hc-inspector">
    <h3>🔍 Node & Document Inspector</h3>
    <p style="color:#94A3B8; margin-top:4px;">
      <b>Drag</b> empty space to pan · <b>Scroll</b> to zoom · <b>Click</b> any node to read its Email, Spec, Requirement, or Red Conflicts.
    </p>
  </div>
</div>
<script>
  const HC_DATA = {payload_json};
  let hcPhysicsOn = true;

  function hcZoom(factor) {{
    if (typeof network === 'undefined') return;
    const scale = network.getScale();
    network.moveTo({{ scale: scale * factor, animation: {{ duration: 220 }} }});
  }}

  function hcFit() {{
    if (typeof network === 'undefined') return;
    network.fit({{ animation: {{ duration: 300 }} }});
  }}

  function hcTogglePhysics() {{
    if (typeof network === 'undefined') return;
    hcPhysicsOn = !hcPhysicsOn;
    network.setOptions({{ physics: {{ enabled: hcPhysicsOn }} }});
    document.getElementById('hc-phys-btn').textContent = hcPhysicsOn ? '❄️ Freeze Layout' : '🔥 Unfreeze Layout';
  }}

  function hcJump(nodeKey) {{
    if (typeof network === 'undefined') return;
    network.selectNodes([nodeKey]);
    network.focus(nodeKey, {{ scale: 1.2, animation: {{ duration: 320 }} }});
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
      html += `<span class="hc-badge hc-badge-source">SOURCE · ${{hcEscape(node.type)}}</span>`;
      html += `<h3>${{hcEscape(node.title)}}</h3>`;
      html += `<div style="color:#94A3B8; font-size:12px;">Date: ${{hcEscape(node.date)}}</div>`;
      const extracted = related.filter(e => e.type === 'EXTRACTED_FROM').map(e => e.source);
      if (extracted.length) {{
        html += `<div style="margin-top:10px;"><b>Extracted Requirements:</b><br>` +
          extracted.map(k => `<span class="hc-chip" onclick="hcJump('${{k}}')">${{hcEscape(HC_DATA.nodes[k]?.id || k)}}</span>`).join('') +
          `</div>`;
      }}
      html += `<div class="hc-doc-box">${{hcEscape(node.content || '(No raw text stored)')}}</div>`;
    }} else if (label === 'Requirement') {{
      const conflicts = related.filter(e => e.type === 'CONFLICTS_WITH');
      const isConflict = conflicts.length > 0 || node.status === 'Conflict';
      html += `<span class="hc-badge ${{isConflict ? 'hc-badge-conflict' : 'hc-badge-ok'}}">${{isConflict ? 'CONFLICT' : 'ACTIVE REQUIREMENT'}}</span>`;
      html += `<h3>${{hcEscape(node.id)}}</h3>`;
      if (node.metric) html += `<div style="color:#94A3B8; font-size:12px; margin-bottom:6px;">Metric: ${{hcEscape(node.metric)}}</div>`;
      html += `<div>${{hcEscape(node.statement)}}</div>`;

      const sources = related.filter(e => e.type === 'EXTRACTED_FROM').map(e => e.target);
      const stakeholders = related.filter(e => e.type === 'REQUESTED').map(e => e.source);

      if (stakeholders.length || sources.length) {{
        html += `<div style="margin-top:10px;">`;
        stakeholders.forEach(k => {{
          html += `<span class="hc-chip" onclick="hcJump('${{k}}')">👤 ${{hcEscape(HC_DATA.nodes[k]?.name || k)}}</span>`;
        }});
        sources.forEach(k => {{
          html += `<span class="hc-chip" onclick="hcJump('${{k}}')">📄 ${{hcEscape(HC_DATA.nodes[k]?.title || k)}}</span>`;
        }});
        html += `</div>`;
      }}

      if (conflicts.length) {{
        html += `<div style="margin-top:12px;"><b>🔴 Conflicting Requirements:</b><br>`;
        conflicts.forEach(c => {{
          const other = c.source === nodeKey ? c.target : c.source;
          const otherId = HC_DATA.nodes[other]?.id || other;
          const reason = c.props?.reason || '';
          html += `<div style="margin-top:6px;"><span class="hc-chip hc-chip-red" onclick="hcJump('${{other}}')">⚡ ${{hcEscape(otherId)}}</span>` +
                  `<div style="color:#FCA5A5; font-size:12px; margin-top:2px;">${{hcEscape(reason)}}</div></div>`;
        }});
        html += `</div>`;
      }}

      if (sources.length && HC_DATA.nodes[sources[0]]?.content) {{
        html += `<div class="hc-doc-box"><b>Source (${{hcEscape(HC_DATA.nodes[sources[0]].title)}}):</b>\n${{hcEscape(HC_DATA.nodes[sources[0]].content)}}</div>`;
      }}
    }} else if (label === 'Stakeholder') {{
      html += `<span class="hc-badge hc-badge-stakeholder">STAKEHOLDER</span>`;
      html += `<h3>${{hcEscape(node.name)}}</h3>`;
      html += `<div style="color:#94A3B8; font-size:12px;">Role: ${{hcEscape(node.role)}}</div>`;
      const reqs = related.filter(e => e.type === 'REQUESTED').map(e => e.target);
      if (reqs.length) {{
        html += `<div style="margin-top:10px;"><b>Requested Requirements:</b><br>` +
          reqs.map(k => `<span class="hc-chip" onclick="hcJump('${{k}}')">${{hcEscape(HC_DATA.nodes[k]?.id || k)}}</span>`).join('') +
          `</div>`;
      }}
    }} else {{
      html += `<span class="hc-badge hc-badge-subsystem">SUBSYSTEM</span>`;
      html += `<h3>${{hcEscape(node.name)}}</h3>`;
      html += `<div style="color:#94A3B8; font-size:12px;">Domain: ${{hcEscape(node.domain)}}</div>`;
      const subs = related.filter(e => e.type === 'CONSTRAINS');
      if (subs.length) {{
        html += `<div style="margin-top:10px;"><b>Subsystem Constraints:</b><br>` +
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
    const canvasWrap = document.getElementById('hc-canvas-wrap');
    const netDiv = document.getElementById('mynetwork');
    if (canvasWrap && netDiv) {{
      canvasWrap.appendChild(netDiv);
      // Remove empty PyVis card wrapper if present
      document.querySelectorAll('.card').forEach(c => {{
        if (!c.contains(canvasWrap)) c.remove();
      }});
    }}
    if (typeof network !== 'undefined') {{
      network.once('stabilizationIterationsDone', function() {{
        network.fit({{ animation: false }});
      }});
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

    return raw_html.replace("</body>", layout_injection + "\n</body>")
