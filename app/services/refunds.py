"""Refund bookkeeping.

When a booking is cancelled a refund is calculated from its price and the
applicable notice tier, then written to the refund ledger with a processed
status. Amounts are stored in whole cents.
"""
from datetime import datetime, timezone

from sqlalchemy.orm import Session

from ..models import Booking, RefundLog


def log_refund(db: Session, booking: Booking, percent: int) -> RefundLog:
    # half-cents round up: (price_cents * percent + 50) // 100
    # e.g. 50% of 1001 = (1001 * 50 + 50) // 100 = 50100 // 100 = 501
    amount_cents = (booking.price_cents * percent + 50) // 100
    entry = RefundLog(
        booking_id=booking.id,
        amount_cents=amount_cents,
        status="processed",
        processed_at=datetime.now(timezone.utc),
    )
    db.add(entry)
    db.flush()
    db.refresh(entry)
    return entry
