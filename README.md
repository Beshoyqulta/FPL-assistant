# FPL GraphRAG Assistant

A Fantasy Premier League decision assistant powered by **Neo4j GraphRAG**, **LangGraph Text-to-Cypher**, **Google Gemini**, **Input/Output Prompt-Injection Guardrails**, **self-hosted Langfuse tracing & eval loop**, **FastAPI**, and **Next.js**.

## Quickstart

### 1. Configure Environment
```bash
cp .env.example .env
# Add your GOOGLE_API_KEY in .env
```

### 2. Start Neo4j + Self-Hosted Langfuse
```bash
docker compose up -d
```
- **Neo4j Browser**: http://localhost:7474 (`neo4j` / `fplgraphpass`)
- **Langfuse UI**: http://localhost:3001 (`admin@fpl.local` / `fpladmin123`)

### 3. Install Backend & Sync FPL Knowledge Graph
```bash
cd backend
python3.12 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"

# Run initial FPL -> Neo4j sync (bootstrap, fixtures, player match history, Gemini embeddings)
python -m app.etl.sync
```

### 4. Start FastAPI Backend (with Daily Scheduled Sync)
```bash
uvicorn app.main:app --reload --port 8000
```

### 5. Start Next.js Dashboard Frontend
```bash
cd frontend
npm install
npm run dev
```
Open http://localhost:3000.

### 6. Run the Langfuse Evaluation Loop
```bash
cd backend
source .venv/bin/activate
python -m evals.run_eval --run-name "baseline-v1"
```
Inspect traces, Cypher retry counts, guardrail block rates, and Gemini LLM-as-a-Judge scores in Langfuse at http://localhost:3001.

### 7. Run Unit Tests
```bash
cd backend
pytest
```
