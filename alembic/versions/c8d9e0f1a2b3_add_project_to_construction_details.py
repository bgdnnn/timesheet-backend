"""add project_id and project_name to construction_details

Revision ID: c8d9e0f1a2b3
Revises: b7e8f9a0c1d2
Create Date: 2026-11-23

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'c8d9e0f1a2b3'
down_revision: Union[str, Sequence[str], None] = 'b7e8f9a0c1d2'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('construction_details', sa.Column('project_id', sa.Integer(), nullable=True))
    op.add_column('construction_details', sa.Column('project_name', sa.String(length=255), nullable=True))
    op.create_index(op.f('ix_construction_details_project_id'), 'construction_details', ['project_id'], unique=False)
    op.create_foreign_key('fk_construction_details_project_id', 'construction_details', 'projects', ['project_id'], ['id'], ondelete='SET NULL')


def downgrade() -> None:
    op.drop_constraint('fk_construction_details_project_id', 'construction_details', type_='foreignkey')
    op.drop_index(op.f('ix_construction_details_project_id'), table_name='construction_details')
    op.drop_column('construction_details', 'project_name')
    op.drop_column('construction_details', 'project_id')
