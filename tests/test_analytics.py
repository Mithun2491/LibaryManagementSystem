from decimal import Decimal


ANALYTICS_ENDPOINTS = [
    "/analytics/top-books",
    "/analytics/top-members",
    "/analytics/genre-popularity",
    "/analytics/avg-borrow-duration",
    "/analytics/book-aging",
    "/analytics/outstanding-fines",
    "/analytics/stock-status",
]


def test_top_books_returns_correct_descending_order(client, admin_token, analytics_seed_data, auth_headers):
    response = client.get("/analytics/top-books", headers=auth_headers(admin_token))
    assert response.status_code == 200
    body = response.json()
    assert len(body) == 10
    assert body[0]["title"] == analytics_seed_data["top_books"][0].title
    assert body[0]["borrow_count"] > body[1]["borrow_count"]
    assert body[-1]["title"] == analytics_seed_data["top_books"][9].title


def test_genre_popularity_percentages_sum_to_approximately_100(client, admin_token, analytics_seed_data, auth_headers):
    response = client.get("/analytics/genre-popularity", headers=auth_headers(admin_token))
    assert response.status_code == 200
    total = sum(Decimal(item["borrow_percentage"]) for item in response.json())
    assert total.quantize(Decimal("0.01")) == Decimal("100.00")


def test_avg_borrow_duration_excludes_active_borrows(client, admin_token, analytics_seed_data, auth_headers):
    response = client.get("/analytics/avg-borrow-duration", headers=auth_headers(admin_token))
    assert response.status_code == 200
    by_category = {item["membership_category"]: Decimal(item["average_days"]) for item in response.json()}
    assert by_category["FACULTY"] == Decimal("10.00")


def test_book_aging_includes_zero_and_old_borrows_and_excludes_recent(client, admin_token, analytics_seed_data, auth_headers):
    response = client.get("/analytics/book-aging", headers=auth_headers(admin_token))
    assert response.status_code == 200
    titles = {item["title"] for item in response.json()}
    assert analytics_seed_data["book_aging"]["zero"].title in titles
    assert analytics_seed_data["book_aging"]["old"].title in titles
    assert analytics_seed_data["book_aging"]["recent"].title not in titles
    assert analytics_seed_data["book_aging"]["deleted_old"].title not in titles


def test_outstanding_fines_sums_exact_decimal_values(client, admin_token, analytics_seed_data, auth_headers):
    response = client.get("/analytics/outstanding-fines", headers=auth_headers(admin_token))
    assert response.status_code == 200
    body = response.json()
    assert body[0]["email"] == analytics_seed_data["members"]["student"].email
    assert Decimal(body[0]["total_unpaid_fines"]) == Decimal("20.00")


def test_member_cannot_access_any_analytics_endpoint(client, member_token, auth_headers):
    for endpoint in ANALYTICS_ENDPOINTS:
        response = client.get(endpoint, headers=auth_headers(member_token))
        assert response.status_code == 403
