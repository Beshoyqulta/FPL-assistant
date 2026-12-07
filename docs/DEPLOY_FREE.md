# 100% Free ($0/month) Deployment Guide

This guide deploys the entire **FPL Scout** stack for **$0/month** with no credit card required:

- **Neo4j AuraDB Free** — Knowledge Graph (200k nodes / 400k rels)
- **Langfuse Cloud Free** — Tracing, guardrail monitoring, feedback & evals (50k obs/mo)
- **Hugging Face Spaces (Gradio SDK, 16 GB RAM Free)** — FastAPI + LangGraph + `all-MiniLM-L6-v2`
- **Vercel (Hobby Free)** — Next.js 15 Frontend
- **GitHub Actions Free** — Daily FPL sync & keep-alive

---

## Step 1 — Create Neo4j AuraDB Free
1. Sign up at [console.neo4j.io](https://console.neo4j.io) and click **Create instance → AuraDB Free**.
2. Save the generated credentials:
   - `NEO4J_URI` (looks like `neo4j+s://xxxxxxxx.databases.neo4j.io`)
   - `NEO4J_USER` (`neo4j`)
   - `NEO4J_PASSWORD`

---

## Step 2 — Create Langfuse Cloud Free
1. Sign up at [cloud.langfuse.com](https://cloud.langfuse.com), create a project (`fpl-scout`), and go to **Settings → API Keys → Create new API keys**.
2. Save:
   - `LANGFUSE_HOST` (`https://cloud.langfuse.com` or `https://us.cloud.langfuse.com`)
   - `LANGFUSE_PUBLIC_KEY` (`pk-lf-...`)
   - `LANGFUSE_SECRET_KEY` (`sk-lf-...`)

---

## Step 3 — Deploy Backend to Hugging Face Spaces (Free Gradio SDK · 16 GB RAM)
1. Go to [huggingface.co/new-space](https://huggingface.co/new-space):
   - **Space name**: `fpl-scout-api`
   - **SDK**: **Gradio** (Free!) → **Blank**
   - **Hardware**: **CPU basic · 2 vCPU · 16 GB** (Free)
   - **Visibility**: Public (or Private)
2. Clone your new Space repo and copy the backend files into it (renaming `hf_space_app.py` to `app.py` — note we keep our `app/` package inside `fpl_backend` or run via `space_app.py` so `app.py` doesn't shadow the `app/` folder!):
   ```bash
   git clone https://huggingface.co/spaces/<YOUR_HF_USER>/fpl-scout-api
   cp -r backend/app backend/evals backend/requirements.txt fpl-scout-api/
   cp backend/hf_space_app.py fpl-scout-api/space_app.py
   cd fpl-scout-api
   ```
   In your Space's `README.md` top YAML header, set `app_file: space_app.py`:
   ```yaml
   ---
   title: FPL Scout API
   sdk: gradio
   app_file: space_app.py
   ---
   ```
   Commit and push to Hugging Face (`git add . && git commit -m "Deploy FPL backend" && git push`).
3. In your HF Space → **Settings → Variables and secrets**, add these **Secrets**:
   - `LLM_PROVIDER`: `gemini` *(or `huggingface` to use HF Inference instead!)*
   - `GOOGLE_API_KEY`: your Gemini API key *(if `LLM_PROVIDER=gemini`)*
   - `GEMINI_MODEL_FAST`: `gemini-3.1-flash-lite-preview`
   - `GEMINI_MODEL_PRO`: `gemini-3.1-pro-preview`
   - `HF_TOKEN`: your Hugging Face Read/Inference token *(if `LLM_PROVIDER=huggingface`, also helps HF model downloads)*
   - `NEO4J_URI`: `neo4j+s://xxxxxxxx.databases.neo4j.io`
   - `NEO4J_USER`: `neo4j`
   - `NEO4J_PASSWORD`: your AuraDB password
   - `LANGFUSE_ENABLED`: `true`
   - `LANGFUSE_HOST`: `https://cloud.langfuse.com`
   - `LANGFUSE_PUBLIC_KEY`: `pk-lf-...`
   - `LANGFUSE_SECRET_KEY`: `sk-lf-...`
   - `ADMIN_API_KEY`: generate one with `openssl rand -hex 24`
   - `ENABLE_DAILY_SYNC`: `false` *(GitHub Actions will trigger it cleanly)*
   - `CORS_ORIGINS`: `https://<YOUR_VERCEL_APP>.vercel.app` *(update right after Step 4)*
4. Your live backend URL will be:
   `https://<YOUR_HF_USER>-fpl-scout-api.hf.space`
   Test it by opening `https://<YOUR_HF_USER>-fpl-scout-api.hf.space/api/health`.

---

## Step 4 — Deploy Frontend to Vercel (Free)
1. Push this repo to GitHub.
2. Go to [vercel.com/new](https://vercel.com/new) → Import your GitHub repo.
3. Set **Root Directory** to `frontend`.
4. Add Environment Variable:
   - `NEXT_PUBLIC_API_URL` = `https://<YOUR_HF_USER>-fpl-scout-api.hf.space`
5. Click **Deploy**. Copy your live Vercel URL (e.g. `https://fpl-scout.vercel.app`) and paste it into your HF Space's `CORS_ORIGINS` secret!

---

## Step 5 — Initial Graph Seed + Free Daily Auto-Sync
1. In your GitHub repo → **Settings → Secrets and variables → Actions**, add two repository secrets:
   - `BACKEND_URL` = `https://<YOUR_HF_USER>-fpl-scout-api.hf.space`
   - `ADMIN_API_KEY` = the exact same key you set in your HF Space
2. Go to **GitHub → Actions → Daily FPL Graph Sync → Run workflow** once to seed Neo4j AuraDB with all 675 players, fixtures, match histories, and 384-dim embeddings.
3. From then on, it runs automatically every morning at `04:00 UTC` — keeping your FPL stats fresh and preventing both AuraDB Free and your HF Space from ever going to sleep!
