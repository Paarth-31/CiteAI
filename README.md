# CiteAI

CiteAI is a research workspace for Indian judgments. Upload a PDF to extract its text, inspect its citations, and query a shared legal corpus alongside your own documents. The app uses Flask, PostgreSQL with pgvector, and Next.js.

## Quick start

Use Python 3.12, [uv](https://docs.astral.sh/uv/getting-started/installation/), Node.js 24, Docker Compose, and Tesseract if you need scanned PDFs. Run the commands from the repository root in Bash or WSL.

```bash
export CITEAI_DB_PASSWORD="$(openssl rand -hex 16)"
docker compose up -d --wait
cp -n backend/.env.example backend/.env
cp -n website/.env.example website/.env.local
```

In `backend/.env`, use the generated database password in both database URLs and set a random `JWT_SECRET_KEY` of at least 32 characters. Generate one with `openssl rand -hex 32`. The compose database is bound to loopback port 55432 by default. Keep the two environment files private.

```bash
cd backend
uv sync --locked --extra models
uv run --locked --extra models python init_db.py
uv run --locked --extra models python precompute_corpus.py --pdf-dir ../corpus/legal_pdfs
```

The indexer keeps unchanged embeddings and archives legacy duplicate editions in the database as superseded. Allow a few minutes for the initial corpus run and model downloads. See [setup details](SETUP_README.md) for an existing database and Windows instructions.

Start the API, background worker, and website in [separate terminals](next_steps.md). Open [CiteAI](http://localhost:3000) and register your account.

## Gemini and Indian Kanoon

Local extraction, search, and evidence retrieval work without provider keys. To enable Gemini answers and reports, set `GEMINI_API_KEY` in **`backend/.env`**. A current authorized Google AI Studio key for the project can be reused. Google rejects unrestricted standard API keys. If yours is unrestricted or exposed, create an auth key in Google AI Studio. Replacing the model ID alone does not rotate the key. [Google Gemini API keys](https://aistudio.google.com/docs/api-key)

The defaults are `GEMINI_MODEL=gemini-3.8-flash` and `GEMINI_FALLBACK_MODEL=gemini-3.5-flash-lite`. Update any explicit old 2.5 model values in `backend/.env`. The frontend has no separate Gemini key. After editing the backend environment, restart Flask and the worker. Verify the configured model access with:

```bash
cd backend
uv run --locked flask --app manage check-gemini
```

That command sends a short synthetic prompt to each configured model. Research chat asks before sending selected excerpts to Gemini. Cite Violations asks before sending the full PDF. Provider request counts are capped per account. [Gemini model deprecations](https://aistudio.google.com/docs/deprecations)

Set `INDIAN_KANOON_API_TOKEN` in the same backend file for external legal search. If you previously used the token embedded in the old website routes, revoke it with Indian Kanoon and enter the replacement. The removed value remains in old Git revisions. Do not use the old token.

## Research workflow

1. Upload a judgment and wait for its queued analysis job.
2. Use **Source Network** to inspect citation mentions in the upload.
3. Open **Research chat** and select vector-only, graph-only, or hybrid retrieval. Compare vector and hybrid on the same question.
4. Select a reference to inspect its passage, PDF page, and graph path. Local mode shows extracted passages. Gemini mode returns claims tied to validated passage IDs.
5. Use **Logic Analysis** to review deterministic signals or choose to generate a Gemini report from selected excerpts.

The site labels similarity as a retrieval score. Review signals and graph interpretations should be checked against the cited passages before drawing conclusions.

## Verification

```bash
python3 tools/check_secrets.py
(cd backend && uv run --locked pytest -q)
(cd website && npm test && npm run lint && npm run typecheck && npm run build)
```

See the [evaluation](eval/README.md) for the reproducible 111-question comparison, and the [backend reference](backend/README.md) for the API contracts.
