"""tech themes: per-area topic themes (NMF over TF-IDF) shared by patents and contracts, and per-area term series

Revision ID: f8c1d3e5a7b9
Revises: e4a8b2c6d0f3
"""
from alembic import op

revision = "f8c1d3e5a7b9"
down_revision = "e4a8b2c6d0f3"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
    CREATE TABLE tech.themes (
        area text NOT NULL, theme int NOT NULL, label text NOT NULL, terms text[] NOT NULL, weights real[] NOT NULL,
        patent_docs int NOT NULL, contract_docs int NOT NULL, model jsonb NOT NULL,
        PRIMARY KEY (area, theme));
    CREATE TABLE tech.theme_year (
        area text NOT NULL, theme int NOT NULL, source text NOT NULL, year int NOT NULL,
        docs int NOT NULL, value numeric,
        PRIMARY KEY (area, theme, source, year));
    CREATE TABLE tech.theme_examples (
        area text NOT NULL, theme int NOT NULL, source text NOT NULL, ref text NOT NULL,
        title text, year int, weight real NOT NULL, rank int NOT NULL,
        PRIMARY KEY (area, theme, source, ref));
    CREATE TABLE tech.area_term_year (
        area text NOT NULL, source text NOT NULL, year int NOT NULL, term text NOT NULL, docs int NOT NULL,
        PRIMARY KEY (area, source, year, term));
    COMMENT ON TABLE tech.themes IS 'Topic themes per technology area: NMF on TF-IDF of 1-3 word terms, fitted jointly on the area''s defense patent applications and contract announcements';
    COMMENT ON TABLE tech.area_term_year IS 'Yearly document frequency of terms inside one technology area (source patent = applications by filing year, contract = announcements by year)';
    """)


def downgrade() -> None:
    op.execute("DROP TABLE tech.area_term_year, tech.theme_examples, tech.theme_year, tech.themes")
