# 🐛 CoWork API — Bug Report & Solutions

> **Total Bugs Found:** 16  
> **Total Files Fixed:** 7  
> **Status:** ✅ All Fixed

---

## Bug #1 — Access Token Lifetime 60× Too Long

| Field | Detail |
|-------|--------|
| **File** | `app/auth.py` (Line 50) |
| **Severity** | 🔴 Critical |
| **Business Rule** | #8 — Access tokens: `exp − iat` = exactly 900 seconds |

**Bug:** `timedelta(minutes=ACCESS_TOKEN_EXPIRE_MINUTES * 60)` → `minutes=15*60=900 minutes = 54,000 seconds` instead of the required 900 seconds (15 minutes).

**Fix:**
```diff
- lifetime = timedelta(minutes=ACCESS_TOKEN_EXPIRE_MINUTES * 60)
+ lifetime = timedelta(minutes=ACCESS_TOKEN_EXPIRE_MINUTES)
```

---

## Bug #2 — Token Revocation Blocks User Instead of Token

| Field | Detail |
|-------|--------|
| **File** | `app/auth.py` (Line 97) |
| **Severity** | 🔴 Critical |
| **Business Rule** | #8 — Logout invalidates the *presented* access token |

**Bug:** `get_token_payload` checks `payload.get("sub")` (user ID) against `_revoked_tokens`, but `revoke_access_token` stores `payload["jti"]` (token ID). This means after logout, ALL tokens for that user would pass revocation check, while the actual revoked token's jti is never matched.

**Fix:**
```diff
- if payload.get("sub") in _revoked_tokens:
+ if payload.get("jti") in _revoked_tokens:
```

---

## Bug #3 — Duplicate Username Returns 200 Instead of 409

| Field | Detail |
|-------|--------|
| **File** | `app/routers/auth.py` (Line 37) |
| **Severity** | 🔴 Critical |
| **Business Rule** | #15 — Duplicate username → `409 USERNAME_TAKEN` |

**Bug:** When a user tries to register with an already-taken username in the same org, the code returns the existing user's data with a 200 status instead of raising a 409 error.

**Fix:**
```diff
  if existing is not None:
-     return {
-         "user_id": existing.id,
-         "org_id": org.id,
-         "username": existing.username,
-         "role": existing.role,
-     }
+     raise AppError(409, "USERNAME_TAKEN", "Username already taken")
```

---

## Bug #4 — Refresh Tokens Not Single-Use

| Field | Detail |
|-------|--------|
| **File** | `app/routers/auth.py` (Line 84) |
| **Severity** | 🔴 Critical |
| **Business Rule** | #8 — Refresh tokens are single-use; reuse → `401` |

**Bug:** The `/auth/refresh` endpoint never tracks which refresh tokens have been used. A refresh token could be replayed unlimited times.

**Fix:** Added a `_used_refresh_jtis` set that tracks used JTIs and rejects reuse with 401.

```diff
+ _used_refresh_jtis: set[str] = set()
  ...
  def refresh(...):
      data = decode_token(payload.refresh_token)
      if data.get("type") != "refresh":
          raise AppError(401, "UNAUTHORIZED", "Wrong token type")
+     jti = data.get("jti")
+     if jti in _used_refresh_jtis:
+         raise AppError(401, "UNAUTHORIZED", "Refresh token already used")
+     _used_refresh_jtis.add(jti)
```

---

## Bug #5 — Past Bookings Allowed (5-Minute Grace Window)

| Field | Detail |
|-------|--------|
| **File** | `app/routers/bookings.py` (Line 86) |
| **Severity** | 🔴 Critical |
| **Business Rule** | #2 — `start_time` must be strictly in the future, no grace window |

**Bug:** `start <= now - timedelta(seconds=300)` allows bookings up to 5 minutes in the past. The README explicitly says "no grace window of any size."

**Fix:**
```diff
- if start <= now - timedelta(seconds=300):
+ if end <= start:
+     raise AppError(400, "INVALID_BOOKING_WINDOW", "end_time must be after start_time")
+ if start <= now:
```

---

## Bug #6 — Missing Minimum Duration Check

