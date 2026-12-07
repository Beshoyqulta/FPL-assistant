from __future__ import annotations

import argparse
import asyncio
import logging
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from app.config import Settings, get_settings
from app.db.embeddings import get_embeddings
from app.db.neo4j_client import Neo4jClient, get_neo4j_client
from app.etl.features import (
    POSITION_MAP,
    build_player_features,
    build_player_profile_text,
    sanitize_for_neo4j,
)
from app.etl.fpl_client import FPLClient

logger = logging.getLogger(__name__)


def _chunked(items: List[Any], size: int) -> List[List[Any]]:
    return [items[i : i + size] for i in range(0, len(items), size)]


async def sync_positions(neo4j: Neo4jClient) -> int:
    rows = [
        {"id": pid, "name": name, "short_name": short}
        for pid, (name, short) in POSITION_MAP.items()
    ]
    await neo4j.execute_write(
        """
        UNWIND $rows AS row
        MERGE (pos:Position {id: row.id})
        SET pos.name = row.name,
            pos.short_name = row.short_name
        """,
        {"rows": rows},
    )
    return len(rows)


async def sync_teams(neo4j: Neo4jClient, teams: List[Dict[str, Any]]) -> int:
    rows = [sanitize_for_neo4j(t) for t in teams]
    await neo4j.execute_write(
        """
        UNWIND $rows AS row
        MERGE (t:Team {id: row.id})
        SET t += row
        """,
        {"rows": rows},
    )
    return len(rows)


async def sync_gameweeks(neo4j: Neo4jClient, events: List[Dict[str, Any]]) -> int:
    rows = [sanitize_for_neo4j(e) for e in events]
    await neo4j.execute_write(
        """
        UNWIND $rows AS row
        MERGE (gw:Gameweek {id: row.id})
        SET gw += row
        """,
        {"rows": rows},
    )
    return len(rows)


async def sync_fixtures(neo4j: Neo4jClient, fixtures: List[Dict[str, Any]]) -> int:
    rows = [sanitize_for_neo4j(f) for f in fixtures]
    for batch in _chunked(rows, 100):
        await neo4j.execute_write(
            """
            UNWIND $rows AS row
            MERGE (f:Fixture {id: row.id})
            SET f += row
            WITH f, row
            MATCH (ht:Team {id: row.team_h})
            MATCH (at:Team {id: row.team_a})
            MERGE (ht)-[hr:HOME_IN]->(f)
            SET hr.difficulty = row.team_h_difficulty
            MERGE (at)-[ar:AWAY_IN]->(f)
            SET ar.difficulty = row.team_a_difficulty
            WITH f, row
            WHERE row.event IS NOT NULL
            MATCH (gw:Gameweek {id: row.event})
            MERGE (f)-[:IN_GAMEWEEK]->(gw)
            """,
            {"rows": batch},
        )
    return len(rows)


async def sync_players(
    neo4j: Neo4jClient,
    elements: List[Dict[str, Any]],
    teams: List[Dict[str, Any]],
) -> List[Dict[str, Any]]:
    df = build_player_features(elements, teams)
    records: List[Dict[str, Any]] = []
    for raw in df.to_dict(orient="records"):
        clean = sanitize_for_neo4j(raw)
        profile_text, profile_hash = build_player_profile_text(clean)
        clean["profile_text"] = profile_text
        clean["profile_text_hash"] = profile_hash
        records.append(clean)

    for batch in _chunked(records, 100):
        await neo4j.execute_write(
            """
            UNWIND $rows AS row
            MERGE (p:Player {id: row.id})
            SET p += row
            WITH p, row
            MATCH (t:Team {id: row.team})
            MERGE (p)-[:PLAYS_FOR]->(t)
            WITH p, row
            MATCH (pos:Position {id: row.element_type})
            MERGE (p)-[:HAS_POSITION]->(pos)
            """,
            {"rows": batch},
        )
    return records


async def sync_player_histories(
    neo4j: Neo4jClient,
    fpl: FPLClient,
    player_records: List[Dict[str, Any]],
    include_zero_minutes: bool = False,
) -> int:
    if include_zero_minutes:
        target_ids = [int(p["id"]) for p in player_records]
    else:
        target_ids = [
            int(p["id"]) for p in player_records if int(p.get("minutes", 0)) > 0
        ]

    logger.info("Fetching element-summary histories for %d players...", len(target_ids))
    summaries = await fpl.fetch_element_summaries(target_ids)

    history_rows: List[Dict[str, Any]] = []
    for pid, payload in summaries.items():
        for h in payload.get("history", []):
            row = sanitize_for_neo4j(h)
            row["player_id"] = pid
            for float_key in (
                "influence",
                "creativity",
                "threat",
                "ict_index",
                "expected_goals",
                "expected_assists",
                "expected_goal_involvements",
                "expected_goals_conceded",
            ):
                if float_key in row:
                    try:
                        row[float_key] = float(row[float_key])
                    except (TypeError, ValueError):
                        pass
            history_rows.append(row)

    for batch in _chunked(history_rows, 250):
        await neo4j.execute_write(
            """
            UNWIND $rows AS row
            MATCH (p:Player {id: row.player_id})
            MATCH (f:Fixture {id: row.fixture})
            MERGE (p)-[r:PLAYED_IN]->(f)
            SET r += row
            """,
            {"rows": batch},
        )
    return len(history_rows)


