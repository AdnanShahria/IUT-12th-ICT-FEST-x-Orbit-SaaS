# 🐛 CoWork API — Additional Bug Report & Solutions (Concurrency)

> **Total Additional Bugs Found:** 11  
> **Total Files Fixed:** 7  
> **Status:** ✅ All Fixed

---

## Bug #17 — Double Booking Allowed Under Concurrency

| Field | Detail |
|-------|--------|
| **File** | `app/routers/bookings.py` (Line 79) |
| **Severity** | 🔴 Critical |
| **Business Rule** | #3 — No double-booking. Holds under concurrent requests. |

**Bug:** SQLite uses `DEFERRED` transactions by default. When two users simultaneously attempt to book the same room, they both read the database (finding no conflict), both sleep briefly during `_pricing_warmup`, and then both insert a `confirmed` booking into the database, resulting in a double booking.

**Fix:** Forced an atomic read-modify-write cycle by acquiring an immediate write lock.
```diff
  @router.post("/bookings", status_code=201)
  def create_booking(...):
+     db.execute(text("BEGIN IMMEDIATE"))
```

---

## Bug #18 — Quota Limit Bypassed Under Concurrency

| Field | Detail |
|-------|--------|
| **File** | `app/routers/bookings.py` (Line 79) |
| **Severity** | 🔴 Critical |
| **Business Rule** | #4 — Booking quota maximum 3. Holds under concurrent requests. |

**Bug:** If a member with 2 existing bookings simultaneously sends two new booking requests, both requests read the current count as 2, sleep during `_quota_audit`, and both proceed to insert new bookings. The member ends up with 4 active bookings.

**Fix:** Fixed implicitly by the same `BEGIN IMMEDIATE` lock placed at the top of the `create_booking` endpoint, naturally preventing concurrent transactions from interleaving the quota check and insert operations.

---

## Bug #19 — Double Refund on Concurrent Cancellation

| Field | Detail |
|-------|--------|
| **File** | `app/routers/bookings.py` (Line 184) |
| **Severity** | 🔴 Critical |
| **Business Rule** | #6 — A cancelled booking has exactly one RefundLog entry. Holds under concurrent cancel requests. |

**Bug:** If a user sends two cancellation requests for the same booking simultaneously, both requests see the status as `confirmed`, both create a new `RefundLog` entry, and both sleep during `_settlement_pause`. The user effectively receives double the refund amount.

**Fix:**
```diff
  @router.post("/bookings/{booking_id}/cancel")
  def cancel_booking(...):
+     db.execute(text("BEGIN IMMEDIATE"))
```

---

## Bug #20 — Duplicate Registration of Username / Organization

| Field | Detail |
|-------|--------|
| **File** | `app/routers/auth.py` (Line 26) |
| **Severity** | 🟡 Medium |
| **Business Rule** | #15 — Duplicate username → `409 USERNAME_TAKEN`. |

**Bug:** When two users simultaneously try to register the exact same username to the same organization, both check for existing usernames and find none. They both attempt to insert the user, but the second one crashes the server with a 500 Internal Server Error (`IntegrityError`) instead of returning a proper `409 USERNAME_TAKEN` error.

**Fix:**
```diff
  @router.post("/register", status_code=201)
  def register(...):
+     db.execute(text("BEGIN IMMEDIATE"))
```

---

## Bug #21 — Duplicate Booking Reference Codes

| Field | Detail |
|-------|--------|
| **File** | `app/services/reference.py` (Line 17) |
| **Severity** | 🔴 Critical |
| **Business Rule** | #7 — Every booking's `reference_code` is unique, including under concurrent creation. |

**Bug:** The global monotonic counter used for reference codes lacks thread safety. Concurrent requests both grab the same `current` value from `_counter["value"]`, both wait out `_format_pause()`, and both increment it to the same next value, resulting in identical `CW-XXXXXX` reference codes for different bookings.

**Fix:** Added a Python `threading.Lock` to enforce mutually exclusive access to the counter logic.
```diff
+ _lock = threading.Lock()
  
  def next_reference_code() -> str:
+     with _lock:
          current = _counter["value"]
          _format_pause()
          _counter["value"] = current + 1
          return f"CW-{current:06d}"
```

---

## Bug #22 — Rate Limit Bypass Under Concurrent Load

| Field | Detail |
|-------|--------|
| **File** | `app/services/ratelimit.py` (Line 18) |
| **Severity** | 🔴 Critical |
| **Business Rule** | #5 — Rate limit 20 requests per 60 seconds. Holds under concurrent requests. |