| Field | Detail |
|-------|--------|
| **File** | `app/routers/bookings.py` (Line 93) |
| **Severity** | 🔴 Critical |
| **Business Rule** | #2 — Duration minimum 1 hour, maximum 8 hours |

**Bug:** Only checked `duration_hours > MAX_DURATION_HOURS`. A 0-hour booking (start==end) would pass.

**Fix:**
```diff
- if duration_hours > MAX_DURATION_HOURS:
+ if duration_hours < MIN_DURATION_HOURS or duration_hours > MAX_DURATION_HOURS:
```

---

## Bug #7 — Double-Booking Overlap Rejects Valid Back-to-Back

| Field | Detail |
|-------|--------|
| **File** | `app/routers/bookings.py` (Line 50) |
| **Severity** | 🔴 Critical |
| **Business Rule** | #3 — Back-to-back bookings (one ending exactly when another starts) are allowed |

**Bug:** `b.start_time <= end and start <= b.end_time` uses `<=` which means if booking A ends at 14:00 and booking B starts at 14:00, it's flagged as a conflict. Should use strict `<`.

**Fix:**
```diff
- if b.start_time <= end and start <= b.end_time:
+ if b.start_time < end and start < b.end_time:
```

---

## Bug #8 — `GET /bookings` — Wrong Offset, Hardcoded Limit, Wrong Sort

| Field | Detail |
|-------|--------|
| **File** | `app/routers/bookings.py` (Line 137) |
| **Severity** | 🔴 Critical |
| **Business Rule** | #11 — Page N returns items `[(N−1)·L, N·L)`, ascending `start_time` |

**Bug:** Three bugs in one query:
1. `.offset(page * limit)` → skips page 1 entirely (should be `(page-1) * limit`)
2. `.limit(10)` → hardcoded instead of using the `limit` parameter
3. `.order_by(Booking.start_time.desc())` → descending instead of ascending

**Fix:**
```diff
- base.order_by(Booking.start_time.desc(), Booking.id.asc())
-     .offset(page * limit)
-     .limit(10)
+ base.order_by(Booking.start_time.asc(), Booking.id.asc())
+     .offset((page - 1) * limit)
+     .limit(limit)
```

---

## Bug #9 — `GET /bookings/{id}` Overwrites start_time with created_at

| Field | Detail |
|-------|--------|
| **File** | `app/routers/bookings.py` (Line 166) |
| **Severity** | 🔴 Critical |
| **Business Rule** | API Contract — Booking object must have correct `start_time` |

**Bug:** After serializing the booking, the code overwrites `response["start_time"] = iso_utc(booking.created_at)`, replacing the actual booking start time with the creation timestamp.

**Fix:** Removed the erroneous line.

```diff
  response = serialize_booking(booking)
- response["start_time"] = iso_utc(booking.created_at)
  response["refunds"] = [...]
```

---

## Bug #10 — Cancellation Refund Tiers All Wrong

| Field | Detail |
|-------|--------|
| **File** | `app/routers/bookings.py` (Line 203) |
| **Severity** | 🔴 Critical |
| **Business Rule** | #6 — ≥48h→100%, 24h≤notice<48h→50%, <24h→0% |

**Bug:** Two errors:
1. `notice_hours > 48` (strict greater-than) instead of `notice >= timedelta(hours=48)` — a booking cancelled at exactly 48h notice gets 50% instead of 100%
2. The `< 24h` case returned `50%` instead of `0%`

**Fix:**
```diff
- if notice_hours > 48:
+ if notice >= timedelta(hours=48):
      refund_percent = 100
  elif notice >= timedelta(hours=24):
      refund_percent = 50
  else:
-     refund_percent = 50
+     refund_percent = 0
```

---

## Bug #11 — Cancellation Doesn't Invalidate Availability Cache

| Field | Detail |
|-------|--------|
| **File** | `app/routers/bookings.py` (Line 220) |
| **Severity** | 🔴 Critical |
| **Business Rule** | #13 — Availability reflects the current state immediately |

**Bug:** When a booking is cancelled, the usage report cache is invalidated but the availability cache is not. This means `GET /rooms/{id}/availability` returns stale data showing cancelled bookings as still busy.

