"""patents.assignees.raw_organization: the owner name as printed on the document

PatentsView's disambiguated names can merge distinct government owners (a Secretary of Commerce patent filed
under a "Secretary of the Air Force" entity), so government ownership is decided on the raw name.

Revision ID: b8d5f1a3c7e9
Revises: a7c4e9f2b6d1
"""
from alembic import op

revision = "b8d5f1a3c7e9"
down_revision = "a7c4e9f2b6d1"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE patents.assignees ADD COLUMN raw_organization text")


def downgrade() -> None:
    op.execute("ALTER TABLE patents.assignees DROP COLUMN raw_organization")
