"""reconciliation of operations whose outcome is unknown, and the text a repeat must send

Revision ID: 0016
Revises: 0015
"""

import sqlalchemy as sa
from alembic import op

revision = "0016"
down_revision = "0015"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("external_operations", schema=None) as batch_op:
        batch_op.add_column(sa.Column("request", sa.Text(), nullable=True))
    op.create_table(
        "operation_recoveries",
        sa.Column("id", sa.String(length=40), nullable=False),
        sa.Column("organization_id", sa.String(length=40), nullable=False),
        sa.Column("operation_id", sa.String(length=40), nullable=False),
        sa.Column("op_key", sa.String(length=300), nullable=False),
        sa.Column("mission_id", sa.String(length=40), nullable=False),
        sa.Column("task_id", sa.String(length=40), nullable=True),
        sa.Column("connection_id", sa.String(length=40), nullable=True),
        sa.Column("state", sa.String(length=20), nullable=False),
        sa.Column("decision", sa.String(length=40), nullable=True),
        sa.Column("checks", sa.Integer(), nullable=False),
        sa.Column("max_checks", sa.Integer(), nullable=False),
        sa.Column("next_check_at", sa.Float(), nullable=False),
        sa.Column("last_checked_at", sa.Float(), nullable=True),
        sa.Column("lease_owner", sa.String(length=40), nullable=True),
        sa.Column("lease_until", sa.Float(), nullable=True),
        sa.Column("last_error", sa.JSON(), nullable=True),
        sa.Column("history", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.Float(), nullable=False),
        sa.Column("updated_at", sa.Float(), nullable=False),
        sa.ForeignKeyConstraint(["mission_id"], ["missions.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["organization_id"], ["organizations.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("operation_id", name="uq_operation_recoveries_operation"),
    )
    op.create_index("ix_operation_recoveries_state_next", "operation_recoveries", ["state", "next_check_at"])
    op.create_index("ix_operation_recoveries_mission_id", "operation_recoveries", ["mission_id"])
    op.create_index("ix_operation_recoveries_organization_id", "operation_recoveries", ["organization_id"])


def downgrade() -> None:
    op.drop_table("operation_recoveries")
    with op.batch_alter_table("external_operations", schema=None) as batch_op:
        batch_op.drop_column("request")
