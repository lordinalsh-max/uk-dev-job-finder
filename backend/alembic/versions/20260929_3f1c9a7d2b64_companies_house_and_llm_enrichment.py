"""companies house and llm enrichment

Revision ID: 3f1c9a7d2b64
Revises: 07a746e84d86
Create Date: 2026-09-29 19:40:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
import sqlmodel
from alembic import op

import jobfinder.models.types

revision: str = "3f1c9a7d2b64"
down_revision: str | None = "07a746e84d86"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "llmcall",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("purpose", sqlmodel.sql.sqltypes.AutoString(), nullable=False),
        sa.Column("model", sqlmodel.sql.sqltypes.AutoString(), nullable=False),
        sa.Column("input_tokens", sa.Integer(), nullable=False),
        sa.Column("output_tokens", sa.Integer(), nullable=False),
        sa.Column("cache_read_tokens", sa.Integer(), nullable=False),
        sa.Column("cache_write_tokens", sa.Integer(), nullable=False),
        sa.Column("cost_usd", sa.Float(), nullable=False),
        sa.Column("outcome", sqlmodel.sql.sqltypes.AutoString(), nullable=False),
        sa.Column("created_at", jobfinder.models.types.UTCDateTime(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    with op.batch_alter_table("llmcall", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_llmcall_created_at"), ["created_at"], unique=False)
        batch_op.create_index(batch_op.f("ix_llmcall_purpose"), ["purpose"], unique=False)

    op.create_table(
        "llmcache",
        sa.Column("key", sqlmodel.sql.sqltypes.AutoString(), nullable=False),
        sa.Column("purpose", sqlmodel.sql.sqltypes.AutoString(), nullable=False),
        sa.Column("response", sa.JSON(), nullable=False),
        sa.Column("created_at", jobfinder.models.types.UTCDateTime(), nullable=False),
        sa.PrimaryKeyConstraint("key"),
    )

    with op.batch_alter_table("company", schema=None) as batch_op:
        batch_op.add_column(
            sa.Column("key", sqlmodel.sql.sqltypes.AutoString(), nullable=False, server_default="")
        )
        batch_op.add_column(
            sa.Column(
                "lookup_status",
                sqlmodel.sql.sqltypes.AutoString(),
                nullable=False,
                server_default="pending",
            )
        )
        batch_op.add_column(
            sa.Column("looked_up_at", jobfinder.models.types.UTCDateTime(), nullable=True)
        )
        batch_op.add_column(
            sa.Column("registered_name", sqlmodel.sql.sqltypes.AutoString(), nullable=True)
        )
        batch_op.add_column(
            sa.Column("company_status", sqlmodel.sql.sqltypes.AutoString(), nullable=True)
        )
        batch_op.add_column(
            sa.Column("company_type", sqlmodel.sql.sqltypes.AutoString(), nullable=True)
        )
        batch_op.add_column(sa.Column("active_officers", sa.Integer(), nullable=True))
        batch_op.add_column(
            sa.Column("is_recruiter", sa.Boolean(), nullable=False, server_default=sa.false())
        )
        batch_op.add_column(
            sa.Column("summarised_at", jobfinder.models.types.UTCDateTime(), nullable=True)
        )
        batch_op.create_index(batch_op.f("ix_company_key"), ["key"], unique=False)

    with op.batch_alter_table("job", schema=None) as batch_op:
        batch_op.add_column(sa.Column("llm_extraction", sa.JSON(), nullable=True))
        batch_op.add_column(
            sa.Column("llm_input_hash", sqlmodel.sql.sqltypes.AutoString(), nullable=True)
        )


def downgrade() -> None:
    with op.batch_alter_table("job", schema=None) as batch_op:
        batch_op.drop_column("llm_input_hash")
        batch_op.drop_column("llm_extraction")

    with op.batch_alter_table("company", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_company_key"))
        batch_op.drop_column("summarised_at")
        batch_op.drop_column("is_recruiter")
        batch_op.drop_column("active_officers")
        batch_op.drop_column("company_type")
        batch_op.drop_column("company_status")
        batch_op.drop_column("registered_name")
        batch_op.drop_column("looked_up_at")
        batch_op.drop_column("lookup_status")
        batch_op.drop_column("key")

    op.drop_table("llmcache")
    with op.batch_alter_table("llmcall", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_llmcall_purpose"))
        batch_op.drop_index(batch_op.f("ix_llmcall_created_at"))
    op.drop_table("llmcall")
