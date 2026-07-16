from datetime import timedelta
from threading import Thread

from app.core.database import utc_now
from app.models.book import Book, BookCondition, BookCopy, BookCopyStatus, Genre
from app.models.borrow import BorrowRecord
from app.models.notification import Notification, NotificationType
from app.models.reservation import Reservation, ReservationStatus
from app.models.user import MembershipCategory, User, UserRole
from app.services.reservation_service import process_expired_reservations


def test_reservation_created_when_no_available_copies(client, member_token, member_user, db_session, auth_headers):
    book = Book(title="Reserved", author="Author", isbn="r1", publication_year=2020, genres=[Genre(name="Queue")])
    db_session.add(book)
    db_session.flush()
    copy = BookCopy(book_id=book.id, condition=BookCondition.GOOD, status=BookCopyStatus.BORROWED)
    db_session.add(copy)
    db_session.flush()
    db_session.add(
        BorrowRecord(
            member_id=member_user.id,
            copy_id=copy.id,
            borrowed_at=utc_now() - timedelta(days=1),
            due_at=utc_now() + timedelta(days=13),
        )
    )
    db_session.commit()

    response = client.post(f"/reservations/{book.id}", headers=auth_headers(member_token))
    assert response.status_code == 201
    assert response.json()["status"] == "PENDING"
    assert response.json()["queue_position"] == 1


def test_reservation_rejected_when_copies_available(client, member_token, book_with_one_copy, auth_headers):
    response = client.post(f"/reservations/{book_with_one_copy.id}", headers=auth_headers(member_token))
    assert response.status_code == 400
    assert "borrow it instead" in response.json()["detail"]


def test_member_cannot_exceed_two_active_reservations(
    client, member_token, member_user, db_session, auth_headers
):
    books = []
    for idx in range(3):
        book = Book(title=f"Book {idx}", author="Author", isbn=f"isbn-{idx}", publication_year=2020, genres=[Genre(name=f"G{idx}")])
        db_session.add(book)
        db_session.flush()
        copy = BookCopy(book_id=book.id, condition=BookCondition.GOOD, status=BookCopyStatus.BORROWED)
        db_session.add(copy)
        db_session.flush()
        db_session.add(
            BorrowRecord(
                member_id=member_user.id,
                copy_id=copy.id,
                borrowed_at=utc_now() - timedelta(days=1),
                due_at=utc_now() + timedelta(days=10),
            )
        )
        books.append(book)
    db_session.commit()

    assert client.post(f"/reservations/{books[0].id}", headers=auth_headers(member_token)).status_code == 201
    assert client.post(f"/reservations/{books[1].id}", headers=auth_headers(member_token)).status_code == 201
    third = client.post(f"/reservations/{books[2].id}", headers=auth_headers(member_token))
    assert third.status_code == 400


def test_fifo_order_respected_on_fulfillment(
    client, member_user, second_member_user, member_token, second_member_token, db_session, auth_headers
):
    book = Book(title="FIFO", author="Author", isbn="fifo", publication_year=2020, genres=[Genre(name="FIFO")])
    db_session.add(book)
    db_session.flush()
    copy = BookCopy(book_id=book.id, condition=BookCondition.GOOD, status=BookCopyStatus.BORROWED)
    db_session.add(copy)
    db_session.flush()
    borrower = User(
        email="borrower@example.com",
        password_hash=member_user.password_hash,
        role=UserRole.MEMBER,
        membership_category=MembershipCategory.STUDENT,
        is_email_verified=True,
    )
    db_session.add(borrower)
    db_session.flush()
    borrow = BorrowRecord(member_id=borrower.id, copy_id=copy.id, borrowed_at=utc_now() - timedelta(days=1), due_at=utc_now())
    db_session.add(borrow)
    db_session.commit()

    first = client.post(f"/reservations/{book.id}", headers=auth_headers(member_token)).json()
    second = client.post(f"/reservations/{book.id}", headers=auth_headers(second_member_token)).json()

    borrower_token = client.post("/auth/login", json={"email": borrower.email, "password": "memberpass"}).json()["access_token"]
    client.post(f"/return/{borrow.id}", headers=auth_headers(borrower_token))

    reservations = db_session.query(Reservation).order_by(Reservation.id.asc()).all()
    assert reservations[0].status == ReservationStatus.FULFILLED
    assert reservations[1].status == ReservationStatus.PENDING
    assert reservations[1].queue_position == 1
    assert first["id"] == reservations[0].id
    assert second["id"] == reservations[1].id


