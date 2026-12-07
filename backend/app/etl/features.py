from __future__ import annotations

import hashlib
import json
import math
from typing import Any, Dict, List, Tuple

import numpy as np
import pandas as pd

POSITION_MAP = {
    1: ("Goalkeeper", "GKP"),
    2: ("Defender", "DEF"),
    3: ("Midfielder", "MID"),
    4: ("Forward", "FWD"),
}

FLOAT_COLS = [
    "influence",
    "creativity",
    "threat",
    "ict_index",
    "expected_goals",
    "expected_assists",
    "expected_goal_involvements",
    "expected_goals_conceded",
    "form",
    "points_per_game",
    "ep_next",
    "ep_this",
    "value_form",
    "value_season",
    "selected_by_percent",
    "price_change_percent",
]

INT_COLS = [
    "chance_of_playing_next_round",
    "chance_of_playing_this_round",
    "squad_number",
    "region",
    "corners_and_indirect_freekicks_order",
    "direct_freekicks_order",
    "penalties_order",
]

PER_90_COLS = [
    "goals_scored",
    "assists",
    "total_points",
    "threat",
    "creativity",
    "influence",
    "ict_index",
    "tackles",
    "recoveries",
    "clearances_blocks_interceptions",
    "bonus",
    "bps",
]

VALUE_COLS = [
    "total_points",
    "expected_goal_involvements",
    "defensive_contribution",
    "threat",
    "creativity",
    "total_points_per_90",
    "ep_next",
]

PERCENTILE_METRICS = [
    "threat_per_90",
    "creativity_per_90",
    "expected_goals_per_90",
    "expected_assists_per_90",
    "defensive_contribution_per_90",
]


def build_player_features(
    elements: List[Dict[str, Any]], teams: List[Dict[str, Any]]
) -> pd.DataFrame:
    """Clean all FPL bootstrap player fields and compute derived metrics from exploring.ipynb."""
    players = pd.DataFrame(elements).copy()
    teams_df = pd.DataFrame(teams).copy()

    players["full_name"] = (
        players["first_name"].fillna("") + " " + players["second_name"].fillna("")
    ).str.strip()
    players["position"] = players["element_type"].map(
        {k: v[0] for k, v in POSITION_MAP.items()}
    )
    players["position_short"] = players["element_type"].map(
        {k: v[1] for k, v in POSITION_MAP.items()}
    )
    team_name_map = teams_df.set_index("id")["name"]
    team_short_map = teams_df.set_index("id")["short_name"]
    players["team_name"] = players["team"].map(team_name_map)
    players["team_short_name"] = players["team"].map(team_short_map)

    for col in FLOAT_COLS:
        if col in players.columns:
            players[col] = pd.to_numeric(players[col], errors="coerce")

    for col in INT_COLS:
        if col in players.columns:
            players[col] = pd.to_numeric(players[col], errors="coerce")

    # Price & value derived metrics
    players["price_million"] = players["now_cost"] / 10.0
    players["starting_price"] = (
        players["now_cost"] - players.get("cost_change_start", 0)
    ) / 10.0
    players["price_change_million"] = players.get("cost_change_start", 0) / 10.0

    # Per-90 metrics
    minutes = pd.to_numeric(players["minutes"], errors="coerce").replace(0, np.nan)
    for col in PER_90_COLS:
        if col in players.columns:
            players[f"{col}_per_90"] = (
                pd.to_numeric(players[col], errors="coerce") / minutes * 90.0
            )

    # Expected vs actual overperformance
    players["goal_overperformance"] = (
        players["goals_scored"] - players["expected_goals"]
    )
    players["assist_overperformance"] = (
        players["assists"] - players["expected_assists"]
    )
    players["goal_involvements"] = players["goals_scored"] + players["assists"]
    players["gi_overperformance"] = (
        players["goal_involvements"] - players["expected_goal_involvements"]
    )
    players["defensive_overperformance"] = (
        players["expected_goals_conceded"] - players["goals_conceded"]
    )

    # Value per million metrics
    price = players["price_million"].replace(0, np.nan)
    for col in VALUE_COLS:
        if col in players.columns:
            players[f"{col}_per_million"] = (
                pd.to_numeric(players[col], errors="coerce") / price
            )

    # Transfer momentum
    players["net_transfers"] = players["transfers_in"] - players["transfers_out"]
    players["net_transfers_event"] = (
        players["transfers_in_event"] - players["transfers_out_event"]
    )
    transfer_activity = (
        players["transfers_in"] + players["transfers_out"]
    ).replace(0, np.nan)
    players["transfer_in_share"] = players["transfers_in"] / transfer_activity

    # Positional percentiles (eligible: >= 450 minutes, or >= 180 early in season)
    min_threshold = 450 if (players["minutes"] >= 450).sum() >= 60 else 90
    eligible = players["minutes"] >= min_threshold
    for col in PERCENTILE_METRICS:
        if col in players.columns:
            players[f"{col}_percentile"] = np.nan
            players.loc[eligible, f"{col}_percentile"] = (
                players.loc[eligible]
                .groupby("position")[col]
                .rank(pct=True)
                * 100.0
            )

    return players