async def sync_player_embeddings(
    neo4j: Neo4jClient,
    settings: Optional[Settings] = None,
) -> int:
    cfg = settings or get_settings()
    rows = await neo4j.execute_write(
        """
        MATCH (p:Player)
        WHERE p.embedding IS NULL
           OR p.embedded_text_hash IS NULL
           OR p.embedded_text_hash <> p.profile_text_hash
        RETURN p.id AS id, p.profile_text AS text, p.profile_text_hash AS hash
        """
    )
    if not rows:
        logger.info("All player embeddings are up to date.")
        return 0

    logger.info(
        "Computing local HuggingFace embeddings (%s) for %d players...",
        cfg.embedding_model,
        len(rows),
    )
    embedder = get_embeddings()

    updated = 0
    batches = _chunked(rows, 128)
    for idx, batch in enumerate(batches, start=1):
        texts = [r["text"] for r in batch]
        vectors = await asyncio.to_thread(embedder.embed_documents, texts)
        payload = [
            {"id": item["id"], "hash": item["hash"], "embedding": vec}
            for item, vec in zip(batch, vectors)
        ]
        await neo4j.execute_write(
            """
            UNWIND $rows AS row
            MATCH (p:Player {id: row.id})
            SET p.embedding = row.embedding,
                p.embedded_text_hash = row.hash
            """,
            {"rows": payload},
        )
        updated += len(payload)
        logger.info(
            "Embedded batch %d/%d (%d/%d players saved).",
            idx,
            len(batches),
            updated,
            len(rows),
        )
    return updated


async def run_full_sync(
    skip_history: bool = False,
    skip_embeddings: bool = False,
    include_zero_minutes: bool = False,
) -> Dict[str, Any]:
    """Run an idempotent full FPL -> Neo4j GraphRAG sync."""
    started_at = datetime.now(timezone.utc)
    settings = get_settings()
    neo4j = get_neo4j_client()
    fpl = FPLClient(settings)

    await neo4j.ensure_schema()

    bootstrap, fixtures = await asyncio.gather(
        fpl.fetch_bootstrap_static(),
        fpl.fetch_fixtures(),
    )

    positions_count = await sync_positions(neo4j)
    teams_count = await sync_teams(neo4j, bootstrap.get("teams", []))
    gameweeks_count = await sync_gameweeks(neo4j, bootstrap.get("events", []))
    fixtures_count = await sync_fixtures(neo4j, fixtures)
    player_records = await sync_players(
        neo4j, bootstrap.get("elements", []), bootstrap.get("teams", [])
    )

    history_count = 0
    if not skip_history:
        history_count = await sync_player_histories(
            neo4j, fpl, player_records, include_zero_minutes=include_zero_minutes
        )

    embeddings_count = 0
    if not skip_embeddings:
        embeddings_count = await sync_player_embeddings(neo4j, settings)

    elapsed = (datetime.now(timezone.utc) - started_at).total_seconds()
    summary = {
        "status": "ok",
        "elapsed_seconds": round(elapsed, 2),
        "positions": positions_count,
        "teams": teams_count,
        "gameweeks": gameweeks_count,
        "fixtures": fixtures_count,
        "players": len(player_records),
        "played_in_edges": history_count,
        "embeddings_updated": embeddings_count,
        "synced_at": datetime.now(timezone.utc).isoformat(),
    }
    logger.info("FPL Graph sync complete: %s", summary)
    return summary


def main() -> None:
    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s"
    )
    parser = argparse.ArgumentParser(description="Sync FPL data into Neo4j GraphRAG.")
    parser.add_argument("--skip-history", action="store_true", help="Skip element-summary match logs")
    parser.add_argument("--skip-embeddings", action="store_true", help="Skip Gemini embeddings")
    parser.add_argument("--embeddings-only", action="store_true", help="Only compute missing/stale player embeddings")
    parser.add_argument("--all-players", action="store_true", help="Fetch history even for 0-minute players")
    args = parser.parse_args()

    if args.embeddings_only:
        async def _only_embeddings() -> Dict[str, Any]:
            neo4j = get_neo4j_client()
            await neo4j.ensure_schema()
            count = await sync_player_embeddings(neo4j, get_settings())
            await neo4j.close()
            return {"status": "ok", "embeddings_updated": count}

        print(asyncio.run(_only_embeddings()))
        return

    result = asyncio.run(
        run_full_sync(
            skip_history=args.skip_history,
            skip_embeddings=args.skip_embeddings,
            include_zero_minutes=args.all_players,
        )
    )
    print(result)


if __name__ == "__main__":
    main()
