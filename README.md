# Library Management System

FastAPI-based library management API covering foundation, authentication, books, borrowing, fines, audit logging, and the first round of tests.

## How To Run

1. Install dependencies:

```bash
pip install -r requirements.txt
```

2. Run migrations:

```bash
alembic upgrade head
```

3. Start the server:

```bash
uvicorn app.main:app --reload
```

## Membership Rules

```python
MEMBERSHIP_RULES = {
    "STUDENT": {"max_books": 5, "loan_days": 14},
    "FACULTY": {"max_books": 10, "loan_days": 30},
    "GENERAL_PUBLIC": {"max_books": 3, "loan_days": 7},
}
```

## Fine Tiers

```python
FINE_TIERS = {
    "STUDENT": {"tier1": Decimal("2"), "tier2": Decimal("5"), "tier3": Decimal("10")},
    "FACULTY": {"tier1": Decimal("1"), "tier2": Decimal("3"), "tier3": Decimal("5")},
    "GENERAL_PUBLIC": {"tier1": Decimal("5"), "tier2": Decimal("10"), "tier3": Decimal("20")},
}
```

- `tier1`: days 1-3 late
- `tier2`: days 4-7 late
- `tier3`: day 8+ late
- `GRACE_PERIOD_HOURS = 24`
- `FINE_LIMIT_BEFORE_BLOCKED = Decimal("100")`
- `STRIKES_BEFORE_SUSPENSION = 3`
- `STRIKE_THRESHOLD_DAYS_LATE = 7`
- `LIBRARY_TIMEZONE = "Asia/Kolkata"`

## Atomic Borrowing

Borrowing the last available copy uses an atomic conditional `UPDATE` inside a single database transaction. The flow is:

1. Select one available copy ID.
2. Run `UPDATE book_copies SET status='BORROWED' WHERE id=:copy_id AND status='AVAILABLE'`.
3. Check `rowcount`.
4. Only if `rowcount == 1`, create the `BorrowRecord` in the same transaction.

If two requests race for the last copy, only one update can flip the row from `AVAILABLE` to `BORROWED`; the loser sees `rowcount == 0` and gets `409 Copy no longer available`. Because the status update and borrow-record insert are wrapped in one transaction, a crash midway cannot leave a copy borrowed without a matching borrow record.

## Why `Decimal` For Money

Fines use `Decimal` instead of `float` because binary floating point cannot exactly represent many decimal currency values. That creates rounding drift such as `0.1 + 0.2 != 0.3`, which is unsafe for financial calculations. `Decimal` preserves exact base-10 arithmetic for predictable INR fine totals.

## Soft Delete Rationale

Books and members use soft delete rather than hard delete because historical `BorrowRecord` rows must keep valid references for auditability, fines, and borrowing history. Hard deleting referenced entities would either break referential integrity or erase business-critical history.

## Race Conditions Prevented

1. Last-copy borrowing race: prevented by the conditional `UPDATE ... WHERE status='AVAILABLE'` inside one transaction.
2. Concurrent fine-payment double submission: prevented by the idempotent `fine_paid` check so repeated submissions return a clear already-paid response instead of reprocessing.
3. Concurrent reservation fulfillment race: when two returns could both try to fulfill the same queue head, the reservation is promoted with `UPDATE reservations ... WHERE status='PENDING' AND queue_position=1`, so only one transaction can win that fulfillment.

## Reservation FIFO, Auto-Fulfillment, And Expiry

Reservations are only allowed when a book has zero `AVAILABLE` copies. Each new reservation gets `queue_position = pending_count + 1`, which makes the queue FIFO and deterministic.

When a copy is returned, the return flow immediately checks the oldest pending reservation for that book inside the same write transaction. If one exists, the copy is moved to `ON_HOLD`, the reservation becomes `FULFILLED`, `fulfilled_at` is recorded, `hold_expires_at` is set to 48 hours later, and a `RESERVATION_READY` notification is created. After that fulfillment, the remaining pending reservations are renumbered so the next member becomes queue position 1.

