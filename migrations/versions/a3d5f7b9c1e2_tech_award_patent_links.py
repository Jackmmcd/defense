"""tech.award_patent_links: content similarity between technology contract announcements and patents

Revision ID: a3d5f7b9c1e2
Revises: f8c1d3e5a7b9
"""
from alembic import op

revision = "a3d5f7b9c1e2"
down_revision = "f8c1d3e5a7b9"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
    CREATE TABLE tech.award_patent_links (
        award_action_id bigint NOT NULL REFERENCES award_actions(id) ON DELETE CASCADE,
        area text NOT NULL, kind text NOT NULL, doc_id text NOT NULL,
        own_group boolean NOT NULL, rank int NOT NULL, score real NOT NULL, shared_terms text[] NOT NULL,
        PRIMARY KEY (award_action_id, area, kind, doc_id));
    CREATE INDEX ix_tech_award_patent_links_doc ON tech.award_patent_links (kind, doc_id);
    COMMENT ON TABLE tech.award_patent_links IS 'Per technology-tagged award: most similar patents in the same area (TF-IDF cosine on 1-3 word terms), overall (own_group false) and among the awardee group''s own patents (own_group true)';
    """)


def downgrade() -> None:
    op.execute("DROP TABLE tech.award_patent_links")
