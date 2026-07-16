from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

try:
    from faker import Faker
except ModuleNotFoundError:
    class Faker:  # pragma: no cover - lightweight fallback for environments without faker installed
        counter = 0

        @classmethod
        def seed(cls, _: int):
            cls.counter = 0

        @property
        def unique(self):
            return self

        def name(self):
            self.__class__.counter += 1
            return f"Author {self.counter}"

        def isbn13(self):
            self.__class__.counter += 1
            return f"978000000{self.counter:04d}"

from app.core.database import Base, get_db, utc_now
from app.core.security import hash_password
from app.main import app
from app.models.book import Book, BookCondition, BookCopy, BookCopyStatus, BookRating, Genre
from app.models.borrow import BorrowRecord
from app.models.holiday import Holiday
from app.models.notification import Notification, NotificationType
from app.models.reservation import Reservation, ReservationStatus
from app.models.user import MembershipCategory, User, UserRole


@pytest.fixture(scope="session")
def db_url(tmp_path_factory):
    db_file = tmp_path_factory.mktemp("db") / "test.db"
    return f"sqlite:///{db_file}"


@pytest.fixture(scope="session")
def engine(db_url):
    engine = create_engine(db_url, connect_args={"check_same_thread": False}, future=True)
    yield engine


@pytest.fixture(scope="session")
def session_factory(engine):
    return sessionmaker(bind=engine, autoflush=False, autocommit=False, future=True, expire_on_commit=False)


@pytest.fixture(autouse=True)
def reset_database(engine):
    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)
    yield


@pytest.fixture(scope="function")
def db_session(session_factory):
    session = session_factory()
    yield session
    session.close()


@pytest.fixture(scope="function")
def client(session_factory):
    def override_get_db():
        db = session_factory()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_get_db
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()


@pytest.fixture
def admin_user(db_session: Session):
    user = User(
        email="admin@example.com",
        password_hash=hash_password("adminpass"),
        role=UserRole.ADMIN,
        is_email_verified=True,
    )
    db_session.add(user)
    db_session.commit()
    db_session.refresh(user)
    return user


@pytest.fixture
def member_user(db_session: Session):
    user = User(
        email="member@example.com",
        password_hash=hash_password("memberpass"),
        role=UserRole.MEMBER,
        membership_category=MembershipCategory.STUDENT,
        is_email_verified=True,
    )
    db_session.add(user)
    db_session.commit()
    db_session.refresh(user)
    return user


@pytest.fixture
def unverified_member(db_session: Session):
    user = User(
        email="unverified@example.com",
        password_hash=hash_password("memberpass"),
        role=UserRole.MEMBER,
        membership_category=MembershipCategory.STUDENT,
        is_email_verified=False,
    )
    db_session.add(user)
    db_session.commit()
    db_session.refresh(user)
    return user


@pytest.fixture
def admin_token(client, admin_user):
    response = client.post("/auth/login", json={"email": admin_user.email, "password": "adminpass"})
    return response.json()["access_token"]


@pytest.fixture
def member_token(client, member_user):
    response = client.post("/auth/login", json={"email": member_user.email, "password": "memberpass"})
    return response.json()["access_token"]


@pytest.fixture
def second_member_user(db_session: Session):
    user = User(
        email="member2@example.com",
        password_hash=hash_password("member2pass"),
        role=UserRole.MEMBER,
        membership_category=MembershipCategory.STUDENT,
        is_email_verified=True,
    )
    db_session.add(user)
    db_session.commit()
    db_session.refresh(user)
    return user


@pytest.fixture
def second_member_token(client, second_member_user):
    response = client.post("/auth/login", json={"email": second_member_user.email, "password": "member2pass"})
    return response.json()["access_token"]


@pytest.fixture
def third_member_user(db_session: Session):
    user = User(
        email="member3@example.com",
        password_hash=hash_password("member3pass"),
        role=UserRole.MEMBER,
        membership_category=MembershipCategory.STUDENT,
        is_email_verified=True,
    )
    db_session.add(user)
    db_session.commit()
    db_session.refresh(user)
    return user


@pytest.fixture
def third_member_token(client, third_member_user):
    response = client.post("/auth/login", json={"email": third_member_user.email, "password": "member3pass"})
    return response.json()["access_token"]


@pytest.fixture
def book_with_one_copy(db_session: Session):
    genre = Genre(name="Fiction")
    book = Book(title="1984", author="George Orwell", isbn="123", publication_year=1949, genres=[genre])
    db_session.add(book)
    db_session.flush()
    copy = BookCopy(book_id=book.id, condition=BookCondition.GOOD, status=BookCopyStatus.AVAILABLE)
    db_session.add(copy)
    db_session.commit()
    db_session.refresh(book)
    return book


@pytest.fixture
def holiday_tomorrow(db_session: Session):
    holiday = Holiday(date=(datetime.now(timezone.utc) + timedelta(days=14)).date(), description="Holiday")
    db_session.add(holiday)
    db_session.commit()
    return holiday


@pytest.fixture
def auth_headers():
    def _headers(token: str):
        return {"Authorization": f"Bearer {token}"}

    return _headers


