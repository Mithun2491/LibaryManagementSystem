# API Testing Guide

This guide gives you:

- a full endpoint checklist
- a recommended test order
- Postman setup steps
- sample `curl` commands
- quick notes on which routes need `MEMBER` or `ADMIN` access

## 1. Start the App

Run these from the project root:

```powershell
venv\Scripts\alembic upgrade head
venv\Scripts\uvicorn app.main:app --reload
```

Open:

- Swagger UI: `http://127.0.0.1:8000/docs`
- ReDoc: `http://127.0.0.1:8000/redoc`

Swagger is the easiest place to manually test everything.

## 2. Authentication Setup

You will usually want:

- one `ADMIN` user
- one or two `MEMBER` users

### Member registration flow

1. `POST /auth/register`
2. `POST /auth/verify-email`
3. `POST /auth/login`
4. Copy the `access_token`
5. In Swagger, click `Authorize`
6. Paste `Bearer <access_token>`

### Admin login

There is no public admin registration endpoint. Use an existing admin account in your database, then:

1. `POST /auth/login`
2. Copy the `access_token`
3. Authorize with `Bearer <admin_token>`

## 3. Recommended Manual Test Order

Follow this order if you want to sanity-check the whole system end to end:

1. Auth endpoints
2. Admin book creation
3. Member book listing and detail
4. Borrow and return flow
5. Borrow history and fine payment flow
6. Reservation flow
7. Notification checks
8. Recommendation endpoint
9. Holiday CRUD, timezone settings, and due-date behavior
10. Admin user listing and suspension
11. Audit log
12. Analytics endpoints

## 4. Full Endpoint Checklist

Use this as your checklist while testing.

## Auth

### `POST /auth/register`

- Purpose: register a new member
- Auth: none
- Body:

```json
{
  "email": "member1@example.com",
  "password": "secret123",
  "membership_category": "STUDENT"
}
```

### `POST /auth/verify-email`

- Purpose: verify email after registration
- Auth: none
- Body:

```json
{
  "email": "member1@example.com",
  "code": "123456"
}
```

### `POST /auth/login`

- Purpose: login and receive access/refresh tokens
- Auth: none
- Body:

```json
{
  "email": "member1@example.com",
  "password": "secret123"
}
```

### `POST /auth/refresh`

- Purpose: get a new access token
- Auth: none
- Body:

```json
{
  "refresh_token": "paste-refresh-token-here"
}
```

### `GET /auth/me`

- Purpose: fetch current user profile
- Auth: any logged-in user

## Books

### `POST /admin/books`

- Purpose: create a new book and copies
- Auth: `ADMIN`
- Body:

```json
{
  "title": "Atomic Habits",
  "author": "James Clear",
  "isbn": "9780735211292",
  "publication_year": 2018,
  "genres": ["Self Help", "Productivity"],
  "copies": [
    {
      "condition": "GOOD",
      "count": 2
    },
    {
      "condition": "NEW",
      "count": 1
    }
  ]
}
```

### `PUT /admin/books/{book_id}`

- Purpose: update book metadata
- Auth: `ADMIN`

### `DELETE /admin/books/{book_id}`

- Purpose: soft-delete a book
- Auth: `ADMIN`
- Expected protection:
  - blocked if a copy is currently borrowed
  - blocked if pending or fulfilled reservations exist

### `PATCH /admin/copies/{copy_id}/condition`

- Purpose: update copy condition
- Auth: `ADMIN`
- Body:

```json
{
  "condition": "DAMAGED"
}
```

### `GET /books`

- Purpose: paginated book listing
- Auth: `MEMBER`
- Filters:
  - `page`
  - `page_size`
  - `genre`
  - `author`
  - `condition`
  - `available_only`

Example:

`/books?page=1&page_size=10&genre=Fiction&available_only=true`

### `GET /books/{book_id}`

- Purpose: fetch book detail with copies
- Auth: `MEMBER`

## Borrowing and Fines

### `POST /borrow/{book_id}`

- Purpose: borrow a book
- Auth: `MEMBER`
- Good checks:
  - unverified member should fail
  - suspended member should fail
  - duplicate active borrow of same book should fail
  - member over limit should fail
  - unpaid fine limit should fail

### `POST /return/{borrow_id}`

- Purpose: return a borrowed book
- Auth: `MEMBER`
- Good checks:
  - on-time return
  - late return
  - returning twice is safe
  - returning a borrow record not owned by the member returns clean `404`

### `POST /fines/{borrow_id}/pay`

