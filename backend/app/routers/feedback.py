from __future__ import annotations

from typing import Optional

from fastapi import APIRouter
from pydantic import BaseModel, Field

from app.observability.langfuse_client import log_trace_score

router = APIRouter(prefix="/api/feedback", tags=["feedback"])


class FeedbackRequest(BaseModel):
    trace_id: str = Field(..., min_length=1)
    score: float = Field(..., ge=0.0, le=1.0, description="1.0 for thumbs up, 0.0 for thumbs down")
    comment: Optional[str] = Field(default=None, max_length=1000)


@router.post("")
async def submit_feedback(req: FeedbackRequest) -> dict:
    """Log user thumbs-up/down feedback onto the Langfuse trace for the eval loop."""
    logged = log_trace_score(
        trace_id=req.trace_id,
        name="user_feedback",
        value=req.score,
        comment=req.comment,
    )
    return {"status": "ok", "logged_to_langfuse": logged, "trace_id": req.trace_id}
