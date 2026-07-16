from app.models.book import Book, BookCondition, BookCopy, Genre


def _create_book(db_session, *, title: str, author: str, genre_name: str):
    genre = db_session.query(Genre).filter_by(name=genre_name).one_or_none()
    if genre is None:
        genre = Genre(name=genre_name)
        db_session.add(genre)
        db_session.flush()
    book = Book(title=title, author=author, isbn=title, publication_year=2020, genres=[genre])
    db_session.add(book)
    db_session.flush()
    db_session.add(BookCopy(book_id=book.id, condition=BookCondition.GOOD))
    db_session.commit()
    return book


def test_books_pagination_returns_total_and_total_pages(client, member_token, db_session):
    for idx in range(25):
        _create_book(db_session, title=f"Book {idx}", author="Shared Author", genre_name="Fiction")

    response = client.get("/books?page=2&page_size=10", headers={"Authorization": f"Bearer {member_token}"})
    assert response.status_code == 200
    body = response.json()
    assert body["total"] == 25
    assert body["page"] == 2
    assert body["page_size"] == 10
    assert body["total_pages"] == 3
    assert len(body["items"]) == 10


def test_books_filter_by_genre_returns_only_matching_books(client, member_token, db_session):
    _create_book(db_session, title="Sci One", author="Author A", genre_name="Sci-Fi")
    _create_book(db_session, title="Fantasy One", author="Author B", genre_name="Fantasy")

    response = client.get("/books?genre=Sci-Fi", headers={"Authorization": f"Bearer {member_token}"})
    assert response.status_code == 200
    items = response.json()["items"]
    assert len(items) == 1
    assert items[0]["title"] == "Sci One"


def test_books_filter_by_author_returns_only_matching_books(client, member_token, db_session):
    _create_book(db_session, title="Book A", author="Exact Author", genre_name="Drama")
    _create_book(db_session, title="Book B", author="Different Author", genre_name="Drama")

    response = client.get("/books?author=Exact%20Author", headers={"Authorization": f"Bearer {member_token}"})
    assert response.status_code == 200
    items = response.json()["items"]
    assert len(items) == 1
    assert items[0]["author"] == "Exact Author"


def test_books_filter_treats_sql_injection_input_as_literal(client, member_token, db_session):
    _create_book(db_session, title="Safe Book", author="Normal Author", genre_name="Mystery")

    response = client.get(
        "/books?author=%27%3B%20DROP%20TABLE%20books%3B%20--",
        headers={"Authorization": f"Bearer {member_token}"},
    )
    assert response.status_code == 200
    assert response.json()["items"] == []

    follow_up = client.get("/books", headers={"Authorization": f"Bearer {member_token}"})
    assert follow_up.status_code == 200
    assert follow_up.json()["total"] == 1
