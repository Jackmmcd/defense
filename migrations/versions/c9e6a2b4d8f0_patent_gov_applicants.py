"""patents.gov_applicants: US federal government named as applicant

Since the AIA (2012) the owning organisation may file as applicant, and government owners are often named only
there (e.g. most Air Force applications have no <assignees> block). Government ownership = government assignee OR
government applicant, applied to every year.

Revision ID: c9e6a2b4d8f0
Revises: b8d5f1a3c7e9
"""
from alembic import op

revision = "c9e6a2b4d8f0"
down_revision = "b8d5f1a3c7e9"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        CREATE TABLE patents.gov_applicants (
            kind char(1) NOT NULL,
            doc_id text NOT NULL,
            organization text NOT NULL,
            source text NOT NULL
        )""")
    op.execute("CREATE INDEX ix_gov_applicants_doc ON patents.gov_applicants (kind, doc_id)")


def downgrade() -> None:
    op.execute("DROP TABLE patents.gov_applicants")
