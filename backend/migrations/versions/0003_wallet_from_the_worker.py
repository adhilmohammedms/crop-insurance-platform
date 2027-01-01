"""the worker fills in the farmer's test-rupee account, because the API no longer has the secret for it"""

import sqlalchemy as sa
from alembic import op

revision = '0003'
down_revision = '0002'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.alter_column('farmers', 'wallet', existing_type=sa.String(length=42), nullable=True)


def downgrade() -> None:
    op.alter_column('farmers', 'wallet', existing_type=sa.String(length=42), nullable=False)
