"""add custom-uploaded ambience storage path to agents

Revision ID: 0036
Revises: 0035
Create Date: 2026-12-09

Lets an agent upload its own looping ambience WAV instead of only picking
one of the three bundled presets (app/voice/ambience_service.py). The file
itself lives in Supabase Storage (AMBIENCE_STORAGE_BUCKET); this column just
holds the object's path within that bucket. Nullable and unset by default -
an agent only gets a value here once it actually uploads a file, and
ambience_preset only takes the value "custom" once one exists.
"""
from alembic import op
import sqlalchemy as sa

revision = "0036"
down_revision = "0035"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("agents", sa.Column("ambience_custom_path", sa.Text(), nullable=True))


def downgrade() -> None:
    op.drop_column("agents", "ambience_custom_path")
