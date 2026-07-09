"""Side effects that accompany booking lifecycle events.

Each booking change sends a (simulated) notification email and appends an
audit-log entry. Both resources are guarded by locks so their output stays
consistent when many requests are processed at once.
"""
import threading
import time

_email_lock = threading.Lock()
_audit_lock = threading.Lock()


from ..models import Booking

def _send_email(kind: str, booking: Booking) -> None:
    # Simulated SMTP round-trip.
    time.sleep(0.12)


def _write_audit(kind: str, booking: Booking) -> None:
    # Simulated audit-log formatting/flush.
    time.sleep(0.1)


def notify_created(booking: Booking) -> None:
    def _task():
        with _email_lock:
            _send_email("created", booking)
            with _audit_lock:
                _write_audit("created", booking)
    threading.Thread(target=_task).start()


def notify_cancelled(booking: Booking) -> None:
    def _task():
        with _email_lock:
            _send_email("cancelled", booking)
            with _audit_lock:
                _write_audit("cancelled", booking)
    threading.Thread(target=_task).start()
