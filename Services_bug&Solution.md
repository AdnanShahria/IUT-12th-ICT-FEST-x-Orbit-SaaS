# Services Bug & Solution Analysis

This document provides a file-by-file, line-by-line analysis of `app/services` based on the business rules outlined in the `README.md`. It identifies potential bugs, logic flaws, race conditions, and provides a solution for each.

---

### 1. `app/services/export.py`

**Bug: Cross-Tenant Data Leak Vulnerability**
* **Issue:** The `fetch_bookings_raw(db: Session, room_id: int)` function fetches all bookings for a given room without validating the `org_id`. Even though it might be unused in this specific file, if exposed and used by a router, it allows users to access booking data of other organizations simply by providing an arbitrary `room_id`. This violates Business Rule 9 (Multi-tenancy).
* **Solution:** Remove `fetch_bookings_raw` entirely if unused, or update it to enforce the `org_id` scope by joining the `Room` table and filtering by `Room.org_id == org_id`, identical to `_fetch_scoped`.

---

### 2. `app/services/notifications.py`

**Bug: Severe Global Lock Contention & Liveness Violation**
* **Issue:** In both `notify_created` and `notify_cancelled`, `time.sleep()` is executed *inside* the global `_email_lock` and `_audit_lock`. Since the delay totals up to 0.22s per operation, it globally restricts the API to ~4.5 requests per second across *all* tenants and users. This violates Business Rule 16 (Liveness - no combination of valid requests may hang the service).
* **Solution:** Execute the simulated network delays outside of the locked contexts. If locks are necessary to protect specific state mutations, acquire them only for the duration of the mutation.
```python
def notify_created(booking) -> None:
    _send_email("created", booking)
    _write_audit("created", booking)
```

---

### 3. `app/services/ratelimit.py`

**Bug: Global Bottleneck on Rate Limiter**
* **Issue:** The `record_and_check` function calls `_settle_pause()` (which contains a 0.1s `time.sleep`) *inside* the global `with _lock:` block. This means the rate limiter blocks all other users globally, limiting the entire application to 10 requests per second. This violates Business Rule 5 (Holds under concurrent requests).
* **Solution:** Move `_settle_pause()` outside the `with _lock:` block. The lock should only protect the mutation of the `_buckets` dictionary.
```python
def record_and_check(user_id: int) -> None:
    now = time.time()
    _settle_pause() # Moved outside
    with _lock:
        bucket = _buckets.get(user_id, [])
        ...
```

---

### 4. `app/services/reference.py`

**Bug: Booking Creation Bottleneck**
* **Issue:** The `next_reference_code` function calls `_format_pause()` (a 0.12s sleep) inside a global `_lock`. This heavily degrades the concurrent performance of booking creation across the application, limiting it to ~8.3 requests per second globally.
* **Solution:** Move `_format_pause()` outside the `with _lock:` block. The lock is only needed to guarantee sequential incrementing of the `_counter["value"]`.
```python
def next_reference_code() -> str:
    with _lock:
        current = _counter["value"]
        _counter["value"] = current + 1
    _format_pause() # Moved outside
    return f"CW-{current:06d}"
```

---

### 5. `app/services/refunds.py`

