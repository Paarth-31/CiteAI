# CiteAI API and worker

See the [repository quick start](../README.md#quick-start). Install with `uv sync --locked --extra models`. Database changes go in `migrations/auth` or `migrations/main` and are applied by `python init_db.py`.

## API contracts

The browser uses same-origin HttpOnly session cookies. State-changing requests send the corresponding `csrf_access_token` or `csrf_refresh_token` cookie value in `X-CSRF-TOKEN`. Command-line clients may send `client: "cli"` to `POST /api/auth/login` to receive bearer tokens. Send the refresh token to `POST /api/auth/logout` to revoke the session.

- `POST /api/documents/upload` accepts a PDF. Use the returned owner-protected `fileUrl` to view it.
- `POST /api/ocr/process/<document_id>` queues full analysis, and `POST /api/documents/<document_id>/add-to-db` queues indexing. Poll `GET /api/documents/jobs/<job_id>` for status and result.
- `POST /api/ocr/query/<document_id>` takes `query`, `mode` (`vector`, `graph`, or `hybrid`), optional history, and `use_gemini: true` with `consent: true` for generation. The default is local retrieval.
- `GET /api/ocr/internal-analysis/<document_id>` retrieves available analysis. Send a separate POST with `consent: true` to generate the Gemini report.
- `POST /api/cite-violations` accepts a multipart `file` and `consent=true`. It enforces upload and page limits before sending the PDF to Gemini.
- `GET /health` reports service status and loaded encoders. Run `flask --app manage check-gemini` for an explicit provider check.

## Data model

PostgreSQL stores shared and owner-scoped passages. The indexer writes stable page-relative evidence IDs, case aliases, and bounded evidence relationships. Local document storage uses server-generated keys. The worker claims queued jobs using row and advisory locks. An interrupted worker job can be recovered after ten minutes. Failed file cleanup can be retried while the document stays unavailable through the API.

The example SQL schema documents the original tables. Use the initializer and numbered migrations to build a current database.
