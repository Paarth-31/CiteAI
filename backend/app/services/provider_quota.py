"""Atomic per-hour request ceilings shared by all API workers."""
from datetime import datetime, timedelta, timezone

from sqlalchemy import text

from ..extensions import db


def take_request(scope: str, maximum: int) -> bool:
    if maximum < 1:
        return False
    period = datetime.now(timezone.utc).replace(minute=0, second=0, microsecond=0)
    count = db.session.scalar(text("""
        INSERT INTO provider_usage(scope, period) VALUES (:scope, :period)
        ON CONFLICT (scope, period) DO UPDATE SET requests = provider_usage.requests + 1
        WHERE provider_usage.requests < :maximum
        RETURNING requests
    """), {"scope": scope, "period": period, "maximum": maximum})
    if count == 1:
        db.session.execute(text("DELETE FROM provider_usage WHERE period < :cutoff"), {
            "cutoff": period - timedelta(days=2),
        })
    db.session.commit()
    return count is not None
