# CiteAI setup details

Follow the [quick start](README.md) for a fresh checkout. Use [the run commands](next_steps.md) after the database and packages are installed.

## Existing installations

1. Back up both PostgreSQL databases and your private upload directory.
2. Keep your existing database URLs and `UPLOAD_FOLDER` if you want to retain the existing data. Set a strong `JWT_SECRET_KEY` and update any explicit Gemini 2.5 model IDs.
3. In `backend`, run `uv sync --locked --extra models`, then `uv run --locked --extra models python init_db.py`. The initializer applies versioned migrations and is safe to rerun.
4. Run `uv run --locked --extra models python precompute_corpus.py --pdf-dir ../corpus/legal_pdfs` to add page anchors and graph relationships to the bundled corpus.
5. Replace the website's old environment setting with `CITEAI_BACKEND_URL=http://127.0.0.1:8000`. Upgrade to Node 24 and run `npm ci --no-audit`.
6. Start the API and a separate worker. Sign in again to migrate to the revocable cookie sessions.

The private upload migration assigns unique generated legacy filenames to their document records. Rows with ambiguous old file references must be repaired from your own upload records or uploaded again by the owner. When importing an existing production database, remove or disable any old demo user with a publicly known password. Fresh installs create no demo user unless explicitly requested with `python init_db.py --seed-demo` in development.

## Native PostgreSQL

Compose is optional. Provide PostgreSQL 15 or later and install pgvector on your host. Create separate main and auth databases and set both URLs in `backend/.env`. The initializer creates extensions and installs the table and full-text search definitions. A production database operator can create the extensions and run migrations using a migration credential. Use least-privilege application credentials for the API and worker.

## Windows

Use PowerShell with the same packages or use WSL. For native PowerShell, set `$env:CITEAI_DB_PASSWORD`, run `docker compose up -d --wait`, and copy the two example environment files with `Copy-Item` if they are missing. After setting the database URLs, run [the backend setup script](backend/setup_venv.ps1) from the repository. Node and npm commands are the same as on Linux. Install the Tesseract executable on `PATH` if you need OCR for scanned PDFs.

## Deployment configuration

Run Flask in production mode behind HTTPS. The frontend proxies requests to the private Flask API using `CITEAI_BACKEND_URL`. Use a separate worker process and persistent private storage accessible to both the API and worker. `FLASK_CONFIG=production` requires both database URLs and a non-default JWT secret. Secure cookies require HTTPS.

For a credentialed smoke check, start the API and worker, index the bundled corpus, and run `uv run --locked --extra models python smoke_test.py --email you@example.com` from `backend`. Add `--require-gemini` to test the configured Gemini reports with the bundled sample PDF.