**Fix:** Added `cache.invalidate_availability(booking.room_id, booking.start_time.date().isoformat())`.

---

## Bug #12 — Refund Rounding Loses Precision

| Field | Detail |
|-------|--------|
| **File** | `app/services/refunds.py` (Line 15) |
| **Severity** | 🔴 Critical |
| **Business Rule** | #6 — Half-cents round up (e.g. 50% of 1001 = 501) |

**Bug:** Converts cents→dollars→back to cents via floating point: `int((price/100.0) * (pct/100.0) * 100)`. This uses `int()` (truncation) and introduces floating-point errors.

**Fix:** Uses pure integer math with correct half-up rounding:
```diff
- dollars = booking.price_cents / 100.0
- refund_dollars = dollars * (percent / 100.0)
- amount_cents = int(refund_dollars * 100)
+ amount_cents = (booking.price_cents * percent + 50) // 100
```

---

## Bug #13 — Timezone-Aware Datetimes Not Converted to UTC

| Field | Detail |
|-------|--------|
| **File** | `app/timeutils.py` (Line 13) |
| **Severity** | 🔴 Critical |
| **Business Rule** | #1 — Input datetimes with UTC offset are converted to UTC before storage |

**Bug:** `dt.replace(tzinfo=None)` just strips the timezone info without converting. So `2025-01-15T10:00:00+05:00` becomes `2025-01-15T10:00:00` UTC instead of the correct `2025-01-15T05:00:00` UTC.

**Fix:**
```diff
- dt = dt.replace(tzinfo=None)
+ dt = dt.astimezone(timezone.utc).replace(tzinfo=None)
```

---

## Bug #14 — Deadlock in Notification Service

| Field | Detail |
|-------|--------|
| **File** | `app/services/notifications.py` (Line 31) |
| **Severity** | 🟡 Medium |
| **Business Rule** | #16 — No combination of concurrent requests may hang the service |

**Bug:** Classic ABBA deadlock:
- `notify_created` acquires `_email_lock` → then `_audit_lock`
- `notify_cancelled` acquires `_audit_lock` → then `_email_lock`

If both run concurrently, they can deadlock permanently.

**Fix:** Both functions now use consistent lock ordering (`_email_lock` → `_audit_lock`).

---

## Bug #15 — Docker Port Mapping Mismatch

| Field | Detail |
|-------|--------|
| **File** | `docker-compose.yml` (Line 5) |
| **Severity** | 🟡 Medium |
| **Business Rule** | Setup — API listens on `http://localhost:8000` |

**Bug:** Port mapping `8080:8000` means the API is accessible on port 8080 externally, not 8000 as documented.

**Fix:**
```diff
- - "8080:8000"
+ - "8000:8000"
```

---

## Bug #16 — Multi-Tenancy Leak in CSV Export

| Field | Detail |
|-------|--------|
| **File** | `app/services/export.py` (Line 48) |
| **Severity** | 🔴 Critical |
| **Business Rule** | #9 — Users may only read data belonging to their own organization |

**Bug:** When `include_all=True` and `room_id` is provided, `fetch_bookings_raw(db, room_id)` queries bookings by `room_id` only — **without filtering by `org_id`**. An admin could export bookings from another organization's room.

**Fix:** Now always uses org-scoped query:
```diff
  if include_all:
-     if room_id is not None:
-         rows = fetch_bookings_raw(db, room_id)
-     else:
-         rows = _fetch_scoped(db, org_id, None, None)
+     rows = _fetch_scoped(db, org_id, None, room_id)
```

---

## Files Modified Summary

| File | Bugs Fixed |
|------|-----------|
| `app/auth.py` | #1, #2 |
| `app/routers/auth.py` | #3, #4 |
| `app/routers/bookings.py` | #5, #6, #7, #8, #9, #10, #11 |
| `app/services/refunds.py` | #12 |
| `app/timeutils.py` | #13 |
| `app/services/notifications.py` | #14 |
| `docker-compose.yml` | #15 |
| `app/services/export.py` | #16 |
