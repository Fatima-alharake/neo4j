"""Gamification engine for Hardware_Checker: HP, Subsystem Shields, XP, Ranks, Badges & Quests."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from src.extractor import CANONICAL_SUBSYSTEMS
from src.graph_store import GraphSnapshot

RANKS: list[tuple[int, int, str]] = [
    (0, 1, "Spec Scout"),
    (100, 2, "Constraint Tracker"),
    (250, 3, "Conflict Hunter"),
    (450, 4, "Systems Architect"),
    (700, 5, "Chief Hardware Commander"),
]

SUBSYSTEM_ICONS: dict[str, str] = {
    "Power": "⚡",
    "Mechanical/Chassis": "🛡️",
    "Comms/Firmware": "📡",
    "Security": "🔐",
}


@dataclass
class SubsystemShield:
    name: str
    icon: str
    integrity: int  # 0..100
    conflicting_reqs: int
    total_reqs: int

    @property
    def status_color(self) -> str:
        if self.integrity >= 80:
            return "#10B981"
        if self.integrity >= 50:
            return "#F59E0B"
        return "#EF4444"


@dataclass
class ConflictQuest:
    quest_id: str
    title: str
    from_id: str
    to_id: str
    reason: str
    xp_reward: int = 50
    severity: str = "HIGH"


@dataclass
class GameState:
    ship_hp: int
    ship_status: str
    ship_color: str
    xp: int
    level: int
    rank_title: str
    next_level_xp: int
    level_progress: float
    shields: list[SubsystemShield] = field(default_factory=list)
    quests: list[ConflictQuest] = field(default_factory=list)
    badges: list[tuple[str, str]] = field(default_factory=list)


def compute_game_state(
    snapshot: GraphSnapshot,
    resolved_count: int = 0,
    chat_queries: int = 0,
) -> GameState:
    """Compute live gamification HUD metrics from the current Knowledge Graph."""
    nodes = snapshot.nodes
    edges = snapshot.edges

    reqs = [n for n in nodes if n.get("label") == "Requirement"]
    sources = [n for n in nodes if n.get("label") == "Source"]
    conflicts = [e for e in edges if e.get("type") == "CONFLICTS_WITH"]

    # Map requirement -> subsystems via Stakeholder->BELONGS_TO->Subsystem
    stakeholder_to_sub: dict[str, str] = {}
    req_to_stakeholder: dict[str, str] = {}
    for e in edges:
        if e.get("type") == "BELONGS_TO":
            stakeholder_to_sub[e["source"]] = e["target"]
        elif e.get("type") == "REQUESTED":
            req_to_stakeholder[e["target"]] = e["source"]

    conflicting_req_keys: set[str] = set()
    for c in conflicts:
        conflicting_req_keys.add(c["source"])
        conflicting_req_keys.add(c["target"])

    # 1. Ship-Readiness HP (100% baseline; -12% per active conflict)
    if not reqs:
        ship_hp = 100
        ship_status = "STANDBY — AWAITING SPECS"
        ship_color = "#64748B"
    else:
        ship_hp = max(0, 100 - len(conflicts) * 12)
        if ship_hp >= 90:
            ship_status = "SHIP READY 🚀"
            ship_color = "#10B981"
        elif ship_hp >= 60:
            ship_status = "CAUTION ⚠️"
            ship_color = "#F59E0B"
        elif ship_hp >= 30:
            ship_status = "DAMAGED 🟠"
            ship_color = "#F97316"
        else:
            ship_status = "CRITICAL BREACH 🔴"
            ship_color = "#EF4444"

    # 2. Subsystem Shield Meters
    shields: list[SubsystemShield] = []
    for sub_name in CANONICAL_SUBSYSTEMS:
        sub_key = f"Subsystem:{sub_name}"
        sub_reqs = [
            r["key"]
            for r in reqs
            if stakeholder_to_sub.get(req_to_stakeholder.get(r["key"], ""), "") == sub_key
        ]
        sub_conflicts = [rk for rk in sub_reqs if rk in conflicting_req_keys]
        if not sub_reqs:
            integrity = 100
        else:
            integrity = max(10, round(100 * (1 - (len(sub_conflicts) / max(1, len(sub_reqs))) * 0.85)))
        shields.append(
            SubsystemShield(
                name=sub_name,
                icon=SUBSYSTEM_ICONS.get(sub_name, "🔧"),
                integrity=integrity,
                conflicting_reqs=len(sub_conflicts),
                total_reqs=len(sub_reqs),
            )
        )

    # 3. XP & Rank
    xp = (
        len(sources) * 15
        + len(reqs) * 10
        + len(conflicts) * 25
        + chat_queries * 20
        + resolved_count * 50
    )
    level = 1
    rank_title = RANKS[0][2]
    next_level_xp = 100
    prev_threshold = 0
    for idx, (thresh, lvl, title) in enumerate(RANKS):
        if xp >= thresh:
            level = lvl
            rank_title = title
            prev_threshold = thresh
            next_level_xp = RANKS[idx + 1][0] if idx + 1 < len(RANKS) else thresh + 300

    span = max(1, next_level_xp - prev_threshold)
    level_progress = min(1.0, max(0.0, (xp - prev_threshold) / span))

    # 4. Conflict Quests
    node_map: dict[str, dict[str, Any]] = {n["key"]: n for n in nodes}
    quests: list[ConflictQuest] = []
    for idx, c in enumerate(conflicts, start=1):
        src_node = node_map.get(c["source"], {})
        dst_node = node_map.get(c["target"], {})
        from_id = str(src_node.get("id", c["source"]))
        to_id = str(dst_node.get("id", c["target"]))
        reason = c.get("props", {}).get("reason", "Constraint conflict detected")
        quests.append(
            ConflictQuest(
                quest_id=f"QUEST-{idx:02d}",
                title=f"Resolve {from_id} ⚡ {to_id}",
                from_id=from_id,
                to_id=to_id,
                reason=reason,
                xp_reward=50,
                severity="CRITICAL" if "12w" in reason.lower() or "50ms" in reason.lower() or "eur 180" in reason.lower() else "HIGH",
            )
        )

    # 5. Achievement Badges
    badges: list[tuple[str, str]] = []
    if len(sources) >= 1:
        badges.append(("📡 First Signal", "Ingested your first hardware spec"))
    if len(sources) >= 5:
        badges.append(("🔍 5-Doc Detective", "Ingested 5+ engineering sources"))
    if len(conflicts) >= 3:
        badges.append(("⚡ Conflict Hunter", "Uncovered 3+ hidden conflicts"))
    if chat_queries >= 1:
        badges.append(("🧪 Stress Tester", "Ran an AI conflict query or simulation"))
    if resolved_count >= 1:
        badges.append(("🛡️ Shield Restored", "Resolved a hardware conflict quest"))
    if len(reqs) > 0 and len(conflicts) == 0:
        badges.append(("🚀 Zero-Conflict Build", "100% Ship-Ready hardware spec!"))

    return GameState(
        ship_hp=ship_hp,
        ship_status=ship_status,
        ship_color=ship_color,
        xp=xp,
        level=level,
        rank_title=rank_title,
        next_level_xp=next_level_xp,
        level_progress=level_progress,
        shields=shields,
        quests=quests,
        badges=badges,
    )
