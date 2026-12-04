"""patents.doc_flags: precomputed first assignee and owner type

Revision ID: f6b3d8e2a4c5
Revises: e5a2c7d9f1b3
"""
from alembic import op

revision = "f6b3d8e2a4c5"
down_revision = "e5a2c7d9f1b3"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        ALTER TABLE patents.doc_flags
            ADD COLUMN first_assignee_id text,
            ADD COLUMN first_assignee_name text,
            ADD COLUMN owner_type text
    """)
    op.execute("CREATE INDEX IF NOT EXISTS ix_doc_flags_kind_year ON patents.doc_flags (kind, filing_year)")


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS patents.ix_doc_flags_kind_year")
    op.execute("""
        ALTER TABLE patents.doc_flags
            DROP COLUMN first_assignee_id, DROP COLUMN first_assignee_name, DROP COLUMN owner_type
    """)
