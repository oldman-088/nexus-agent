"""message delivery tracking and de-duplication

Revision ID: 0007
Revises: 0006
"""

import sqlalchemy as sa
from alembic import op

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("agent_messages", schema=None) as batch_op:
        batch_op.add_column(sa.Column("status", sa.String(length=12), server_default="sent", nullable=False))
        batch_op.add_column(sa.Column("delivered_at", sa.Float(), nullable=True))
        batch_op.add_column(sa.Column("acked_at", sa.Float(), nullable=True))
        batch_op.add_column(sa.Column("dedup_key", sa.String(length=120), nullable=True))
        batch_op.create_index("uq_agent_messages_dedup", ["organization_id", "dedup_key"], unique=True)


def downgrade() -> None:
    with op.batch_alter_table("agent_messages", schema=None) as batch_op:
        batch_op.drop_index("uq_agent_messages_dedup")
        batch_op.drop_column("dedup_key")
        batch_op.drop_column("acked_at")
        batch_op.drop_column("delivered_at")
        batch_op.drop_column("status")