@pytest.fixture
def analytics_seed_data(db_session: Session):
    fake = Faker()
    Faker.seed(1234)

    def create_member(email: str, category: MembershipCategory):
        member = User(
            email=email,
            password_hash=hash_password("memberpass"),
            role=UserRole.MEMBER,
            membership_category=category,
            is_email_verified=True,
        )
        db_session.add(member)
        db_session.flush()
        return member

    def create_book(title: str, genre_names: list[str], *, is_deleted: bool = False):
        genres = []
        for name in genre_names:
            genre = db_session.query(Genre).filter_by(name=name).one_or_none()
            if genre is None:
                genre = Genre(name=name)
                db_session.add(genre)
                db_session.flush()
            genres.append(genre)
        book = Book(
            title=title,
            author=fake.name(),
            isbn=fake.unique.isbn13(),
            publication_year=2020,
            genres=genres,
            is_deleted=is_deleted,
        )
        db_session.add(book)
        db_session.flush()
        copy = BookCopy(book_id=book.id, condition=BookCondition.GOOD, status=BookCopyStatus.AVAILABLE)
        db_session.add(copy)
        db_session.flush()
        return book, copy

    def add_borrow(member: User, copy: BookCopy, *, borrowed_days_ago: int, duration_days: int, fine_amount="0.00", fine_paid=True, returned=True):
        borrowed_at = utc_now() - timedelta(days=borrowed_days_ago)
        record = BorrowRecord(
            member_id=member.id,
            copy_id=copy.id,
            borrowed_at=borrowed_at,
            due_at=borrowed_at + timedelta(days=max(duration_days - 1, 1)),
            returned_at=borrowed_at + timedelta(days=duration_days) if returned else None,
            is_returned=returned,
            fine_amount=fine_amount,
            fine_paid=fine_paid,
        )
        db_session.add(record)
        return record

    student = create_member("analytics-student@example.com", MembershipCategory.STUDENT)
    faculty = create_member("analytics-faculty@example.com", MembershipCategory.FACULTY)
    public = create_member("analytics-public@example.com", MembershipCategory.GENERAL_PUBLIC)

    top_books = []
    for idx, count in enumerate(range(12, 0, -1), start=1):
        genre = "Sci-Fi" if idx % 2 else "Fantasy"
        book, copy = create_book(f"Top Book {idx}", [genre])
        top_books.append(book)
        for borrow_idx in range(count):
            add_borrow(public, copy, borrowed_days_ago=5 + (borrow_idx % 10), duration_days=3)

    zero_borrow_book, _ = create_book("Zero Borrow Book", ["History"])
    old_borrow_book, old_copy = create_book("Old Borrow Book", ["History"])
    recent_borrow_book, recent_copy = create_book("Recent Borrow Book", ["History"])
    deleted_old_book, deleted_old_copy = create_book("Deleted Old Book", ["History"], is_deleted=True)

    add_borrow(student, old_copy, borrowed_days_ago=210, duration_days=5)
    add_borrow(student, recent_copy, borrowed_days_ago=60, duration_days=4)
    add_borrow(student, deleted_old_copy, borrowed_days_ago=220, duration_days=4)

    avg_student_book, avg_student_copy = create_book("Avg Student", ["Education"])
    avg_faculty_book, avg_faculty_copy = create_book("Avg Faculty", ["Education"])
    avg_active_book, avg_active_copy = create_book("Avg Active Faculty", ["Education"])
    add_borrow(student, avg_student_copy, borrowed_days_ago=8, duration_days=4)
    add_borrow(student, avg_student_copy, borrowed_days_ago=12, duration_days=6)
    add_borrow(faculty, avg_faculty_copy, borrowed_days_ago=15, duration_days=10)
    add_borrow(faculty, avg_active_copy, borrowed_days_ago=2, duration_days=20, returned=False)

    fine_book, fine_copy = create_book("Fine Book", ["Finance"])
    add_borrow(student, fine_copy, borrowed_days_ago=25, duration_days=5, fine_amount="12.35", fine_paid=False)
    add_borrow(student, fine_copy, borrowed_days_ago=24, duration_days=5, fine_amount="7.65", fine_paid=False)
    add_borrow(public, fine_copy, borrowed_days_ago=23, duration_days=5, fine_amount="4.10", fine_paid=False)

    damaged_book, damaged_copy = create_book("Damaged Book", ["Ops"])
    damaged_copy.status = BookCopyStatus.DAMAGED
    on_hold_book, on_hold_copy = create_book("On Hold Book", ["Ops"])
    on_hold_copy.status = BookCopyStatus.ON_HOLD
    borrowed_book, borrowed_copy = create_book("Borrowed Status Book", ["Ops"])
    borrowed_copy.status = BookCopyStatus.BORROWED

    db_session.commit()

    return {
        "members": {"student": student, "faculty": faculty, "public": public},
        "top_books": top_books,
        "book_aging": {
            "zero": zero_borrow_book,
            "old": old_borrow_book,
            "recent": recent_borrow_book,
            "deleted_old": deleted_old_book,
        },
        "stock_books": {
            "damaged": damaged_book,
            "on_hold": on_hold_book,
            "borrowed": borrowed_book,
        },
    }
