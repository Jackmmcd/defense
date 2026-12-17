"""patents.applicants and patents.applicant_company_match: organization applicants linked to companies

Since the AIA (2012) a company is often named only as applicant on its published applications; PatentsView's
assignee table covers about a third of applications. The research owner series keep using assignees only (so the
series do not break), but company patent pages count a document as the company's when the company is its assignee
OR an organization applicant.

Revision ID: d4b7e1a9c3f5
Revises: e8a4c2d6f1b3
"""
from alembic import op

revision = "d4b7e1a9c3f5"
down_revision = "e8a4c2d6f1b3"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        CREATE TABLE patents.applicants (
            kind char(1) NOT NULL,
            doc_id text NOT NULL,
            seq integer NOT NULL,
            organization text NOT NULL,
            source text NOT NULL,
            PRIMARY KEY (kind, doc_id, seq)
        )""")
    op.execute("CREATE INDEX ix_applicants_org ON patents.applicants (organization)")
    op.execute("""
        CREATE TABLE patents.applicant_company_match (
            organization text PRIMARY KEY,
            company_id integer,
            group_company_id integer,
            match_method text
        )""")


def downgrade() -> None:
    op.execute("DROP TABLE patents.applicant_company_match")
    op.execute("DROP TABLE patents.applicants")
