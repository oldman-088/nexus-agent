"""the ledger remembers every transport key and the provider's key-store epoch; index for the provider status screen

Revision ID: 0013
Revises: 0012
"""

import sqlalchemy as sa
from alembic import op

revision = "0013"
down_revision = "0012"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # All additive and nullable / defaulted: rows written before this migration keep working unchanged.
    with op.batch_alter_table("external_operations", schema=None) as batch_op:
        batch_op.add_column(sa.Column("epoch", sa.String(length=40), nullable=True))
        batch_op.add_column(sa.Column("transport_keys", sa.JSON(), nullable=True))
        batch_op.add_column(sa.Column("output_chars", sa.Integer(), nullable=False, server_default="0"))
        batch_op.create_index(
            "ix_external_operations_org_kind_status", ["organization_id", "kind", "status", "target"], unique=False
        )


def downgrade() -> None:
    with op.batch_alter_table("external_operations", schema=None) as batch_op:
        batch_op.drop_index("ix_external_operations_org_kind_status")
        batch_op.drop_column("output_chars")
        batch_op.drop_column("transport_keys")
        batch_op.drop_column("epoch")