- Purpose: pay a fine
- Auth: `MEMBER`
- Good checks:
  - pay unpaid fine
  - pay same fine twice stays idempotent

### `GET /fines/me`

- Purpose: paginated fine history for current member
- Auth: `MEMBER`
- Filters:
  - `page`
  - `page_size`
  - `paid`

### `GET /borrows/me`

- Purpose: paginated full borrow history for current member
- Auth: `MEMBER`
- Note:
  - suspended members can still access this history

## Reservations

### `POST /reservations/{book_id}`

- Purpose: place reservation when no copy is available
- Auth: `MEMBER`
- Good checks:
  - should fail if copies are available
  - should enforce max 2 active reservations
  - should prevent duplicate active reservation for same book

### `DELETE /reservations/{reservation_id}`

- Purpose: cancel reservation
- Auth: `MEMBER`

### `GET /reservations/me`

- Purpose: paginated member reservation list
- Auth: `MEMBER`
- Filters:
  - `page`
  - `page_size`
  - `status`

### `POST /admin/reservations/process-expired`

- Purpose: process expired fulfilled holds
- Auth: `ADMIN`

## Notifications

### `GET /notifications/me`

- Purpose: paginated notifications for current member
- Auth: `MEMBER`
- Filters:
  - `page`
  - `page_size`
  - `read`
  - `type`

### `PATCH /notifications/{notification_id}/read`

- Purpose: mark notification as read
- Auth: `MEMBER`

## Recommendations

### `GET /recommendations/{member_id}`

- Purpose: fetch paginated recommendation list
- Auth: any logged-in user
- Access rule:
  - member can only request their own recommendations
  - admin can request any member's recommendations

## Settings

### `GET /admin/settings/timezone`

- Purpose: view current library display timezone
- Auth: `ADMIN`

### `PUT /admin/settings/timezone`

- Purpose: update library display timezone
- Auth: `ADMIN`
- Body:

```json
{
  "timezone_name": "UTC"
}
```

## Holidays

### `POST /admin/holidays`

- Purpose: create holiday
- Auth: `ADMIN`
- Body:

```json
{
  "date": "2026-12-25",
  "description": "Christmas"
}
```

### `GET /holidays`

- Purpose: list all holidays
- Auth: any logged-in user

### `DELETE /admin/holidays/{holiday_id}`

- Purpose: remove holiday
- Auth: `ADMIN`

## Admin Users and Audit

### `GET /admin/users`

- Purpose: paginated user listing
- Auth: `ADMIN`
- Filters:
  - `page`
  - `page_size`
  - `role`
  - `membership_category`
  - `is_suspended`

### `PATCH /admin/users/{user_id}/suspend`

- Purpose: suspend or unsuspend user
- Auth: `ADMIN`
- Body:

```json
{
  "is_suspended": true
}
```

### `GET /admin/audit-log`

- Purpose: paginated audit log
- Auth: `ADMIN`
- Filters:
  - `page`
  - `page_size`
  - `action`
  - `admin_id`
  - `from_date`
  - `to_date`

## Analytics

All analytics endpoints require `ADMIN`.

### `GET /analytics/top-books`

- Purpose: top 10 most-borrowed books in last 30 days

### `GET /analytics/top-members`

- Purpose: top 10 most active members in last 30 days

### `GET /analytics/genre-popularity`

- Purpose: borrow percentages by genre in last 30 days

### `GET /analytics/avg-borrow-duration`

- Purpose: average borrow duration grouped by membership category

### `GET /analytics/book-aging`

- Purpose: books not borrowed in last 6 months

### `GET /analytics/outstanding-fines`

- Purpose: unpaid fine totals per member

### `GET /analytics/stock-status`

- Purpose: copy counts by status, system-wide and per-book

## 5. Shared Pagination Response Shape

These list endpoints now return:

```json
{
  "items": [],
  "total": 0,
  "page": 1,
  "page_size": 20,
  "total_pages": 0
}
```

Applies to:

- `GET /books`
- `GET /admin/users`
- `GET /fines/me`
- `GET /borrows/me`
- `GET /reservations/me`
- `GET /notifications/me`
- `GET /admin/audit-log`
- `GET /holidays`
- `GET /recommendations/{member_id}`

## 6. Suggested Postman Collection Structure

Create folders like this:

- Auth
- Books
- Borrowing
- Fines
- Reservations
- Notifications
- Recommendations
- Holidays
- Admin Users
- Audit
- Analytics

### Suggested Postman variables

