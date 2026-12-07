"""missions started from the manager chat keep the conversation they came from

Revision ID: 0009
Revises: 0008
"""

import sqlalchemy as sa
from alembic import op

revision = "0009"
down_revision = "0008"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Nullable: every mission that exists today simply has no conversation.
    with op.batch_alter_table("missions", schema=None) as batch_op:
        batch_op.add_column(sa.Column("conversation_id", sa.String(length=40), nullable=True))
        batch_op.create_index("ix_missions_conversation_id", ["conversation_id"])


def downgrade() -> None:
    with op.batch_alter_table("missions", schema=None) as batch_op:
        batch_op.drop_index("ix_missions_conversation_id")
        batch_op.drop_column("conversation_id")
