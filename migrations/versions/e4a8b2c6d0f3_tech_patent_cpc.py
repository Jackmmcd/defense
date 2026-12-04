"""tech.patent_cpc: every CPC code of each defense-relevant patent (patents.doc_flags universe)

patents.cpc keeps full classifications only for documents with a defense/topic prefix; the technology lens needs
all codes (e.g. C12N, H04W, H01M) for every document in the universe, taken from the same Master Classification
File vintage.

Revision ID: e4a8b2c6d0f3
Revises: d2f7a9c3e5b1
"""
from alembic import op

revision = "e4a8b2c6d0f3"
down_revision = "d2f7a9c3e5b1"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        CREATE TABLE tech.patent_cpc (
            kind char(1) NOT NULL,
            doc_id text NOT NULL,
            seq integer NOT NULL,
            cpc_group text NOT NULL,
            first boolean NOT NULL,
            source text NOT NULL,
            PRIMARY KEY (kind, doc_id, seq)
        )""")


def downgrade() -> None:
    op.execute("DROP TABLE tech.patent_cpc")
