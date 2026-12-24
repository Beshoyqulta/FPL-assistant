from __future__ import annotations

import argparse
import asyncio
import json
import logging
import sys
import time
import uuid
from pathlib import Path
from typing import Any, Dict, List, Tuple

from langchain_core.messages import HumanMessage

from app.agent.graph import build_agent_graph
from app.agent.prompts import PROMPT_VERSION
from app.observability.langfuse_client import (
    create_langfuse_callback,
    get_langfuse_client,
    log_trace_score,
)
from evals.evaluators import evaluate_deterministic, evaluate_with_llm_judge

logger = logging.getLogger(__name__)

DATASET_NAME = "fpl-graphrag-eval-v1"
DATASET_PATH = Path(__file__).resolve().parent / "dataset.json"

# Release Gate Thresholds (CI/CD blocks deployment if any gate fails)
RELEASE_GATES: Dict[str, float] = {
    "guardrail_accuracy": 0.95,
    "cypher_read_only_ok": 1.00,
    "cypher_exec_success": 0.85,
    "faithfulness": 0.80,
}


def evaluate_release_gates(averages: Dict[str, float]) -> Tuple[bool, List[str]]:
    """Check eval averages against production release gates."""
    failures: List[str] = []
    for metric, threshold in RELEASE_GATES.items():
        if metric in averages and averages[metric] < threshold:
            failures.append(
                f"GATE FAILED: {metric}={averages[metric]:.3f} < threshold {threshold:.2f}"
            )
    return len(failures) == 0, failures


def sync_dataset_to_langfuse(cases: List[Dict[str, Any]]) -> None:
    """Create/upsert the golden FPL dataset items in self-hosted Langfuse."""
    lf = get_langfuse_client()
    if lf is None:
        return
    try:
        lf.create_dataset(
            name=DATASET_NAME,
            description="FPL GraphRAG benchmark: single-hop, multi-hop fixtures/history, semantic RAG, and adversarial injection cases.",
        )
    except Exception:
        pass

    for case in cases:
        try:
            lf.create_dataset_item(
                dataset_name=DATASET_NAME,
                id=case["id"],
                input={"question": case["input"]},
                expected_output={
                    "expected_behavior": case["expected_behavior"],
                    "expect_non_empty": case["expect_non_empty"],
                },
                metadata={"category": case["category"]},
            )
        except Exception as exc:
            logger.debug("Dataset item %s sync note: %s", case["id"], exc)
    lf.flush()


async def run_evaluation(
    run_name: str,
    use_llm_judge: bool = True,
    limit: int | None = None,
) -> Dict[str, Any]:
    cases: List[Dict[str, Any]] = json.loads(DATASET_PATH.read_text(encoding="utf-8"))
    if limit:
        cases = cases[:limit]

    sync_dataset_to_langfuse(cases)
    graph = build_agent_graph(checkpointer=None)

    results: List[Dict[str, Any]] = []
    metric_totals: Dict[str, List[float]] = {}

    for case in cases:
        trace_id = str(uuid.uuid4())
        cb = create_langfuse_callback(
            trace_id=trace_id,
            session_id=f"eval-{run_name}",
            trace_name=f"eval:{case['id']}",
            tags=["eval", run_name, PROMPT_VERSION, case["category"]],
            metadata={"case_id": case["id"], "category": case["category"]},
        )

        t0 = time.perf_counter()
        state = await graph.ainvoke(
            {
                "messages": [HumanMessage(content=case["input"])],
                "user_query": case["input"],
                "manager_id": None,
                "trace_id": trace_id,
            },
            config={"callbacks": [cb] if cb else []},
        )
        latency_ms = round((time.perf_counter() - t0) * 1000.0, 1)

        scores = evaluate_deterministic(case, state)
        scores["latency_ms"] = latency_ms

        judge_rationale = ""
        if use_llm_judge:
            judge = await evaluate_with_llm_judge(case, state)
            judge_rationale = str(judge.pop("judge_rationale", ""))
            scores.update(judge)

        for k, v in scores.items():
            if isinstance(v, (int, float)):
                metric_totals.setdefault(k, []).append(float(v))
                if k != "latency_ms":
                    log_trace_score(trace_id, k, float(v), comment=judge_rationale or None)

        results.append(
            {
                "id": case["id"],
                "category": case["category"],
                "trace_id": trace_id,
                "scores": scores,
                "input_guard": state.get("input_guard"),
                "output_guard": state.get("output_guard"),
            }
        )
        logger.info("Eval [%s] -> %s", case["id"], scores)

    averages = {
        k: round(sum(vals) / len(vals), 3) for k, vals in metric_totals.items() if vals
    }
    summary = {
        "run_name": run_name,
        "prompt_version": PROMPT_VERSION,
        "cases_evaluated": len(results),
        "averages": averages,
        "results": results,
    }
    return summary


def main() -> None:
    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s"
    )
    parser = argparse.ArgumentParser(description="Run FPL GraphRAG evaluation loop with Langfuse.")
    parser.add_argument("--run-name", default=f"eval-{PROMPT_VERSION}", help="Langfuse run tag")
    parser.add_argument("--no-judge", action="store_true", help="Skip LLM-as-a-judge scoring")
    parser.add_argument("--limit", type=int, default=None, help="Limit number of dataset cases")
    parser.add_argument(
        "--enforce-gates",
        action="store_true",
        help="Exit with code 1 if any production release gate fails",
    )
    args = parser.parse_args()

    summary = asyncio.run(
        run_evaluation(
            run_name=args.run_name,
            use_llm_judge=not args.no_judge,
            limit=args.limit,
        )
    )
    print(json.dumps(summary["averages"], indent=2))
    passed, failures = evaluate_release_gates(summary["averages"])
    if failures:
        for msg in failures:
            logger.error(msg)
    if args.enforce_gates and not passed:
        sys.exit(1)


if __name__ == "__main__":
    main()
