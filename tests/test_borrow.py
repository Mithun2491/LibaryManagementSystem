from datetime import timedelta
from threading import Thread

from app.core.database import utc_now
from app.models.book import Book, BookCondition, BookCopy, Genre
from app.models.borrow import BorrowRecord


def _borrow_headers(token):
    return {"Authorization": f"Bearer {token}"}


def test_return_on_time_zero_fine(client, member_token, book_with_one_copy):
    borrow_response = client.post(f"/borrow/{book_with_one_copy.id}", headers=_borrow_headers(member_token))
    borrow_id = borrow_response.json()["id"]

    response = client.post(f"/return/{borrow_id}", headers=_borrow_headers(member_token))
    assert response.status_code == 200
    assert response.json()["borrow"]["fine_amount"] == "0.00"


def test_return_late_tier1_fine(client, member_user, member_token, db_session, book_with_one_copy):
    borrow = BorrowRecord(
        member_id=member_user.id,
        copy_id=book_with_one_copy.copies[0].id,
        borrowed_at=utc_now() - timedelta(days=20),
        due_at=utc_now() - timedelta(days=3, hours=25),
    )
    book_with_one_copy.copies[0].status = "BORROWED"
    db_session.add(borrow)
    db_session.commit()

    response = client.post(f"/return/{borrow.id}", headers=_borrow_headers(member_token))
    assert response.status_code == 200
    assert response.json()["borrow"]["fine_amount"] == "6.00"


def test_return_very_late_tiered_sum(client, member_user, member_token, db_session, book_with_one_copy):
    borrow = BorrowRecord(
        member_id=member_user.id,
        copy_id=book_with_one_copy.copies[0].id,
        borrowed_at=utc_now() - timedelta(days=30),
        due_at=utc_now() - timedelta(days=9, hours=25),
    )
    book_with_one_copy.copies[0].status = "BORROWED"
    db_session.add(borrow)
    db_session.commit()

    response = client.post(f"/return/{borrow.id}", headers=_borrow_headers(member_token))
    assert response.status_code == 200
    assert response.json()["borrow"]["fine_amount"] == "46.00"


def test_return_twice_is_idempotent(client, member_token, book_with_one_copy):
    borrow_response = client.post(f"/borrow/{book_with_one_copy.id}", headers=_borrow_headers(member_token))
    borrow_id = borrow_response.json()["id"]

    first = client.post(f"/return/{borrow_id}", headers=_borrow_headers(member_token))
    second = client.post(f"/return/{borrow_id}", headers=_borrow_headers(member_token))

    assert first.status_code == 200
    assert second.status_code == 200
    assert second.json()["message"] == "Borrow record already returned"


def test_due_date_pushes_past_holiday(client, member_token, book_with_one_copy, holiday_tomorrow):
    response = client.post(f"/borrow/{book_with_one_copy.id}", headers=_borrow_headers(member_token))
    assert response.status_code == 200
    due_at = response.json()["due_at"]
    assert holiday_tomorrow.date.isoformat() not in due_at


def test_same_book_cannot_be_borrowed_twice_while_active_but_can_after_return(client, member_token, book_with_one_copy):
    first = client.post(f"/borrow/{book_with_one_copy.id}", headers=_borrow_headers(member_token))
    second = client.post(f"/borrow/{book_with_one_copy.id}", headers=_borrow_headers(member_token))
    assert second.status_code == 400

    borrow_id = first.json()["id"]
    client.post(f"/return/{borrow_id}", headers=_borrow_headers(member_token))
    third = client.post(f"/borrow/{book_with_one_copy.id}", headers=_borrow_headers(member_token))
    assert third.status_code == 200


def test_fines_me_lists_paid_and_unpaid(client, member_token, book_with_one_copy):
    borrow_response = client.post(f"/borrow/{book_with_one_copy.id}", headers=_borrow_headers(member_token))
    borrow_id = borrow_response.json()["id"]
    client.post(f"/return/{borrow_id}", headers=_borrow_headers(member_token))
    response = client.get("/fines/me", headers=_borrow_headers(member_token))
    assert response.status_code == 200
    assert len(response.json()["items"]) >= 1


def test_fine_payment_is_idempotent(client, member_user, member_token, db_session, book_with_one_copy):
    borrow = BorrowRecord(
        member_id=member_user.id,
        copy_id=book_with_one_copy.copies[0].id,
        borrowed_at=utc_now() - timedelta(days=20),
        due_at=utc_now() - timedelta(days=10, hours=25),
        returned_at=utc_now(),
        is_returned=True,
        fine_amount="46.00",
        fine_paid=False,
    )
    db_session.add(borrow)
    db_session.commit()

    first = client.post(f"/fines/{borrow.id}/pay", headers=_borrow_headers(member_token))
    second = client.post(f"/fines/{borrow.id}/pay", headers=_borrow_headers(member_token))
    assert first.status_code == 200
    assert second.status_code == 200
    assert second.json()["message"] == "Fine already paid"


def test_concurrent_borrow_last_copy_exactly_one_succeeds(client, member_user, book_with_one_copy):
    client.post(
        "/auth/register",
        json={"email": "member2@example.com", "password": "secret123", "membership_category": "STUDENT"},
    )
    client.post("/auth/verify-email", json={"email": "member2@example.com", "code": "123456"})
    token1 = client.post("/auth/login", json={"email": "member@example.com", "password": "memberpass"}).json()["access_token"]
    token2 = client.post("/auth/login", json={"email": "member2@example.com", "password": "secret123"}).json()["access_token"]

    results = []

    def worker(token):
        response = client.post(f"/borrow/{book_with_one_copy.id}", headers=_borrow_headers(token))
        results.append(response.status_code)

    threads = [Thread(target=worker, args=(token1,)), Thread(target=worker, args=(token2,))]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert sorted(results) == [200, 409]