**Bug:** The rolling window buckets tracking user requests are implemented as lists stored in a dictionary. Concurrent requests fetch the same user bucket list, sleep during `_settle_pause()`, and overwrite the modified list back to the dictionary, losing all concurrent requests in the process. This severely limits the tracker's ability to enforce rate limits under heavy concurrent load.

**Fix:**
```diff
+ _lock = threading.Lock()

  def record_and_check(user_id: int) -> None:
      now = time.time()
+     with _lock:
          bucket = _buckets.get(user_id, [])
          ...
```

---

## Bug #23 — Live Statistics Desync / Overwriting

| Field | Detail |
|-------|--------|
| **File** | `app/services/stats.py` (Line 15) |
| **Severity** | 🟡 Medium |
| **Business Rule** | #14 — Live confirmed-booking count & revenue reflects correct stats at all times. |

**Bug:** Global statistics are tracked incrementally. Under concurrent load (e.g. multiple bookings created or cancelled simultaneously), identical base counts and revenues are fetched. The concurrent requests then blindly overwrite each other's increments, resulting in permanent desync of the live room statistics.

**Fix:** Wrapped the `record_create` and `record_cancel` aggregation tasks with a global `threading.Lock`.

---

## Bug #24 — Privacy Leak in Booking Details

| Field | Detail |
|-------|--------|
| **File** | `app/routers/bookings.py` (Line 160) |
| **Severity** | 🔴 Critical |
| **Business Rule** | #10 — Members may read and cancel only their own bookings. |

**Bug:** `GET /bookings/{booking_id}` checks if the requested booking's room belongs to the user's organization, but fails to check if the caller actually owns the booking (unless they are an admin). This allows any member to view other members' bookings and refund logs, violating Rule 10.

**Fix:** Added an ownership verification check.
```diff
      if booking is None:
          raise AppError(404, "BOOKING_NOT_FOUND", "Booking not found")
+     if user.role != "admin" and booking.user_id != user.id:
+         raise AppError(404, "BOOKING_NOT_FOUND", "Booking not found")
```

---

## Bug #25 — Missing Usage Report Cache Invalidation

| Field | Detail |
|-------|--------|
| **File** | `app/routers/bookings.py` (Line 125) |
| **Severity** | 🟡 Medium |
| **Business Rule** | #12 — Usage report reflects the current state immediately. |

**Bug:** `create_booking` successfully records statistics, invalidates availability, and sends notifications, but forgets to call `cache.invalidate_report(user.org_id)`. This causes the admin usage report cache to go stale, hiding newly created bookings from reports until a booking is cancelled.

**Fix:**
```diff
      stats.record_create(room.id, price_cents)
+     cache.invalidate_report(user.org_id)
      cache.invalidate_availability(room.id, start.date().isoformat())
```

---

## Bug #26 — Cross-Org Leak in CSV Export

| Field | Detail |
|-------|--------|
| **File** | `app/routers/admin.py` (Line 65) |
| **Severity** | 🟠 High |
| **Business Rule** | #9 — Cross-org resource IDs behave as non-existent -> 404. |

**Bug:** `GET /admin/export` accepts an optional `room_id`. If an admin queries a `room_id` belonging to another organization, the query silently returns an empty CSV instead of an HTTP `404` error.

**Fix:**
```diff
+     if room_id is not None:
+         room = db.query(Room).filter(Room.id == room_id, Room.org_id == admin.org_id).first()
+         if room is None:
+             raise AppError(404, "ROOM_NOT_FOUND", "Room not found")
```

---

## Bug #27 — Room Statistics Initialization Failure

| Field | Detail |
|-------|--------|
| **File** | `app/services/stats.py` (Line 32) & `app/routers/rooms.py` |
| **Severity** | 🟠 High |
| **Business Rule** | #14 — Room stats always equals the values derivable from the bookings themselves. |

**Bug:** `app/services/stats.py` tracks revenue and booking counts purely incrementally in an in-memory dictionary. If the application restarts, all statistics reset to `0`, failing to report existing true values from the DB.

**Fix:** Modified `stats.get(room_id)` to accept a database session. If the `room_id` is missing from the memory cache, it queries the DB to calculate the existing true count and revenue, initializing the tracker.

---

## Files Modified Summary

| File | Bugs Fixed |
|------|-----------|
| `app/routers/bookings.py` | #17, #18, #19, #24, #25 |
| `app/routers/admin.py` | #26 |
| `app/routers/auth.py` | #20 |
| `app/routers/rooms.py` | Write-Consistency Alignment, #27 |
| `app/services/reference.py` | #21 |
| `app/services/ratelimit.py` | #22 |
| `app/services/stats.py` | #23, #27 |
| `app/cache.py` | Iteration Error Handling Patch |
