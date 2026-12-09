"""add per-agent background ambience settings

Revision ID: 0035
Revises: 0034
Create Date: 2026-12-09

Lets an agent mix a faint looping ambient sound (office chatter, call-center
hum, keyboard typing) under its own TTS voice, only while it's actually
speaking - Twilio, Plivo, and the browser widget only (not the Realtime
bridge). Off by default so every existing agent behaves unchanged; the
preset/volume columns carry sensible defaults so an agent that later flips
ambience_enabled on gets a reasonable experience without having to also set
the other two first.
"""
from alembic import op
import sqlalchemy as sa

revision = "0035"
down_revision = "0034"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("agents", sa.Column("ambience_enabled", sa.Boolean(), nullable=False, server_default="false"))
    op.add_column("agents", sa.Column("ambience_preset", sa.String(30), nullable=False, server_default="office"))
    op.add_column("agents", sa.Column("ambience_volume", sa.Integer(), nullable=False, server_default="20"))


def downgrade() -> None:
    op.drop_column("agents", "ambience_volume")
    op.drop_column("agents", "ambience_preset")
    op.drop_column("agents", "ambience_enabled")