def test_auto_fulfillment_on_return_sets_fulfilled_and_notification(
    client, member_token, second_member_user, db_session, auth_headers
):
    book = Book(title="Auto", author="Author", isbn="auto", publication_year=2020, genres=[Genre(name="Auto")])
    db_session.add(book)
    db_session.flush()
    borrower = second_member_user
    copy = BookCopy(book_id=book.id, condition=BookCondition.GOOD, status=BookCopyStatus.BORROWED)
    db_session.add(copy)
    db_session.flush()
    borrow = BorrowRecord(member_id=borrower.id, copy_id=copy.id, borrowed_at=utc_now() - timedelta(days=1), due_at=utc_now())
    db_session.add(borrow)
    db_session.commit()

    reservation = client.post(f"/reservations/{book.id}", headers=auth_headers(member_token)).json()
    borrower_token = client.post("/auth/login", json={"email": borrower.email, "password": "member2pass"}).json()["access_token"]
    response = client.post(f"/return/{borrow.id}", headers=auth_headers(borrower_token))
    assert response.status_code == 200

    db_session.expire_all()
    saved_reservation = db_session.get(Reservation, reservation["id"])
    saved_copy = db_session.get(BookCopy, copy.id)
    notification = db_session.query(Notification).filter_by(reference_id=reservation["id"]).one()
    assert saved_reservation.status == ReservationStatus.FULFILLED
    assert saved_copy.status == BookCopyStatus.ON_HOLD
    assert notification.type == NotificationType.RESERVATION_READY


def test_reservation_expiry_moves_to_next_person_in_queue(
    member_user, second_member_user, db_session
):
    book = Book(title="Expiry", author="Author", isbn="exp", publication_year=2020, genres=[Genre(name="Expiry")])
    db_session.add(book)
    db_session.flush()
    copy = BookCopy(book_id=book.id, condition=BookCondition.GOOD, status=BookCopyStatus.ON_HOLD)
    db_session.add(copy)
    first = Reservation(
        member_id=member_user.id,
        book_id=book.id,
        status=ReservationStatus.FULFILLED,
        queue_position=1,
        created_at=utc_now() - timedelta(days=3),
        fulfilled_at=utc_now() - timedelta(days=3),
        hold_expires_at=utc_now() - timedelta(hours=1),
        notified_at=utc_now() - timedelta(days=3),
    )
    second = Reservation(
        member_id=second_member_user.id,
        book_id=book.id,
        status=ReservationStatus.PENDING,
        queue_position=1,
        created_at=utc_now() - timedelta(days=2),
    )
    db_session.add_all([first, second])
    db_session.commit()

    expired = process_expired_reservations(db_session, now=utc_now())
    db_session.expire_all()
    assert len(expired) == 1
    assert db_session.get(Reservation, first.id).status == ReservationStatus.EXPIRED
    next_reservation = db_session.get(Reservation, second.id)
    assert next_reservation.status == ReservationStatus.FULFILLED
    assert db_session.get(BookCopy, copy.id).status == BookCopyStatus.ON_HOLD