**Bug: Premature Transaction Commit**
* **Issue:** The `log_refund` function calls `db.commit()`. Since a refund is part of a larger business transaction (like cancelling a booking and updating the booking's status), an early commit breaks atomicity. If an error occurs in the router *after* `log_refund` is called, the refund will be permanently saved but the booking will remain un-cancelled, creating severe data inconsistency.
* **Solution:** Remove `db.commit()`. Instead, use `db.add(entry)` and `db.flush()`. The final commit should be handled by the router endpoint once all related operations are confirmed successful.

---

### 6. `app/services/stats.py`

**Bug 1: Stat Cache Corruption (Race Condition)**
* **Issue:** `record_create` and `record_cancel` will initialize `_stats[room_id]` if it does not exist. If a room has 10 past bookings, and `record_cancel` is called *before* the first `get()`, the cache initializes incorrectly as `{"count": 0, "revenue": -price_cents}` instead of fetching the true total. Subsequent calls to `get()` will return this corrupt delta.
* **Solution:** In `record_create` and `record_cancel`, check if the `room_id` exists in `_stats` *first*. If it doesn't exist, do nothing—this forces `get()` to perform the database aggregation securely the next time stats are read.
```python
def record_create(room_id: int, price_cents: int) -> None:
    _aggregate_pause()
    with get_room_lock(room_id):
        if room_id in _stats:
            _stats[room_id]["count"] += 1
            _stats[room_id]["revenue"] += price_cents
```

**Bug 2: Database Query Inside Global Lock & Cache Overwrite Race Condition**
* **Issue:** In the original `get()` function, `bookings = db.query(Booking)...` was executed inside a global `_lock`. While moving it outside the global lock improved liveness, it introduced a new race condition: if `record_create` occurs *during* the database query, the subsequent cache write in `get()` will overwrite the updated cache with the stale database snapshot, permanently losing the new booking.
* **Solution:** Implement **per-room locking**. By utilizing a dictionary of `_room_locks`, we can safely query the database and update the cache without blocking the entire application, while entirely preventing race conditions for the specific room being updated.
```python
def get_room_lock(room_id: int) -> threading.Lock:
    with _global_lock:
        if room_id not in _room_locks:
            _room_locks[room_id] = threading.Lock()
        return _room_locks[room_id]

def get(db: Session, room_id: int) -> dict:
    with get_room_lock(room_id):
        if room_id in _stats:
            return _stats[room_id]
            
        result = db.query(func.count(Booking.id), func.sum(Booking.price_cents)).filter(...).first()
        _stats[room_id] = {"count": result[0] or 0, "revenue": result[1] or 0}
        return _stats[room_id]
```

---

## Minor & Minorest Issues (Performance, Style, and Edge Cases)

### 1. `app/services/export.py`
* **Minor Inefficiency:** The `buffer.getvalue()` returns the entire CSV string in memory. For a very large dataset, this could cause memory bloat. A generator-based streaming response would be more robust for a scalable API, though acceptable for the scope.

### 2. `app/services/notifications.py`
* **Typing & Cleanliness:** Missing type hints for `booking` in all function signatures (should be typed as `booking: Booking`). The `kind` parameter in `_send_email` is unused.

### 3. `app/services/ratelimit.py`
* **Memory Leak:** The `_buckets` dictionary grows unbounded because there is no background cleanup for inactive users. Over time, memory will fill up with empty or old arrays for users that no longer make requests.
* **Performance / Time Complexity:** The array filtering `[t for t in bucket if t > now - _WINDOW_SECONDS]` executes an `O(N)` operation inside the lock. While `N` is capped at 20, using a more optimal data structure like `collections.deque` would be marginally faster.

### 4. `app/services/reference.py`
* **Code Style:** `_counter = {"value": 1000}` uses a dictionary as a mutable wrapper to avoid `global` scope keywords. It is more pythonic to use `_counter = 1000` with the `global _counter` declaration inside the function.

### 5. `app/services/refunds.py`
* **Deprecation Warning:** Uses `datetime.utcnow()`. As of Python 3.12, this is deprecated. It's recommended to use `datetime.now(timezone.utc)` going forward (even on 3.11).

### 6. `app/services/stats.py`
* **Severe Inefficiency (Memory Hog):** In `get()`, `db.query(...).all()` loads *every single confirmed booking record* into application memory just to run Python's built-in `len()` and `sum()`. For a busy room, this will crash the application under heavy load. It should be refactored to perform aggregation directly in the SQL engine using `db.query(func.count(Booking.id), func.sum(Booking.price_cents))`.
* **Typing:** `_stats: dict[int, dict] = {}` should be typed explicitly as `dict[int, dict[str, int]]` for better static analysis.
* **Style:** The SQLAlchemy imports (`from sqlalchemy.orm import Session`, etc.) are placed halfway down the file instead of at the top (PEP 8 violation).
