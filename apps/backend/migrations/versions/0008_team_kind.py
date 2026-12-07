"""temporary mission teams: team kind and owning mission

Revision ID: 0008
Revises: 0007
"""

import sqlalchemy as sa
from alembic import op

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Existing teams all become "permanent" (server default), so nothing the owner made changes.
    with op.batch_alter_table("teams", schema=None) as batch_op:
        batch_op.add_column(sa.Column("kind", sa.String(length=12), server_default="permanent", nullable=False))
        batch_op.add_column(sa.Column("mission_id", sa.String(length=40), nullable=True))
        batch_op.create_index("ix_teams_mission_id", ["mission_id"])


def downgrade() -> None:
    with op.batch_alter_table("teams", schema=None) as batch_op:
        batch_op.drop_index("ix_teams_mission_id")
        batch_op.drop_column("mission_id")
        batch_op.drop_column("kind")
