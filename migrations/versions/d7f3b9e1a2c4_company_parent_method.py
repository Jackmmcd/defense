"""How a company's parent link was made: published, name_family or manual

Revision ID: d7f3b9e1a2c4
Revises: c4e8a1b2d9f3
Create Date: 2026-11-19 20:00:00.000000

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = 'd7f3b9e1a2c4'
down_revision: Union[str, Sequence[str], None] = 'c4e8a1b2d9f3'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # 'manual' with a NULL parent means a reviewer marked the company standalone; automatic
    # grouping leaves it alone.
    op.add_column('companies', sa.Column('parent_method', sa.String(20)))
    op.execute("UPDATE companies SET parent_method = 'published' WHERE parent_company_id IS NOT NULL")


def downgrade() -> None:
    op.drop_column('companies', 'parent_method')