If a fulfilled hold expires before the member borrows the book, the reservation is marked `EXPIRED` and the held copy is either reassigned to the next queued reservation or returned to `AVAILABLE`. The expiry processor is idempotent because it only updates rows that are still in `FULFILLED` state at execution time.

## Recommendation Scoring Formula

Recommendations are built with plain SQL aggregation plus deterministic Python ranking:

1. Find the member's top 2 genres from borrow history in the last 12 months.
2. Collect candidate books from those genres that the member has never borrowed, excluding soft-deleted books and books whose copies are all damaged.
3. Score each candidate with:

```text
popularity_score = last_6_month_borrow_count / max_candidate_borrow_count
rating_score = average rating from members in the same membership_category
rating_score = 0.6 if no same-category ratings exist
recency_score = normalized publication_year
final_score = (0.5 * popularity_score) + (0.3 * rating_score) + (0.2 * recency_score)
```

`final_score` is rounded to 4 decimal places, then books are sorted by `final_score DESC, book_id ASC`. If the member has no borrow history in the last 12 months, the service falls back to the top 5 most-borrowed books overall from the last 6 months.

## Notification Idempotency

Daily notifications use a per-day uniqueness rule on `(member_id, type, reference_id, DATE(sent_at))`. That means the daily job can be run repeatedly on the same day without duplicating `DUE_SOON` or `OVERDUE` messages for the same member and record. The job also naturally supports crash recovery: if some notifications were already inserted before a crash, the next run only creates the missing ones.

## Pagination And Filters

All existing list endpoints now use a shared pagination contract:

```json
{
  "items": [],
  "total": 0,
  "page": 1,
  "page_size": 20,
  "total_pages": 0
}
```

Supported query params on every paginated list endpoint:

- `page` default `1`
- `page_size` default `20`, max `100`

Available filters:

- `GET /books`: `genre`, `author`, `condition`, `available_only`
- `GET /admin/users`: `role`, `membership_category`, `is_suspended`
- `GET /fines/me`: `paid`
- `GET /borrows/me`: no additional filters
- `GET /reservations/me`: `status`
- `GET /notifications/me`: `read`, `type`
- `GET /admin/audit-log`: `action`, `admin_id`, `from_date`, `to_date`
- `GET /holidays`: `from_date`, `to_date`, `description`
- `GET /recommendations/{member_id}`: paginated recommendation list

## SQL Injection Prevention

All filtering is implemented with SQLAlchemy's query builder APIs instead of raw SQL string interpolation. That keeps user-supplied filter values bound as literals, even when they contain SQL-looking input. The regression test covering this is `tests/test_pagination.py::test_books_filter_treats_sql_injection_input_as_literal`.

## Additional Edge Cases Covered

- Returning a borrow record that does not belong to the current member returns a clean `404` instead of failing with a server error.
- Deleting a book is blocked not only for active borrows, but also for `PENDING` or `FULFILLED` reservations tied to that book.
- Holiday due-date extension stays dynamic: adding a holiday immediately affects new borrows, and deleting that holiday removes the extension for future borrows.
- Suspended members are still able to view their borrow history through the borrow-history endpoint.

## Time Zone Configuration

All timestamps are stored in UTC. Display formatting now uses an admin-configurable library timezone backed by the `library_settings` table and the `PUT /admin/settings/timezone` endpoint. The default remains `Asia/Kolkata`, but admins can switch the display timezone without changing stored UTC values.

## Testing

The current automated suite contains `50` passing tests across authentication, books, borrowing, fines, reservations, notifications, recommendations, pagination/filtering, analytics, holiday behavior, configurable timezone behavior, concurrency protection, and regression coverage for edge cases.

Final verification completed:

- `venv\Scripts\python -m pytest` -> `50 passed`
- `venv\Scripts\python -m compileall app tests` -> passed
- `venv\Scripts\alembic upgrade head` against a fresh SQLite database -> passed from `0001_initial` to `0003_library_settings`
