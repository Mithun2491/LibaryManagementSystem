"""
One-time script to create an ADMIN user directly in the database.
Run this once from your project root (with venv activated):

    python seed_admin.py

Then log in via POST /auth/login in Swagger using the email/password below.
"""
from app.core.database import SessionLocal
from app.core.security import hash_password
from app.models.user import User, UserRole

ADMIN_EMAIL = "admin@library.com"
ADMIN_PASSWORD = "AdminPass123!"

db = SessionLocal()
try:
    existing = db.query(User).filter(User.email == ADMIN_EMAIL).first()
    if existing:
        print(f"Admin already exists: {ADMIN_EMAIL}")
    else:
        admin = User(
            email=ADMIN_EMAIL,
            password_hash=hash_password(ADMIN_PASSWORD),
            role=UserRole.ADMIN,
            is_email_verified=True,
            membership_category=None,
        )
        db.add(admin)
        db.commit()
        print(f"Admin created: {ADMIN_EMAIL} / {ADMIN_PASSWORD}")
finally:
    db.close()