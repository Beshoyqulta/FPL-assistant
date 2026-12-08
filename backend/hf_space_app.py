"""Hugging Face Spaces (Gradio / ZeroGPU compatible) entrypoint.

Copy this file as `space_app.py` in your HF Space (with `app_file: space_app.py` in README.md)
alongside `requirements.txt`, `app/`, and `evals/`.
Uses `gradio.Server` (FastAPI subclass with native ZeroGPU support) when available,
and falls back to attaching routes onto the FastAPI app returned by `demo.launch()`.
"""
from __future__ import annotations

import os

os.environ.setdefault("CHECKPOINT_DB_PATH", "/tmp/checkpoints.sqlite")
os.environ.setdefault("GRADIO_SSR_MODE", "false")

try:
    import spaces  # Must be imported before torch/transformers on HF ZeroGPU Spaces

    gpu_decorator = spaces.GPU
except Exception:

    def gpu_decorator(fn):  # type: ignore[misc]
        return fn


import gradio as gr  # noqa: E402
from fastapi.middleware.cors import CORSMiddleware  # noqa: E402

from app.config import get_settings  # noqa: E402
from app.main import create_app  # noqa: E402
from app.routers import admin, chat, feedback, squad  # noqa: E402

try:
    from gradio import Server as GradioServer
except ImportError:
    GradioServer = None


if GradioServer is not None:
    settings = get_settings()
    app = GradioServer(title="FPL Scout API")
    app.add_middleware(
        CORSMiddleware,
        allow_origins=list(set(settings.cors_origin_list + ["*"])),
        allow_credentials=False,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    app.include_router(admin.router)
    app.include_router(chat.router)
    app.include_router(squad.router)
    app.include_router(feedback.router)

    @app.get("/")
    async def root() -> dict:
        return {
            "service": "FPL Scout API",
            "status": "online",
            "endpoints": ["/api/health", "/api/squad/{id}", "/api/chat/stream"],
        }

    @app.api(name="status")
    @gpu_decorator
    def _status_check() -> str:
        return "FPL Scout API is online."

    if __name__ == "__main__":
        app.launch()
else:
    @gpu_decorator
    def _status_check() -> str:
        return "FPL Scout API is online."

    with gr.Blocks(title="FPL Scout API") as demo:
        gr.Markdown(
            "# FPL Scout API\n"
            "Backend is running. Endpoints: `/api/health`, `/api/squad/{id}`, `/api/chat/stream`."
        )
        btn = gr.Button("Check Status")
        out = gr.Textbox(label="Status", value="Ready")
        btn.click(fn=_status_check, outputs=out)

    launched_app, _, _ = demo.launch(prevent_thread_lock=True)
    api_app = create_app()
    api_routes = [
        r for r in api_app.router.routes if getattr(r, "path", "").startswith("/api")
    ]
    launched_app.router.routes[:0] = api_routes
    demo.block_thread()
