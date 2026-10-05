"""scheduler cycles

Revision ID: c51e2d7a9f30
Revises: b413a2113376
Create Date: 2026-10-04 10:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
import sqlmodel
from alembic import op

import jobfinder.models.types

revision: str = "c51e2d7a9f30"
down_revision: str | None = "b413a2113376"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "schedulercycle",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("started_at", jobfinder.models.types.UTCDateTime(), nullable=False),
        sa.Column("finished_at", jobfinder.models.types.UTCDateTime(), nullable=True),
        sa.Column("outcome", sqlmodel.sql.sqltypes.AutoString(), nullable=False),
        sa.Column("sources_run", sa.Integer(), nullable=False),
        sa.Column("error_message", sqlmodel.sql.sqltypes.AutoString(), nullable=True),
        sa.PrimaryKeyConstraint("id"),
    )
    with op.batch_alter_table("schedulercycle", schema=None) as batch_op:
        batch_op.create_index(
            batch_op.f("ix_schedulercycle_started_at"), ["started_at"], unique=False
        )


def downgrade() -> None:
    with op.batch_alter_table("schedulercycle", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_schedulercycle_started_at"))
    op.drop_table("schedulercycle")
