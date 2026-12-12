"""ledger of external operations (tool calls with side effects, model calls that post to an outside service)

Revision ID: 0011
Revises: 0010
"""

import sqlalchemy as sa
from alembic import op

revision = "0011"
down_revision = "0010"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "external_operations",
        sa.Column("id", sa.String(length=40), primary_key=True),
        sa.Column(
            "organization_id",
            sa.String(length=40),
            sa.ForeignKey("organizations.id", ondelete="CASCADE"),
            nullable=False,
            index=True,
        ),
        sa.Column("op_key", sa.String(length=300), nullable=False),
        sa.Column("kind", sa.String(length=20), nullable=False),
        sa.Column("target", sa.String(length=200), nullable=False, server_default=""),
        sa.Column("agent_id", sa.String(length=40), nullable=True),
        sa.Column("run_id", sa.String(length=40), nullable=True, index=True),
        sa.Column("mission_id", sa.String(length=40), nullable=True, index=True),
        sa.Column("task_id", sa.String(length=40), nullable=True),
        sa.Column("status", sa.String(length=12), nullable=False),
        sa.Column("idempotency", sa.String(length=16), nullable=False, server_default="none"),
        sa.Column("attempts", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("settled", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("input_digest", sa.String(length=64), nullable=False, server_default=""),
        sa.Column("output", sa.JSON(), nullable=True),
        sa.Column("error", sa.JSON(), nullable=True),
        sa.Column("history", sa.JSON(), nullable=False),
        sa.Column("resolved_by", sa.String(length=40), nullable=True),
        sa.Column("created_at", sa.Float(), nullable=False),
        sa.Column("updated_at", sa.Float(), nullable=False),
        sa.UniqueConstraint("organization_id", "op_key", name="uq_external_operations_key"),
    )


def downgrade() -> None:
    op.drop_table("external_operations")