def build_player_profile_text(row: Dict[str, Any]) -> Tuple[str, str]:
    """Create semantic profile text (for Neo4j vector search) and its SHA-256 hash."""
    set_pieces: List[str] = []
    if row.get("penalties_order") == 1:
        set_pieces.append("1st-choice penalty taker")
    elif row.get("penalties_order"):
        set_pieces.append(f"penalty order #{int(row['penalties_order'])}")
    if row.get("corners_and_indirect_freekicks_order") == 1:
        set_pieces.append("1st-choice corners/indirect free kicks")
    if row.get("direct_freekicks_order") == 1:
        set_pieces.append("1st-choice direct free kicks")

    status_map = {
        "a": "Available",
        "d": "Doubtful",
        "i": "Injured",
        "s": "Suspended",
        "u": "Unavailable",
        "n": "Not in squad",
    }
    status_label = status_map.get(str(row.get("status", "a")), str(row.get("status", "")))
    news = str(row.get("news") or "").strip()

    parts = [
        f"{row.get('full_name')} ({row.get('web_name')}) — {row.get('position')} for {row.get('team_name')}.",
        f"Price: £{row.get('price_million', 0):.1f}m | Ownership: {row.get('selected_by_percent', 0)}% | Status: {status_label}.",
        f"Total points: {row.get('total_points', 0)} | Form: {row.get('form', 0)} | PPG: {row.get('points_per_game', 0)} | Minutes: {row.get('minutes', 0)}.",
        f"Goals: {row.get('goals_scored', 0)} (xG {row.get('expected_goals', 0)}), Assists: {row.get('assists', 0)} (xA {row.get('expected_assists', 0)}).",
    ]
    if set_pieces:
        parts.append("Set pieces: " + ", ".join(set_pieces) + ".")
    if news:
        parts.append(f"Latest news/injury note: {news}")

    text = " ".join(parts)
    digest = hashlib.sha256(text.encode("utf-8")).hexdigest()
    return text, digest


def sanitize_for_neo4j(record: Dict[str, Any]) -> Dict[str, Any]:
    """Convert DataFrame row values to Neo4j-compatible primitive properties (keeping all fields)."""
    clean: Dict[str, Any] = {}
    for key, val in record.items():
        if val is None:
            continue
        if isinstance(val, (float, np.floating)):
            if math.isnan(val) or math.isinf(val):
                continue
            clean[key] = round(float(val), 4)
        elif isinstance(val, (int, np.integer)):
            clean[key] = int(val)
        elif isinstance(val, (bool, np.bool_)):
            clean[key] = bool(val)
        elif isinstance(val, (dict, list)):
            clean[key] = json.dumps(val)
        elif isinstance(val, pd.Timestamp):
            if pd.isna(val):
                continue
            clean[key] = val.isoformat()
        else:
            s = str(val)
            if s in ("nan", "NaT", "None"):
                continue
            clean[key] = s
    return clean
