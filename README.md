# FPL Scout — Enterprise GraphRAG AI Architecture (Capstone Portfolio)

**Course:** AI Architecture Design (MLOps MENA Academy) · **Instructor:** Eng. Sameh Amin  
**Domain:** Enterprise Fantasy Sports Analytics & Decision Advisory (Fantasy Premier League)  
**Demo Video (3–5 min):** *[Paste your Loom / YouTube / Google Drive demo link here before submitting]*

---

## Capstone Deliverables

| Deliverable | Path | Details |
| --- | --- | --- |
| **Architecture Document** | [`capstone/architecture-document.pdf`](capstone/architecture-document.pdf) | **7 pages** (Sections A–E: Framing/ADRs/PDPL, C1–C3, Data/Compaction/Latency/KV-Cache Sizing, Security/Evals/Feedback, Round 2 Hooks) |
| **Walkthrough Slide Deck** | [`capstone/walkthrough-slides.pdf`](capstone/walkthrough-slides.pdf) | **10 widescreen slides** covering the full architecture, sizing, guardrails, evals, and live PoC |
| **Editable C4 Diagrams** | [`diagrams/`](diagrams/) | Consistent component naming across [`c1-context`](diagrams/c1-context.drawio) ([SVG](diagrams/c1-context.svg)), [`c2-deployment`](diagrams/c2-deployment.drawio) ([SVG](diagrams/c2-deployment.svg)), [`c3-dual-path`](diagrams/c3-dual-path.drawio) ([SVG](diagrams/c3-dual-path.svg)), and [`neo4j-schema`](diagrams/neo4j-schema.drawio) |
| **Runnable PoC** | [`backend/`](backend/) & [`frontend/`](frontend/) | Live deployed stack (Vercel + HF Spaces + Neo4j AuraDB Free + Langfuse Cloud + GitHub Actions daily sync) |
| **Offline Evals & Release Gates** | [`backend/evals/`](backend/evals/) | 20-case golden benchmark (`fpl-graphrag-eval-v1`), deterministic + LLM-as-a-Judge evaluators, `--enforce-gates` CI check |
| **Round 2 Agentic Hooks** | [`backend/app/agent/extensions.py`](backend/app/agent/extensions.py) | Typed read-only & HITL write tool contracts, RBAC (`guest` / `manager` / `admin`), and `HITLApprovalGate` |

---

## Architecture Highlights

- **Hybrid Knowledge Graph (Neo4j 5.x):** 5 node labels (`Player`, `Team`, `Position`, `Gameweek`, `Fixture`), 6 relationships (including match-by-match `PLAYED_IN`), Lucene full-text index, and 384d cosine vector index (`sentence-transformers/all-MiniLM-L6-v2`).
- **8-Node LangGraph Workflow:** `input_guard -> squad_loader -> planner (with hybrid context compaction) -> entity_resolver -> cypher_generator <-> cypher_executor (max 3 retries) -> synthesizer -> output_guard`.
- **FPL Domain Intelligence:** Reverts Free Hit squads to `GW - 1`, tracks banked Free Transfers (1–5), ranks attackers on `xG/xA/xGI/bonus` and defenders on defensive metrics (never raw `total_points`), and evaluates the next 3 Gameweeks' fixtures.
- **Bidirectional Safeguards & Observability:** Input & Output Guardrail agents (regex + fast LLM), 3-layer read-only Cypher wall (`validate_read_only_cypher` + `EXPLAIN` + Read TX), custom LangChain 1.x Langfuse callback handler, and in-app thumbs-up/down feedback (`POST /api/feedback`).

---

## Quickstart (Local Dev)

```bash
# 1. Configure environment
cp .env.example .env

# 2. Start local Neo4j + self-hosted Langfuse
docker compose up -d

# 3. Install backend & sync FPL Knowledge Graph
cd backend && python3.12 -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"
python -m app.etl.sync

# 4. Run FastAPI backend & Next.js frontend
uvicorn app.main:app --reload --port 8000
cd ../frontend && npm install && npm run dev

# 5. Run unit tests & Langfuse eval release gates
cd ../backend
pytest -v
python -m evals.run_eval --run-name "capstone-v1" --enforce-gates
```

For the **100% Free (\$0/month) Cloud Deployment Guide** (Vercel + Hugging Face Spaces + Neo4j AuraDB Free + Langfuse Cloud + GitHub Actions), see [`docs/DEPLOY_FREE.md`](docs/DEPLOY_FREE.md).
