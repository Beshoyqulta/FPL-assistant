from __future__ import annotations

import asyncio
import logging
from typing import Any, Dict, List, Optional

import httpx

from app.config import Settings, get_settings

logger = logging.getLogger(__name__)


def estimate_free_transfers(
    history_payload: Dict[str, Any], started_event: int = 1
) -> int:
    """Estimate Free Transfers available for the upcoming Gameweek (1..5, 2024/25+ FPL rules)."""
    current_history = sorted(
        history_payload.get("current") or [],
        key=lambda x: int(x.get("event", 0)),
    )
    if not current_history:
        return 1

    chips_by_gw = {
        int(c["event"]): str(c.get("name", ""))
        for c in (history_payload.get("chips") or [])
        if c.get("event") is not None
    }

    ft = 1
    for row in current_history:
        gw = int(row.get("event", 0))
        if gw <= started_event:
            # First GW played has unlimited squad creation; entering next GW you have 1 FT
            ft = 1
            continue
        chip = chips_by_gw.get(gw, "")
        if chip in ("wildcard", "freehit"):
            # Under 2024/25+ rules, WC and FH preserve banked FTs without gaining an extra one
            ft = max(1, min(5, ft))
        else:
            used = int(row.get("event_transfers", 0) or 0)
            remaining = max(0, ft - used)
            ft = min(5, remaining + 1)

    return max(1, min(5, ft))


