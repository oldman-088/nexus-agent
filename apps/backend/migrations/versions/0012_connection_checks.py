"""remember the last check of each connection (state, latency, last time it was reachable)

Revision ID: 0012
Revises: 0011
"""

import sqlalchemy as sa
from alembic import op

revision = "0012"
down_revision = "0011"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # All nullable: a connection that was never checked simply shows as "untested".
    with op.batch_alter_table("provider_connections", schema=None) as batch_op:
        batch_op.add_column(sa.Column("last_check_at", sa.Float(), nullable=True))
        batch_op.add_column(sa.Column("last_ok_at", sa.Float(), nullable=True))
        batch_op.add_column(sa.Column("last_state", sa.String(length=20), nullable=True))
        batch_op.add_column(sa.Column("last_detail", sa.String(length=200), nullable=True))
        batch_op.add_column(sa.Column("last_latency_ms", sa.Integer(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("provider_connections", schema=None) as batch_op:
        for col in ("last_latency_ms", "last_detail", "last_state", "last_ok_at", "last_check_at"):
            batch_op.drop_column(col)
