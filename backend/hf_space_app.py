"""Hugging Face Spaces (Free Gradio SDK) entrypoint.

Copy this file as `space_app.py` in your Gradio Space (with `app_file: space_app.py` in README.md) alongside `requirements.txt`, `app/`, and `evals/`.
It serves all FastAPI routes (`/api/chat/stream`, `/api/squad/...`, `/api/health`, etc.)
and mounts a lightweight status page at `/` so HF Spaces detects a healthy Gradio Space.
"""
from __future__ import annotations

import os

import gradio as gr
import uvicorn

os.environ.setdefault("CHECKPOINT_DB_PATH", "/tmp/checkpoints.sqlite")

from app.main import app as fastapi_app  # noqa: E402

with gr.Blocks(title="FPL Scout API") as demo:
    gr.Markdown(
        "# FPL Scout API\n"
        "Backend is running. Endpoints: `/api/health`, `/api/squad/{id}`, `/api/chat/stream`."
    )

app = gr.mount_gradio_app(fastapi_app, demo, path="/")

if __name__ == "__main__":
    uvicorn.run(app, host="0.0.0.0", port=int(os.environ.get("PORT", "7860")))
