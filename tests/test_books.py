def test_borrow_happy_path_decrements_available_count(client, member_token, book_with_one_copy):
    response = client.post(f"/borrow/{book_with_one_copy.id}", headers={"Authorization": f"Bearer {member_token}"})
    assert response.status_code == 200

    books = client.get("/books", headers={"Authorization": f"Bearer {member_token}"}).json()
    assert books["items"][0]["available_copy_count"] == 0


def test_borrow_fails_when_no_copies_available(client, member_token, book_with_one_copy):
    client.post(
        "/auth/register",
        json={"email": "second@example.com", "password": "secret123", "membership_category": "STUDENT"},
    )
    client.post("/auth/verify-email", json={"email": "second@example.com", "code": "123456"})
    second_token = client.post("/auth/login", json={"email": "second@example.com", "password": "secret123"}).json()["access_token"]
    client.post(f"/borrow/{book_with_one_copy.id}", headers={"Authorization": f"Bearer {member_token}"})
    response = client.post(f"/borrow/{book_with_one_copy.id}", headers={"Authorization": f"Bearer {second_token}"})
    assert response.status_code == 409


def test_borrow_fails_when_at_max_books_limit(client, member_user, member_token, db_session):
    from app.models.book import Book, BookCondition, BookCopy, Genre
    from app.models.borrow import BorrowRecord
    from app.core.database import utc_now
    from datetime import timedelta

    for index in range(5):
        book = Book(title=f"Book {index}", author="Author", isbn=str(index), publication_year=2000, genres=[Genre(name=f"G{index}")])
        db_session.add(book)
        db_session.flush()
        copy = BookCopy(book_id=book.id, condition=BookCondition.GOOD)
        db_session.add(copy)
        db_session.flush()
        db_session.add(
            BorrowRecord(
                member_id=member_user.id,
                copy_id=copy.id,
                borrowed_at=utc_now(),
                due_at=utc_now() + timedelta(days=14),
            )
        )
    extra_book = Book(title="Extra", author="Author", isbn="999", publication_year=2001, genres=[Genre(name="GE")])
    db_session.add(extra_book)
    db_session.flush()
    db_session.add(BookCopy(book_id=extra_book.id, condition=BookCondition.GOOD))
    db_session.commit()

    response = client.post(f"/borrow/{extra_book.id}", headers={"Authorization": f"Bearer {member_token}"})
    assert response.status_code == 400


def test_borrow_fails_when_member_suspended(client, member_user, member_token, db_session, book_with_one_copy):
    member_user.is_suspended = True
    db_session.commit()
    response = client.post(f"/borrow/{book_with_one_copy.id}", headers={"Authorization": f"Bearer {member_token}"})
    assert response.status_code == 400


def test_borrow_fails_when_unpaid_fines_over_limit(client, member_user, member_token, db_session, book_with_one_copy):
    from app.core.database import utc_now
    from datetime import timedelta
    from app.models.borrow import BorrowRecord

    db_session.add(
        BorrowRecord(
            member_id=member_user.id,
            copy_id=book_with_one_copy.copies[0].id,
            borrowed_at=utc_now() - timedelta(days=20),
            due_at=utc_now() - timedelta(days=15),
            returned_at=utc_now() - timedelta(days=1),
            is_returned=True,
            fine_amount="150.00",
            fine_paid=False,
        )
    )
    db_session.commit()
    response = client.post(f"/borrow/{book_with_one_copy.id}", headers={"Authorization": f"Bearer {member_token}"})
    assert response.status_code == 400
