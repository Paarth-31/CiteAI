"""Apply numbered schema migrations to each PostgreSQL database."""
from pathlib import Path

from sqlalchemy import text

from ..extensions import db

_DIRECTORY = Path(__file__).resolve().parents[2] / "migrations"


def apply_migrations() -> None:
    for bind, folder in (("auth", "auth"), (None, "main")):
        with db.engines[bind].begin() as connection:
            connection.execute(text("SELECT pg_advisory_xact_lock(373328493)"))
            connection.execute(text("""
                CREATE TABLE IF NOT EXISTS citeai_schema_migrations (
                    version text PRIMARY KEY,
                    applied_at timestamptz NOT NULL DEFAULT now()
                )
            """))
            applied = set(connection.scalars(text("SELECT version FROM citeai_schema_migrations")))
            for path in sorted((_DIRECTORY / folder).glob("*.sql")):
                if path.stem in applied:
                    continue
                connection.exec_driver_sql(path.read_text(encoding="utf-8"))
                connection.execute(
                    text("INSERT INTO citeai_schema_migrations(version) VALUES (:version)"),
                    {"version": path.stem},
                )
                print(f"  Applied {folder}/{path.name}")
