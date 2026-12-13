"""add admin_access_grants table

Revision ID: 0037
Revises: 0036
Create Date: 2026-12-11

Lets the main admin (app/routers/admin.py's ADMIN_EMAIL) grant other portal
users full admin access without sharing that account's own credentials -
each granted user signs into the admin portal with their own email/password
and is checked against this table the same way user_kb_permissions already
gates Global KB access.
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import UUID

revision = "0037"
down_revision = "0036"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "admin_access_grants",
        sa.Column("user_id",    UUID(as_uuid=False), primary_key=True),
        sa.Column("email",      sa.String(255),      nullable=False),
        sa.Column("granted_at", sa.TIMESTAMP(timezone=True), server_default=sa.text("now()")),
        sa.Column("granted_by", UUID(as_uuid=False), nullable=True),
    )


def downgrade() -> None:
    op.drop_table("admin_access_grants")
