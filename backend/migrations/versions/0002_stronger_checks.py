"""fingerprint of the small pictures, and a mark that ties the database to one blockchain"""

import sqlalchemy as sa
from alembic import op

revision = '0002'
down_revision = '0001'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column('claim_files', sa.Column('shown_sha256', sa.String(length=64), nullable=True))
    op.add_column('claim_files', sa.Column('looks_like', sa.String(length=12), nullable=True))
    op.add_column('scans', sa.Column('gsd_m', sa.Float(), nullable=True))
    op.add_column('chain_deployment', sa.Column('anchor_block', sa.BigInteger(), nullable=True))
    op.add_column('chain_deployment', sa.Column('anchor_hash', sa.String(length=66), nullable=True))
    op.add_column('chain_deployment', sa.Column('problem', sa.String(length=300), nullable=True))


def downgrade() -> None:
    op.drop_column('chain_deployment', 'problem')
    op.drop_column('chain_deployment', 'anchor_hash')
    op.drop_column('chain_deployment', 'anchor_block')
    op.drop_column('scans', 'gsd_m')
    op.drop_column('claim_files', 'looks_like')
    op.drop_column('claim_files', 'shown_sha256')
