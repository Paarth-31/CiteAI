# CiteAI website

Use Node.js 24. From this directory, copy `.env.example` to `.env.local`, set `CITEAI_BACKEND_URL` to the running Flask API, and run `npm ci --no-audit` followed by `npm run dev -- --port 3000`. Next.js forwards same-origin API requests to Flask. Store provider keys only in the backend environment.

Checks: `npm test`, `npm run lint`, `npm run typecheck`, and `npm run build`. See the [repository README](../README.md) for the database and worker.
