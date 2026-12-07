from __future__ import annotations

import logging
import re
from typing import Any, Dict, List

from fastapi import APIRouter, HTTPException, Query

from app.db.neo4j_client import get_neo4j_client
from app.etl.fpl_client import FPLClient, estimate_free_transfers

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/squad", tags=["squad"])

FPL_URL_ID_RE = re.compile(r"/entry/(\d+)")


@router.get("/search")
async def search_managers(
    q: str = Query(..., min_length=2, max_length=120),
) -> Dict[str, Any]:
    """Search managers by team name, manager name, pasted FPL URL, or numeric ID."""
    fpl = FPLClient()
    trimmed = q.strip()

    # Check if the user pasted an FPL URL or typed a numeric ID directly
    direct_id: int | None = None
    url_match = FPL_URL_ID_RE.search(trimmed)
    if url_match:
        direct_id = int(url_match.group(1))
    elif trimmed.isdigit():
        direct_id = int(trimmed)

    if direct_id is not None:
        try:
            entry = await fpl.fetch_manager_entry(direct_id)
            return {
                "results": [
                    {
                        "manager_id": direct_id,
                        "team_name": entry.get("name", f"Team #{direct_id}"),
                        "manager_name": f"{entry.get('player_first_name', '')} {entry.get('player_last_name', '')}".strip(),
                        "overall_rank": entry.get("summary_overall_rank"),
                    }
                ]
            }
        except Exception:
            return {"results": []}

    results = await fpl.search_managers(trimmed, limit=10)
    return {"results": results}