def test_returning_borrow_record_not_owned_by_member_is_rejected_cleanly(
    client, member_user, second_member_user, second_member_token, db_session, book_with_one_copy
):
    borrow = BorrowRecord(
        member_id=member_user.id,
        copy_id=book_with_one_copy.copies[0].id,
        borrowed_at=utc_now() - timedelta(days=2),
        due_at=utc_now() + timedelta(days=5),
    )
    book_with_one_copy.copies[0].status = "BORROWED"
    db_session.add(borrow)
    db_session.commit()

    response = client.post(f"/return/{borrow.id}", headers=_borrow_headers(second_member_token))
    assert response.status_code == 404
    assert response.json()["detail"] == "Borrow record not found for this member"


def test_adding_holiday_extends_due_date_and_deleting_it_stops_extension(
    client, admin_token, member_token, db_session, auth_headers
):
    target_date = (utc_now() + timedelta(days=14)).date().isoformat()
    create_holiday = client.post(
        "/admin/holidays",
        json={"date": target_date, "description": "Dynamic holiday"},
        headers=auth_headers(admin_token),
    )
    assert create_holiday.status_code == 201

    holidays = client.get("/holidays", headers=auth_headers(member_token))
    assert holidays.status_code == 200
    assert any(item["date"] == target_date for item in holidays.json()["items"])

    first_book = Book(title="Holiday A", author="Author", isbn="holiday-a", publication_year=2020, genres=[Genre(name="Holiday")])
    second_book = Book(title="Holiday B", author="Author", isbn="holiday-b", publication_year=2020, genres=[Genre(name="Holiday 2")])
    db_session.add_all([first_book, second_book])
    db_session.flush()
    db_session.add(BookCopy(book_id=first_book.id, condition=BookCondition.GOOD))
    db_session.add(BookCopy(book_id=second_book.id, condition=BookCondition.GOOD))
    db_session.commit()

    first_borrow = client.post(f"/borrow/{first_book.id}", headers=auth_headers(member_token))
    assert first_borrow.status_code == 200
    assert target_date not in first_borrow.json()["due_at"]

    delete_holiday = client.delete(f"/admin/holidays/{create_holiday.json()['id']}", headers=auth_headers(admin_token))
    assert delete_holiday.status_code == 200

    second_borrow = client.post(f"/borrow/{second_book.id}", headers=auth_headers(member_token))
    assert second_borrow.status_code == 200
    assert target_date in second_borrow.json()["due_at"]


def test_suspended_member_can_still_view_borrow_history(client, member_user, member_token, db_session, book_with_one_copy):
    borrow = BorrowRecord(
        member_id=member_user.id,
        copy_id=book_with_one_copy.copies[0].id,
        borrowed_at=utc_now() - timedelta(days=3),
        due_at=utc_now() + timedelta(days=4),
        is_returned=False,
    )
    db_session.add(borrow)
    member_user.is_suspended = True
    db_session.commit()

    response = client.get("/borrows/me", headers=_borrow_headers(member_token))
    assert response.status_code == 200
    assert response.json()["total"] >= 1
    assert response.json()["items"][0]["member_id"] == member_user.id


def test_membership_category_borrow_limits_differ(client, db_session, auth_headers):
    client.post(
        "/auth/register",
        json={"email": "public@example.com", "password": "secret123", "membership_category": "GENERAL_PUBLIC"},
    )
    client.post("/auth/verify-email", json={"email": "public@example.com", "code": "123456"})
    public_token = client.post("/auth/login", json={"email": "public@example.com", "password": "secret123"}).json()["access_token"]

    client.post(
        "/auth/register",
        json={"email": "faculty@example.com", "password": "secret123", "membership_category": "FACULTY"},
    )
    client.post("/auth/verify-email", json={"email": "faculty@example.com", "code": "123456"})
    faculty_token = client.post("/auth/login", json={"email": "faculty@example.com", "password": "secret123"}).json()["access_token"]

    created_books = []
    for idx in range(4):
        book = Book(title=f"Limit {idx}", author="Author", isbn=f"limit-{idx}", publication_year=2020, genres=[Genre(name=f"LimitG{idx}")])
        db_session.add(book)
        db_session.flush()
        db_session.add(BookCopy(book_id=book.id, condition=BookCondition.GOOD))
        created_books.append(book)
    db_session.commit()

    for book in created_books[:3]:
        assert client.post(f"/borrow/{book.id}", headers=auth_headers(public_token)).status_code == 200
    public_fourth = client.post(f"/borrow/{created_books[3].id}", headers=auth_headers(public_token))
    faculty_fourth = client.post(f"/borrow/{created_books[3].id}", headers=auth_headers(faculty_token))

    assert public_fourth.status_code == 400
    assert faculty_fourth.status_code == 200


def test_admin_can_configure_library_timezone_for_display(
    client, admin_token, member_token, db_session, auth_headers
):
    book = Book(title="Timezone Book", author="Author", isbn="timezone-book", publication_year=2020, genres=[Genre(name="Timezone")])
    db_session.add(book)
    db_session.flush()
    db_session.add(BookCopy(book_id=book.id, condition=BookCondition.GOOD))
    db_session.commit()

    update = client.put(
        "/admin/settings/timezone",
        json={"timezone_name": "UTC"},
        headers=auth_headers(admin_token),
    )
    assert update.status_code == 200
    assert update.json()["timezone_name"] == "UTC"

    borrow = client.post(f"/borrow/{book.id}", headers=auth_headers(member_token))
    assert borrow.status_code == 200
    assert borrow.json()["due_at"].endswith("+00:00")
