# Routers Bug & Solution Report

After a detailed line-by-line review of the `app/routers/` files against the provided business rules and API contract, the following bugs and architectural issues were identified.

## 1. Database Lock Contention (Liveness Violation)
**File:** `app/routers/bookings.py` (Functions `create_booking` and `cancel_booking`)
**Bug:** The endpoints acquire an exclusive SQLite write lock (`BEGIN IMMEDIATE`) at the very beginning of the function. Subsequently, they execute several validation and bookkeeping functions (`_has_conflict`, `_check_quota`, `_settlement_pause`, and `ratelimit.record_and_check`) that contain artificial delays (`time.sleep()`). By holding the global write lock during these delays (totaling over 0.3 seconds per request), concurrent write operations are blocked. Under moderate load, requests will queue up, exceed SQLite's default 5-second lock timeout, and crash with "database is locked" HTTP 500 errors. This violates Business Rule 16 ("no combination of concurrent valid requests may hang the service").
**Solution:** Move the functions that induce sleeps OUTSIDE of the `BEGIN IMMEDIATE` critical section. You should only acquire the `BEGIN IMMEDIATE` lock right before querying the database for conflicts/quota and performing the actual inserts/updates. Rate limiting should also be checked outside the transaction since it relies on its own in-memory locks.

## 2. Early Transaction Commit in Registration (Race Condition)
**File:** `app/routers/auth.py` (Function `register`)
**Bug:** When registering a new organization, the function creates the `Organization` record and immediately calls `db.commit()`. This prematurely ends the `BEGIN IMMEDIATE` transaction and releases the global write lock. The subsequent check for duplicate usernames (`db.query(User).filter(...)`) happens without the lock. If two requests register the same username for the same new organization concurrently, both can read `existing is None` and insert the user, resulting in duplicate usernames and violating Business Rule 15.
**Solution:** Change `db.commit()` to `db.flush()` on line 34 when creating the organization. This saves the record and retrieves its new ID while keeping the transaction open and the write lock held until the user is successfully created and the final commit happens.

## 3. Room Stats Cache Desync on Restart
**File:** `app/routers/bookings.py` (Functions `create_booking` and `cancel_booking`)
**Bug:** After creating or cancelling a booking, the code calls `stats.record_create` and `stats.record_cancel` to incrementally update in-memory room statistics. However, if the server restarts, the in-memory cache is empty. Calling these `record_*` methods directly will initialize the room's stats to `0` (or `1`), ignoring all pre-existing bookings in the database. This causes `GET /rooms/{id}/stats` to return inaccurate historical numbers, violating Business Rule 14.
**Solution:** Explicitly call `stats.get(db, room.id)` right before calling `stats.record_create` and `stats.record_cancel`. This forces the statistics cache to lazily initialize from the database if it hasn't been loaded yet, ensuring the incremental updates are applied to the correct historical base.

## 4. Refresh Token Race Condition and Persistence
**File:** `app/routers/auth.py` (Function `refresh`)
**Bug:** To enforce single-use refresh tokens (Rule 8), the `refresh` endpoint checks and adds the token's JTI to an in-memory set (`_used_refresh_jtis`). Because `refresh` runs synchronously in FastAPI's thread pool, the `if jti in ...` check and subsequent `.add()` are not thread-safe. Concurrent requests using the same refresh token could bypass the check. Additionally, because the set is in-memory, restarting the server resets the list of used tokens, allowing old, previously used refresh tokens to be reused.
**Solution:** Wrap the check and add operations in a `threading.Lock()` to prevent the race condition. For a robust production fix to the persistence issue, store used refresh token JTIs in the database instead of memory.

## 5. Early Commit in Cancel Booking (Race Condition)
**File:** `app/routers/bookings.py` (Function `cancel_booking`)
**Bug:** The `log_refund` service is called to record the refund amount, and internally it executes `db.commit()`. Because this occurs *before* `booking.status = "cancelled"`, the transaction and its `BEGIN IMMEDIATE` write lock are released prematurely while the booking is still marked "confirmed". Concurrent cancel requests for the same booking can then read the "confirmed" status and process a second cancellation and refund log, violating Business Rule 6.
**Solution:** Move the assignment `booking.status = "cancelled"` to *before* the `log_refund` call. This queues the status change in the SQLAlchemy session so that both the updated booking and the new refund log are committed atomically within `log_refund`'s transaction commit.
