"""Library settings for configurable timezone."""

from alembic import op
import sqlalchemy as sa


revision = "0003_library_settings"
down_revision = "0002_phase2_features"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "library_settings",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("timezone_name", sa.String(length=100), nullable=False),
    )
    op.execute("INSERT INTO library_settings (id, timezone_name) VALUES (1, 'Asia/Kolkata')")


def downgrade() -> None:
    op.drop_table("library_settings")