def test_cancelling_reservation_renumbers_queue_positions(
    client, member_token, second_member_token, third_member_token, member_user, second_member_user, third_member_user, db_session, auth_headers
):
    book = Book(title="Cancel", author="Author", isbn="cancel", publication_year=2020, genres=[Genre(name="Cancel")])
    db_session.add(book)
    db_session.flush()
    copy = BookCopy(book_id=book.id, condition=BookCondition.GOOD, status=BookCopyStatus.BORROWED)
    db_session.add(copy)
    db_session.flush()
    db_session.add(
        BorrowRecord(member_id=member_user.id, copy_id=copy.id, borrowed_at=utc_now() - timedelta(days=1), due_at=utc_now())
    )
    db_session.commit()

    first = client.post(f"/reservations/{book.id}", headers=auth_headers(member_token)).json()
    second = client.post(f"/reservations/{book.id}", headers=auth_headers(second_member_token)).json()
    third = client.post(f"/reservations/{book.id}", headers=auth_headers(third_member_token)).json()
    assert third["queue_position"] == 3
    cancel = client.delete(f"/reservations/{second['id']}", headers=auth_headers(second_member_token))
    assert cancel.status_code == 200

    db_session.expire_all()
    pending = db_session.query(Reservation).filter(Reservation.status == ReservationStatus.PENDING).order_by(Reservation.id.asc()).all()
    assert pending[0].id == first["id"]
    assert pending[0].queue_position == 1
    assert pending[1].id == third["id"]
    assert pending[1].queue_position == 2


def test_two_concurrent_returns_only_one_fulfills_same_reservation(
    client, member_user, second_member_user, third_member_user, member_token, auth_headers, db_session
):
    book = Book(title="Concurrent", author="Author", isbn="conc", publication_year=2020, genres=[Genre(name="Concurrent")])
    db_session.add(book)
    db_session.flush()
    copy1 = BookCopy(book_id=book.id, condition=BookCondition.GOOD, status=BookCopyStatus.BORROWED)
    copy2 = BookCopy(book_id=book.id, condition=BookCondition.GOOD, status=BookCopyStatus.BORROWED)
    db_session.add_all([copy1, copy2])
    db_session.flush()
    borrow1 = BorrowRecord(member_id=second_member_user.id, copy_id=copy1.id, borrowed_at=utc_now() - timedelta(days=1), due_at=utc_now())
    borrow2 = BorrowRecord(member_id=third_member_user.id, copy_id=copy2.id, borrowed_at=utc_now() - timedelta(days=1), due_at=utc_now())
    db_session.add_all([borrow1, borrow2])
    db_session.commit()

    client.post(f"/reservations/{book.id}", headers=auth_headers(member_token))
    token2 = client.post("/auth/login", json={"email": second_member_user.email, "password": "member2pass"}).json()["access_token"]
    token3 = client.post("/auth/login", json={"email": third_member_user.email, "password": "member3pass"}).json()["access_token"]

    results = []

    def worker(borrow_id: int, token: str):
        response = client.post(f"/return/{borrow_id}", headers=auth_headers(token))
        results.append(response.status_code)

    threads = [Thread(target=worker, args=(borrow1.id, token2)), Thread(target=worker, args=(borrow2.id, token3))]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    db_session.expire_all()
    fulfilled_count = db_session.query(Reservation).filter(Reservation.status == ReservationStatus.FULFILLED).count()
    on_hold_count = db_session.query(BookCopy).filter(BookCopy.status == BookCopyStatus.ON_HOLD).count()
    assert sorted(results) == [200, 200]
    assert fulfilled_count == 1
    assert on_hold_count == 1


def test_delete_book_with_pending_reservation_is_rejected(
    client, admin_token, member_user, db_session, auth_headers
):
    book = Book(title="Protected", author="Author", isbn="protected", publication_year=2020, genres=[Genre(name="Protected")])
    db_session.add(book)
    db_session.flush()
    copy = BookCopy(book_id=book.id, condition=BookCondition.GOOD, status=BookCopyStatus.AVAILABLE)
    db_session.add(copy)
    db_session.flush()
    db_session.add(
        Reservation(
            member_id=member_user.id,
            book_id=book.id,
            status=ReservationStatus.PENDING,
            queue_position=1,
            created_at=utc_now(),
        )
    )
    db_session.commit()

    response = client.delete(f"/admin/books/{book.id}", headers=auth_headers(admin_token))
    assert response.status_code == 409
    assert "pending or fulfilled reservations" in response.json()["detail"]