@router.get("/{manager_id}")
async def get_manager_squad(
    manager_id: int,
    event: int | None = Query(default=None, ge=1, le=38),
) -> Dict[str, Any]:
    """Fetch a manager's 15-man FPL squad for a specific (or latest) Gameweek with live points & chips."""
    fpl = FPLClient()
    try:
        bundle = await fpl.fetch_manager_squad_bundle(manager_id, current_event=event)
    except Exception as exc:
        raise HTTPException(
            status_code=404,
            detail="Could not find that FPL team. Please check the team name or link.",
        ) from exc

    entry = bundle.get("entry") or {}
    picks_payload = bundle.get("picks_payload") or {}
    history_payload = bundle.get("history_payload") or {}
    live_payload = bundle.get("live_payload") or {}
    picks = picks_payload.get("picks") or []
    entry_history = picks_payload.get("entry_history") or {}
    player_ids = [int(p["element"]) for p in picks if "element" in p]

    live_stats_by_id: Dict[int, Dict[str, Any]] = {
        int(el["id"]): (el.get("stats") or {})
        for el in (live_payload.get("elements") or [])
        if "id" in el
    }

    neo4j_players: Dict[int, Dict[str, Any]] = {}
    if player_ids:
        neo4j = get_neo4j_client()
        try:
            _, rows = await neo4j.execute_read_only(
                """
                MATCH (p:Player)-[:PLAYS_FOR]->(t:Team)
                WHERE p.id IN $ids
                OPTIONAL MATCH (t)-[rel:HOME_IN|AWAY_IN]->(f:Fixture)-[:IN_GAMEWEEK]->(gw:Gameweek)
                WHERE f.finished = false
                OPTIONAL MATCH (opp:Team)-[:HOME_IN|AWAY_IN]->(f)
                WHERE opp.id <> t.id
                WITH p, t, gw, opp, rel
                ORDER BY gw.id ASC
                WITH p, t,
                     collect(
                       CASE WHEN gw IS NOT NULL AND opp IS NOT NULL THEN {
                         gw: gw.id,
                         opponent: opp.short_name,
                         opponent_name: opp.name,
                         is_home: type(rel) = 'HOME_IN',
                         fdr: rel.difficulty
                       } ELSE NULL END
                     )[0..3] AS next_fixtures
                RETURN p.id AS id,
                       p.full_name AS full_name,
                       p.web_name AS web_name,
                       p.team_name AS team_name,
                       p.team_short_name AS team_short_name,
                       coalesce(p.team_code, t.code) AS team_code,
                       p.position AS position,
                       p.position_short AS position_short,
                       p.element_type AS element_type,
                       p.price_million AS price_million,
                       p.total_points AS total_points,
                       p.event_points AS event_points,
                       p.form AS form,
                       p.expected_goal_involvements_per_90 AS xgi_per_90,
                       p.status AS status,
                       p.chance_of_playing_next_round AS chance_of_playing_next_round,
                       p.news AS news,
                       next_fixtures
                """,
                {"ids": player_ids},
                validate_explain=False,
            )
            neo4j_players = {int(r["id"]): r for r in rows}
        except Exception as exc:
            logger.warning("Player enrichment unavailable for squad %s: %s", manager_id, exc)

    active_chip = picks_payload.get("active_chip")
    players_out: List[Dict[str, Any]] = []
    live_squad_total = 0
    for pick in picks:
        pid = int(pick["element"])
        enriched = neo4j_players.get(
            pid,
            {
                "id": pid,
                "web_name": f"Player #{pid}",
                "full_name": f"Player #{pid}",
                "position_short": "UNK",
                "next_fixtures": [],
            },
        )
        is_captain = bool(pick.get("is_captain", False))
        is_vice_captain = bool(pick.get("is_vice_captain", False))
        raw_multiplier = int(pick.get("multiplier", 1))
        # Ensure captain points are always doubled (or tripled on 3xc) when captain plays
        if is_captain and raw_multiplier == 1:
            multiplier = 3 if active_chip == "3xc" else 2
        else:
            multiplier = raw_multiplier

        live_stat = live_stats_by_id.get(pid)
        raw_gw_points = (
            int(live_stat.get("total_points", 0))
            if live_stat is not None
            else int(enriched.get("event_points") or 0)
        )
        gw_minutes = int(live_stat.get("minutes", 0)) if live_stat is not None else None
        # Starters (and Bench Boost bench) get multiplied points; regular bench shows raw GW points
        display_gw_points = raw_gw_points * multiplier if multiplier > 0 else raw_gw_points
        live_squad_total += raw_gw_points * multiplier

        players_out.append(
            {
                **enriched,
                "event_points": raw_gw_points,
                "gw_points": display_gw_points,
                "gw_minutes": gw_minutes,
                "slot": int(pick.get("position", 0)),
                "is_starter": int(pick.get("position", 12)) <= 11,
                "is_captain": is_captain,
                "is_vice_captain": is_vice_captain,
                "multiplier": multiplier,
            }
        )

    chips_used = [
        {"name": c.get("name"), "event": c.get("event")}
        for c in (history_payload.get("chips") or [])
        if c.get("name")
    ]

    transfer_cost = int(entry_history.get("event_transfers_cost") or 0)
    official_gw_points = entry_history.get("points")
    current_gw_points = (
        live_squad_total - transfer_cost
        if live_stats_by_id
        else official_gw_points
    )

    return {
        "manager_id": manager_id,
        "manager_name": f"{entry.get('player_first_name', '')} {entry.get('player_last_name', '')}".strip(),
        "team_name": entry.get("name", f"Team #{manager_id}"),
        "current_event": bundle.get("current_event"),
        "latest_event": entry.get("current_event"),
        "started_event": entry.get("started_event") or 1,
        "overall_points": entry.get("summary_overall_points"),
        "overall_rank": entry.get("summary_overall_rank"),
        "event_points": current_gw_points,
        "transfer_cost": transfer_cost,
        "free_transfers": estimate_free_transfers(
            history_payload, int(entry.get("started_event") or 1)
        ),
        "bank_million": (entry_history.get("bank", 0) or 0) / 10.0,
        "team_value_million": (entry_history.get("value", 0) or 0) / 10.0,
        "active_chip": active_chip,
        "chips_used": chips_used,
        "players": players_out,
    }
