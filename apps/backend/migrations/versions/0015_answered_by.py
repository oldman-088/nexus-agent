"""which connection really produced an answer, apart from the agent's primary one

NULL on older rows: they are counted under the primary connection, as before.

Revision ID: 0015
Revises: 0014
"""

import sqlalchemy as sa
from alembic import op

revision = "0015"
down_revision = "0014"
branch_labels = None
depends_on = None


def upgrade() -> None:
    for table in ("external_operations", "runs"):
        with op.batch_alter_table(table, schema=None) as batch_op:
            batch_op.add_column(sa.Column("answered_by", sa.String(length=40), nullable=True))


def downgrade() -> None:
    for table in ("external_operations", "runs"):
        with op.batch_alter_table(table, schema=None) as batch_op:
            batch_op.drop_column("answered_by")
