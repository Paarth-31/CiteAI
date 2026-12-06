# Run CiteAI locally

Complete the [quick start](README.md) first. Start the database from the repository root with `docker compose up -d --wait`. Use an existing PostgreSQL service if your backend environment points to it.

## Terminal 1 · Flask API

```bash
cd backend
uv run --locked --extra models flask --app manage run --host 127.0.0.1 --port 8000
```

## Terminal 2 · OCR and indexing worker

```bash
cd backend
uv run --locked --extra models flask --app manage worker
```

## Terminal 3 · Next.js

```bash
cd website
npm ci --no-audit
npm run dev -- --port 3000
```

Open [localhost:3000](http://localhost:3000). If a document stays queued, check that the worker uses the same database and private upload folder as Flask.
