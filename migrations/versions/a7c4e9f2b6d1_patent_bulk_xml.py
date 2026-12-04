"""patents: USPTO weekly bulk XML provenance and rule-based federal-interest coding

Revision ID: a7c4e9f2b6d1
Revises: f6b3d8e2a4c5
"""
from alembic import op

revision = "a7c4e9f2b6d1"
down_revision = "f6b3d8e2a4c5"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # NULL source_file = PatentsView final release; otherwise the USPTO weekly file the document came from
    op.execute("ALTER TABLE patents.documents ADD COLUMN source_file text")
    op.execute("CREATE INDEX ix_patent_documents_source_file ON patents.documents (source_file)")
    op.execute("""
        CREATE TABLE patents.bulk_files (
            file_name text PRIMARY KEY,
            product text NOT NULL,
            file_date date NOT NULL,
            file_size bigint,
            documents integer,
            gov_statements integer,
            loaded_at timestamptz NOT NULL DEFAULT now()
        )""")
    # Agency coding of every federal-interest statement by backend.patents.gov_statement (all years, one method)
    op.execute("""
        CREATE TABLE patents.gov_interest_coded (
            kind char(1) NOT NULL,
            doc_id text NOT NULL,
            level_one text NOT NULL,
            level_two text,
            evidence text NOT NULL
        )""")
    op.execute("CREATE INDEX ix_gov_interest_coded_doc ON patents.gov_interest_coded (kind, doc_id)")


def downgrade() -> None:
    op.execute("DROP TABLE patents.gov_interest_coded")
    op.execute("DROP TABLE patents.bulk_files")
    op.execute("DROP INDEX patents.ix_patent_documents_source_file")
    op.execute("ALTER TABLE patents.documents DROP COLUMN source_file")