class FPLClient:
    """Async client for the official Fantasy Premier League public API."""

    def __init__(self, settings: Optional[Settings] = None) -> None:
        self.settings = settings or get_settings()
        self.base_url = self.settings.fpl_api_base_url.rstrip("/")
        self._headers = {
            "User-Agent": "FPL-GraphRAG-Assistant/0.1 (+https://github.com/local/fpl-assistant)"
        }

    async def _get_json(
        self, client: httpx.AsyncClient, path: str, retries: int = 3
    ) -> Any:
        url = f"{self.base_url}/{path.lstrip('/')}"
        last_exc: Optional[Exception] = None
        for attempt in range(retries):
            try:
                resp = await client.get(url, headers=self._headers, timeout=30.0)
                if resp.status_code == 429:
                    await asyncio.sleep(1.5 * (attempt + 1))
                    continue
                resp.raise_for_status()
                return resp.json()
            except Exception as exc:
                last_exc = exc
                await asyncio.sleep(0.5 * (attempt + 1))
        raise RuntimeError(f"Failed to fetch {url}: {last_exc}") from last_exc

    async def fetch_bootstrap_static(self) -> Dict[str, Any]:
        async with httpx.AsyncClient() as client:
            return await self._get_json(client, "bootstrap-static/")

    async def fetch_fixtures(self) -> List[Dict[str, Any]]:
        async with httpx.AsyncClient() as client:
            return await self._get_json(client, "fixtures/")

    async def fetch_element_summaries(
        self, player_ids: List[int], concurrency: Optional[int] = None
    ) -> Dict[int, Dict[str, Any]]:
        """Fetch /element-summary/{id}/ concurrently with bounded rate limiting."""
        limit = concurrency or self.settings.fpl_sync_concurrency
        semaphore = asyncio.Semaphore(limit)
        results: Dict[int, Dict[str, Any]] = {}

        async with httpx.AsyncClient() as client:
            async def _fetch_one(pid: int) -> None:
                async with semaphore:
                    try:
                        data = await self._get_json(client, f"element-summary/{pid}/")
                        results[pid] = data
                    except Exception as exc:
                        logger.warning("Skipping element-summary/%s: %s", pid, exc)

            await asyncio.gather(*(_fetch_one(pid) for pid in player_ids))

        return results

    async def fetch_manager_entry(self, manager_id: int) -> Dict[str, Any]:
        async with httpx.AsyncClient() as client:
            return await self._get_json(client, f"entry/{manager_id}/")

    async def fetch_manager_picks(self, manager_id: int, event_id: int) -> Dict[str, Any]:
        async with httpx.AsyncClient() as client:
            return await self._get_json(
                client, f"entry/{manager_id}/event/{event_id}/picks/"
            )

    async def fetch_manager_history(self, manager_id: int) -> Dict[str, Any]:
        async with httpx.AsyncClient() as client:
            return await self._get_json(client, f"entry/{manager_id}/history/")

    async def fetch_event_live(self, event_id: int) -> Dict[str, Any]:
        async with httpx.AsyncClient() as client:
            return await self._get_json(client, f"event/{event_id}/live/")

    async def search_managers(self, query: str, limit: int = 10) -> List[Dict[str, Any]]:
        """Search FPL managers by team name or manager name via public search API with fallback."""
        q = query.strip()
        if not q:
            return []

        results: List[Dict[str, Any]] = []
        async with httpx.AsyncClient() as client:
            # Primary: community keyless search index (FPL Rivals)
            try:
                resp = await client.get(
                    "https://api.fplrivals.org/api/v1/search",
                    params={"q": q, "type": "manager"},
                    headers=self._headers,
                    timeout=8.0,
                )
                if resp.status_code == 200:
                    data = resp.json()
                    raw_items = (
                        data
                        if isinstance(data, list)
                        else data.get("results")
                        or data.get("managers")
                        or data.get("data")
                        or []
                    )
                    for item in raw_items[:limit]:
                        mid = item.get("id") or item.get("entry") or item.get("manager_id")
                        if not mid:
                            continue
                        results.append(
                            {
                                "manager_id": int(mid),
                                "team_name": item.get("entry_name")
                                or item.get("team_name")
                                or item.get("name")
                                or f"Team #{mid}",
                                "manager_name": item.get("player_name")
                                or item.get("manager_name")
                                or "",
                                "overall_rank": item.get("rank")
                                or item.get("overall_rank"),
                            }
                        )
                    if results:
                        return results
            except Exception as exc:
                logger.debug("External FPL manager search unavailable: %s", exc)

            # Fallback: scan top Overall league pages for partial matches
            try:
                q_lower = q.lower()
                for page in range(1, 4):
                    data = await self._get_json(
                        client,
                        f"leagues-classic/314/standings/?page_standings={page}",
                        retries=1,
                    )
                    standings = (data.get("standings") or {}).get("results") or []
                    for row in standings:
                        t_name = str(row.get("entry_name") or "")
                        p_name = str(row.get("player_name") or "")
                        if q_lower in t_name.lower() or q_lower in p_name.lower():
                            results.append(
                                {
                                    "manager_id": int(row["entry"]),
                                    "team_name": t_name,
                                    "manager_name": p_name,
                                    "overall_rank": row.get("rank"),
                                }
                            )
                            if len(results) >= limit:
                                return results
            except Exception as exc:
                logger.debug("Fallback league search failed: %s", exc)

        return results

    async def fetch_manager_squad_bundle(
        self, manager_id: int, current_event: Optional[int] = None
    ) -> Dict[str, Any]:
        """Fetch manager profile + latest gameweek picks + live GW points + chip history."""
        entry = await self.fetch_manager_entry(manager_id)
        gw = current_event or entry.get("current_event")
        picks_payload: Dict[str, Any] = {}
        history_payload: Dict[str, Any] = {}
        live_payload: Dict[str, Any] = {}

        async def _load_picks() -> None:
            nonlocal picks_payload
            if gw:
                try:
                    picks_payload = await self.fetch_manager_picks(manager_id, int(gw))
                except Exception as exc:
                    logger.warning(
                        "Could not fetch picks for manager %s GW %s: %s",
                        manager_id,
                        gw,
                        exc,
                    )

        async def _load_history() -> None:
            nonlocal history_payload
            try:
                history_payload = await self.fetch_manager_history(manager_id)
            except Exception as exc:
                logger.debug("Could not fetch history for manager %s: %s", manager_id, exc)

        async def _load_live() -> None:
            nonlocal live_payload
            if gw:
                try:
                    live_payload = await self.fetch_event_live(int(gw))
                except Exception as exc:
                    logger.debug("Could not fetch live points for GW %s: %s", gw, exc)

        await asyncio.gather(_load_picks(), _load_history(), _load_live())

        return {
            "manager_id": manager_id,
            "entry": entry,
            "current_event": gw,
            "picks_payload": picks_payload,
            "history_payload": history_payload,
            "live_payload": live_payload,
        }
