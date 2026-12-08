from __future__ import annotations

import hmac
from typing import Any, Dict, Optional

from fastapi import APIRouter, Header, HTTPException
from pydantic import BaseModel

from app.config import get_settings
from app.db.neo4j_client import get_neo4j_client
from app.etl.sync import run_full_sync
from app.observability.langfuse_client import check_langfuse_auth, get_langfuse_client

router = APIRouter(prefix="/api", tags=["admin"])


class SyncRequest(BaseModel):
    skip_history: bool = False
    skip_embeddings: bool = False
    include_zero_minutes: bool = False


@router.get("/health")
async def health() -> Dict[str, Any]:
    settings = get_settings()
    neo4j_ok = await get_neo4j_client().verify_connectivity()
    langfuse_ok = get_langfuse_client() is not None if settings.langfuse_enabled else False
    langfuse_auth_ok = check_langfuse_auth() if langfuse_ok else False
    return {
        "status": "ok" if neo4j_ok else "degraded",
        "llm_provider": settings.llm_provider,
        "neo4j_connected": neo4j_ok,
        "langfuse_enabled": settings.langfuse_enabled,
        "langfuse_initialized": langfuse_ok,
        "langfuse_auth_ok": langfuse_auth_ok,
        "daily_sync_enabled": settings.enable_daily_sync,
    }


@router.post("/admin/sync")
async def trigger_sync(
    req: SyncRequest = SyncRequest(),
    x_admin_key: Optional[str] = Header(default=None),
) -> Dict[str, Any]:
    """Manually or cron-triggered idempotent FPL -> Neo4j GraphRAG sync."""
    settings = get_settings()
    if settings.admin_api_key:
        if not x_admin_key or not hmac.compare_digest(
            x_admin_key, settings.admin_api_key
        ):
            raise HTTPException(status_code=401, detail="Invalid or missing X-Admin-Key header.")
    try:
        return await run_full_sync(
            skip_history=req.skip_history,
            skip_embeddings=req.skip_embeddings,
            include_zero_minutes=req.include_zero_minutes,
        )
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Sync failed: {exc}") from exc