- `base_url` = `http://127.0.0.1:8000`
- `member_email`
- `member_password`
- `member_token`
- `admin_email`
- `admin_password`
- `admin_token`
- `book_id`
- `borrow_id`
- `reservation_id`
- `holiday_id`
- `notification_id`

### Postman auth flow

1. Register member
2. Verify email
3. Login member
4. Save `access_token` to `member_token`
5. Login admin
6. Save `access_token` to `admin_token`

For protected requests, use header:

```text
Authorization: Bearer {{member_token}}
```

or

```text
Authorization: Bearer {{admin_token}}
```

## 7. Sample Curl Commands

## Auth

```bash
curl -X POST "http://127.0.0.1:8000/auth/register" ^
  -H "Content-Type: application/json" ^
  -d "{\"email\":\"member1@example.com\",\"password\":\"secret123\",\"membership_category\":\"STUDENT\"}"
```

```bash
curl -X POST "http://127.0.0.1:8000/auth/verify-email" ^
  -H "Content-Type: application/json" ^
  -d "{\"email\":\"member1@example.com\",\"code\":\"123456\"}"
```

```bash
curl -X POST "http://127.0.0.1:8000/auth/login" ^
  -H "Content-Type: application/json" ^
  -d "{\"email\":\"member1@example.com\",\"password\":\"secret123\"}"
```

## Create Book

```bash
curl -X POST "http://127.0.0.1:8000/admin/books" ^
  -H "Authorization: Bearer ADMIN_TOKEN" ^
  -H "Content-Type: application/json" ^
  -d "{\"title\":\"Deep Work\",\"author\":\"Cal Newport\",\"isbn\":\"9781455586691\",\"publication_year\":2016,\"genres\":[\"Productivity\"],\"copies\":[{\"condition\":\"GOOD\",\"count\":2}]}"
```

## List Books With Filters

```bash
curl "http://127.0.0.1:8000/books?page=1&page_size=5&author=Cal%20Newport&available_only=true" ^
  -H "Authorization: Bearer MEMBER_TOKEN"
```

## Borrow Book

```bash
curl -X POST "http://127.0.0.1:8000/borrow/1" ^
  -H "Authorization: Bearer MEMBER_TOKEN"
```

## Return Book

```bash
curl -X POST "http://127.0.0.1:8000/return/1" ^
  -H "Authorization: Bearer MEMBER_TOKEN"
```

## Pay Fine

```bash
curl -X POST "http://127.0.0.1:8000/fines/1/pay" ^
  -H "Authorization: Bearer MEMBER_TOKEN"
```

## Create Reservation

```bash
curl -X POST "http://127.0.0.1:8000/reservations/1" ^
  -H "Authorization: Bearer MEMBER_TOKEN"
```

## Notifications

```bash
curl "http://127.0.0.1:8000/notifications/me?read=false" ^
  -H "Authorization: Bearer MEMBER_TOKEN"
```

## Create Holiday

```bash
curl -X POST "http://127.0.0.1:8000/admin/holidays" ^
  -H "Authorization: Bearer ADMIN_TOKEN" ^
  -H "Content-Type: application/json" ^
  -d "{\"date\":\"2026-12-25\",\"description\":\"Christmas\"}"
```

## Analytics

```bash
curl "http://127.0.0.1:8000/analytics/top-books" ^
  -H "Authorization: Bearer ADMIN_TOKEN"
```

```bash
curl "http://127.0.0.1:8000/analytics/stock-status" ^
  -H "Authorization: Bearer ADMIN_TOKEN"
```

## 8. Best Swagger UI Testing Tips

- Use `/auth/login` first and keep both admin and member tokens ready.
- Test list endpoints with and without filters.
- For pagination endpoints, check `total`, `page`, `page_size`, and `total_pages`.
- For member-only routes, try an admin token and confirm the behavior you expect.
- For admin-only routes, try a member token and confirm you get `403`.
- Use holiday creation before borrowing to verify due-date extension behavior.
- Use reservations to verify deletion guards and auto-fulfillment behavior.

## 9. High-Value Checks Before Demo or Submission

- Member registration, verification, login, refresh all work
- Admin can create and update books
- Member can list books with pagination and filters
- Borrowing updates availability
- Late return creates fines correctly
- Fine payment works and is idempotent
- Reservation queue works
- Notifications can be listed and marked read
- Holiday creation changes due-date extension
- Timezone update changes displayed timestamp offsets
- Holiday deletion removes that extension for future borrows
- Audit log is populated for admin actions
- Analytics endpoints return data for admin
- Member gets `403` on analytics
