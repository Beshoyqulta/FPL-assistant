from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from typing import AsyncIterator

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.cron import CronTrigger
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.agent.graph import get_agent_runtime
from app.config import get_settings
from app.db.neo4j_client import get_neo4j_client
from app.etl.sync import run_full_sync
from app.routers import admin, chat, feedback, squad

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    settings = get_settings()
    runtime = get_agent_runtime()
    await runtime.startup()

    scheduler: AsyncIOScheduler | None = None
    if settings.enable_daily_sync:
        scheduler = AsyncIOScheduler(timezone="UTC")
        scheduler.add_job(
            run_full_sync,
            CronTrigger(
                hour=settings.daily_sync_hour_utc,
                minute=settings.daily_sync_minute_utc,
                timezone="UTC",
            ),
            id="daily_fpl_graph_sync",
            replace_existing=True,
        )
        scheduler.start()
        logger.info(
            "Daily FPL sync scheduled at %02d:%02d UTC.",
            settings.daily_sync_hour_utc,
            settings.daily_sync_minute_utc,
        )

    try:
        yield
    finally:
        if scheduler is not None:
            scheduler.shutdown(wait=False)
        await runtime.shutdown()
        await get_neo4j_client().close()


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(
        title="FPL GraphRAG Assistant API",
        version="0.1.0",
        lifespan=lifespan,
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origin_list,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    app.include_router(admin.router)
    app.include_router(chat.router)
    app.include_router(squad.router)
    app.include_router(feedback.router)
    return app


app = create_app()
