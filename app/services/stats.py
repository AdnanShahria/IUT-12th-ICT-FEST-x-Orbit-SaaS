"""Live per-room booking statistics.

Confirmed-booking counts and revenue are tracked incrementally so the stats
endpoint can serve them without re-aggregating the whole booking table.
"""
import threading
import time

from sqlalchemy.orm import Session
from sqlalchemy import func
from ..models import Booking

_stats: dict[int, dict[str, int]] = {}
_room_locks: dict[int, threading.Lock] = {}
_global_lock = threading.Lock()

def get_room_lock(room_id: int) -> threading.Lock:
    with _global_lock:
        if room_id not in _room_locks:
            _room_locks[room_id] = threading.Lock()
        return _room_locks[room_id]

def _aggregate_pause() -> None:
    time.sleep(0.1)


def record_create(room_id: int, price_cents: int) -> None:
    _aggregate_pause()
    with get_room_lock(room_id):
        if room_id in _stats:
            _stats[room_id]["count"] += 1
            _stats[room_id]["revenue"] += price_cents


def record_cancel(room_id: int, price_cents: int) -> None:
    _aggregate_pause()
    with get_room_lock(room_id):
        if room_id in _stats:
            _stats[room_id]["count"] = max(0, _stats[room_id]["count"] - 1)
            _stats[room_id]["revenue"] -= price_cents


def get(db: Session, room_id: int) -> dict[str, int]:
    with get_room_lock(room_id):
        if room_id in _stats:
            return _stats[room_id]
            
        result = db.query(
            func.count(Booking.id),
            func.sum(Booking.price_cents)
        ).filter(
            Booking.room_id == room_id,
            Booking.status == "confirmed"
        ).first()
        
        count = result[0] if result and result[0] is not None else 0
        revenue = result[1] if result and result[1] is not None else 0
        
        _stats[room_id] = {
            "count": count,
            "revenue": revenue
        }
        return _stats[room_id]
