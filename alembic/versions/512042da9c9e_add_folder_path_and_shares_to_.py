"""add_folder_path_and_shares_to_construction_details

Revision ID: 512042da9c9e
Revises: c8d9e0f1a2b3
Create Date: 2026-11-23 09:58:52.807236

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '512042da9c9e'
down_revision: Union[str, Sequence[str], None] = 'c8d9e0f1a2b3'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column('construction_details', sa.Column('folder_path', sa.String(length=500), nullable=True))
    op.create_index(op.f('ix_construction_details_folder_path'), 'construction_details', ['folder_path'], unique=False)

    op.create_table(
        'construction_detail_shares',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('project_id', sa.Integer(), nullable=True),
        sa.Column('detail_id', sa.Integer(), nullable=True),
        sa.Column('user_id', sa.Integer(), nullable=False),
        sa.Column('user_email', sa.String(length=255), nullable=False),
        sa.Column('shared_by', sa.String(length=255), nullable=False),
        sa.Column('created_at', sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.ForeignKeyConstraint(['project_id'], ['projects.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['detail_id'], ['construction_details.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['user_id'], ['users.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('project_id', 'user_id', name='uq_detail_shares_project_user'),
        sa.UniqueConstraint('detail_id', 'user_id', name='uq_detail_shares_detail_user')
    )
    op.create_index(op.f('ix_construction_detail_shares_project_id'), 'construction_detail_shares', ['project_id'], unique=False)
    op.create_index(op.f('ix_construction_detail_shares_detail_id'), 'construction_detail_shares', ['detail_id'], unique=False)
    op.create_index(op.f('ix_construction_detail_shares_user_id'), 'construction_detail_shares', ['user_id'], unique=False)
    op.create_index(op.f('ix_construction_detail_shares_user_email'), 'construction_detail_shares', ['user_email'], unique=False)


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_index(op.f('ix_construction_detail_shares_user_email'), table_name='construction_detail_shares')
    op.drop_index(op.f('ix_construction_detail_shares_user_id'), table_name='construction_detail_shares')
    op.drop_index(op.f('ix_construction_detail_shares_detail_id'), table_name='construction_detail_shares')
    op.drop_index(op.f('ix_construction_detail_shares_project_id'), table_name='construction_detail_shares')
    op.drop_table('construction_detail_shares')
    op.drop_index(op.f('ix_construction_details_folder_path'), table_name='construction_details')
    op.drop_column('construction_details', 'folder_path')
