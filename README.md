# 📚 Library Management System

**A FastAPI-based library management API** with smart recommendations, tiered fines, reservation queues, and daily notifications — built with production-grade concurrency handling and full test coverage.

![Python](https://img.shields.io/badge/python-3.10%2B-blue)
![FastAPI](https://img.shields.io/badge/FastAPI-0.116-009688)
![Tests](https://img.shields.io/badge/tests-50%20passing-brightgreen)
![License](https://img.shields.io/badge/status-assessment%20submission-lightgrey)

---

## 📖 Table of Contents

- [Features](#-features)
- [Tech Stack](#-tech-stack)
- [Quick Start](#-quick-start)
- [Configuration](#-configuration--business-rules)
- [Core Design Decisions](#-core-design-decisions)
  - [Atomic Borrowing](#atomic-borrowing)
  - [Decimal for Money](#why-decimal-for-money)
  - [Soft Delete Rationale](#soft-delete-rationale)
  - [Race Conditions Prevented](#race-conditions-prevented)
- [Reservations](#-reservations-fifo-auto-fulfillment--expiry)
- [Recommendation Engine](#-recommendation-scoring-formula)
- [Notifications](#-notification-idempotency)
- [Pagination & Filtering](#-pagination--filtering)
- [SQL Injection Prevention](#-sql-injection-prevention)
- [Edge Cases Covered](#-additional-edge-cases-covered)
- [Time Zone Handling](#-time-zone-configuration)
- [Testing](#-testing)

---

## ✨ Features

| Area | Capabilities |
|---|---|
| **Auth** | JWT access/refresh tokens, bcrypt hashing, role-based access (MEMBER/ADMIN) |
| **Books** | Multi-copy tracking, genres, condition history, soft delete |
| **Borrowing** | Category-based limits & loan periods, holiday-aware due dates, tiered fines |
| **Reservations** | FIFO queue, auto-fulfillment on return, 48h hold + expiry |
| **Recommendations** | Deterministic weighted scoring, cold-start fallback — no ML libraries |
| **Notifications** | Daily due-soon/overdue alerts, idempotent by design |
| **Analytics** | Top books/members, genre breakdown, fine totals, stock status |
| **Admin tools** | Holiday calendar, audit log, configurable library timezone |

---

## 🛠 Tech Stack

| Layer | Technology |
|---|---|
| Framework | FastAPI |
| ORM | SQLAlchemy 2.0 |
| Database | SQLite (dev) — swappable to PostgreSQL via `DATABASE_URL` |
| Migrations | Alembic |
| Auth | JWT (`python-jose`) + bcrypt (`passlib`) |
| Scheduler | APScheduler |
| Testing | Pytest + fixtures |

---

## 🚀 Quick Start

```bash
# 1. Install dependencies
pip install -r requirements.txt

# 2. Run migrations
alembic upgrade head

# 3. Start the server
uvicorn app.main:app --reload
```

API docs available at `http://127.0.0.1:8000/docs` once running.

> **Need an admin account?** The public `/auth/register` endpoint only creates MEMBER accounts (by design). Run `python seed.py` once to create a seeded ADMIN login.

---

## ⚙️ Configuration & Business Rules

All borrowing rules live in `config.py` — nothing is hardcoded inline.

**Membership rules**

| Category | Max Books | Loan Period |
|---|---|---|
| STUDENT | 5 | 14 days |
| FACULTY | 10 | 30 days |
| GENERAL_PUBLIC | 3 | 7 days |

**Fine tiers** (₹ per day, stacked — not flat)

| Category | Days 1–3 | Days 4–7 | Day 8+ |
|---|---|---|---|
| STUDENT | ₹2 | ₹5 | ₹10 |
| FACULTY | ₹1 | ₹3 | ₹5 |
| GENERAL_PUBLIC | ₹5 | ₹10 | ₹20 |

**Other constants**

| Setting | Value |
|---|---|
| Grace period before fines start | 24 hours |
| Unpaid fine limit before borrowing blocked | ₹100 |
| Strikes before automatic suspension | 3 |
| "Strike" threshold (days late) | 7 |
| Default library timezone | `Asia/Kolkata` (admin-configurable) |

---

## 🧠 Core Design Decisions

### Atomic Borrowing

Borrowing the last available copy uses an **atomic conditional `UPDATE`** inside a single database transaction:

1. Select one available copy ID.
2. Run `UPDATE book_copies SET status='BORROWED' WHERE id=:copy_id AND status='AVAILABLE'`.
3. Check `rowcount`.
4. Only if `rowcount == 1`, create the `BorrowRecord` in the same transaction.

If two requests race for the last copy, only one `UPDATE` can flip the row from `AVAILABLE` to `BORROWED`; the loser sees `rowcount == 0` and gets `409 Copy no longer available`. Because the status update and borrow-record insert are wrapped in one transaction, a crash midway cannot leave a copy borrowed without a matching borrow record.

### Why `Decimal` For Money

Fines use `Decimal` instead of `float` because binary floating point cannot exactly represent many decimal currency values (`0.1 + 0.2 != 0.3` is the classic example). `Decimal` preserves exact base-10 arithmetic for predictable fine totals.

### Soft Delete Rationale

Books and members use **soft delete**, not hard delete — historical `BorrowRecord` rows must keep valid references for auditability, fines, and borrowing history. Hard-deleting referenced entities would either break referential integrity or erase business-critical history.

### Race Conditions Prevented

| # | Race Condition | Prevention |
|---|---|---|
| 1 | Two members borrow the last copy simultaneously | Conditional `UPDATE ... WHERE status='AVAILABLE'` inside one transaction |
| 2 | Concurrent double-submission of fine payment | Idempotent `fine_paid` check — repeat calls return "already paid" |
| 3 | Two returns racing to fulfill the same reservation | `UPDATE reservations ... WHERE status='PENDING' AND queue_position=1` — only one transaction wins |

---

## 📋 Reservations: FIFO, Auto-Fulfillment & Expiry

- Reservations are only allowed when a book has **zero available copies**.
- Each new reservation gets `queue_position = pending_count + 1` — strict FIFO.
- On return, the oldest pending reservation is checked **in the same write transaction**. If one exists: the copy moves to `ON_HOLD`, the reservation becomes `FULFILLED`, a 48-hour hold timer starts, and a `RESERVATION_READY` notification fires — all atomically.
- Remaining pending reservations are renumbered so the queue has no gaps.
- If a hold expires unclaimed, the reservation is marked `EXPIRED` and the copy passes to the next queued member (or back to `AVAILABLE`). The expiry processor is idempotent — it only touches rows still `FULFILLED` at execution time.

---

## 🎯 Recommendation Scoring Formula

Built with plain SQL aggregation + deterministic Python ranking — **no ML libraries**.

1. Find the member's top 2 genres from borrow history in the last 12 months.
2. Collect candidate books in those genres the member has never borrowed (excluding soft-deleted books and books where every copy is damaged).
3. Score each candidate:

```text
popularity_score = last_6_month_borrow_count / max_candidate_borrow_count
rating_score      = average rating from members in the same membership_category
                    (0.6 neutral default if no same-category ratings exist)
recency_score     = normalized publication_year (0–1 across candidates)

final_score = (0.5 × popularity_score) + (0.3 × rating_score) + (0.2 × recency_score)
```

4. Round to 4 decimal places, sort by `final_score DESC, book_id ASC` — **fully deterministic**, same input always produces the same output.
5. **Cold start:** no borrow history in the last 12 months → falls back to the top 5 most-borrowed books overall (last 6 months).

---

## 🔔 Notification Idempotency

Daily notifications enforce a per-day uniqueness rule on `(member_id, type, reference_id, DATE(sent_at))`. Running the daily job twice on the same day **cannot** duplicate a `DUE_SOON` or `OVERDUE` message for the same member+record. This also gives free crash recovery: if the job dies partway through, the next run only creates what's still missing.

---

## 📄 Pagination & Filtering

Every list endpoint shares one response contract:

```json
{
  "items": [],
  "total": 0,
  "page": 1,
  "page_size": 20,
  "total_pages": 0
}
```

`page` defaults to `1`; `page_size` defaults to `20` (max `100`).

| Endpoint | Filters |
|---|---|
| `GET /books` | `genre`, `author`, `condition`, `available_only` |
| `GET /admin/users` | `role`, `membership_category`, `is_suspended` |
| `GET /fines/me` | `paid` |
| `GET /borrows/me` | — |
| `GET /reservations/me` | `status` |
| `GET /notifications/me` | `read`, `type` |
| `GET /admin/audit-log` | `action`, `admin_id`, `from_date`, `to_date` |
| `GET /holidays` | `from_date`, `to_date`, `description` |
| `GET /recommendations/{member_id}` | *(paginated recommendation list)* |

---

## 🛡 SQL Injection Prevention

All filtering goes through SQLAlchemy's query builder — never raw string interpolation — so user-supplied filter values are always bound as literals, even when they look like SQL. Verified by `tests/test_pagination.py::test_books_filter_treats_sql_injection_input_as_literal`, which sends a `DROP TABLE`-style payload as a filter and confirms it's treated as harmless literal text.

---

## 🧩 Additional Edge Cases Covered

- Returning a borrow record that doesn't belong to the current member → clean `404`, not a server error.
- Deleting a book is blocked for active borrows **and** for `PENDING`/`FULFILLED` reservations on that book.
- Holiday due-date extension is fully dynamic: adding a holiday immediately affects new borrows; deleting one removes the extension going forward.
- Suspended members can still view their borrow history.

---

## 🌍 Time Zone Configuration

All timestamps are stored in **UTC**. Display formatting uses an admin-configurable library timezone (`library_settings` table + `PUT /admin/settings/timezone`). Default is `Asia/Kolkata`; admins can change the display timezone without touching stored UTC values.

---

## ✅ Testing

**50 passing tests** across authentication, books, borrowing, fines, reservations, notifications, recommendations, pagination/filtering, analytics, holidays, timezone configuration, concurrency protection, and edge-case regressions.

```bash
pytest                          # 50 passed
python -m compileall app tests  # clean compile
alembic upgrade head             # 0001 → 0002 → 0003, clean on a fresh DB
```

Concurrency-sensitive behavior (last-copy borrow race, reservation-fulfillment race) is tested using `threading` to fire genuinely simultaneous requests and assert exactly one succeeds — not just asserting the code "looks" safe.