"""tech schema: shared technology lens over patents and contracts; patent abstracts

- patents.abstracts: abstract text for the defense-relevant patent universe (patents.doc_flags).
- tech.patent_areas / tech.award_areas: DoD Critical Technology Area per document, with the rule that fired.
- tech.patent_domains: mission/platform domain per patent (contracts use their existing category).
- tech.award_profile: per award action, R&D stage (from USAspending PSC description) and domain.
- tech.baseline_area_year: all US patents per area/year by FIRST CPC only (comparison baseline).
- tech.term_year: document frequency of candidate terms per source/kind/basis/year (emerging-term analysis).

Revision ID: d2f7a9c3e5b1
Revises: c9e6a2b4d8f0
"""
from alembic import op

revision = "d2f7a9c3e5b1"
down_revision = "c9e6a2b4d8f0"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("CREATE SCHEMA IF NOT EXISTS tech")
    op.execute("""
        CREATE TABLE patents.abstracts (
            kind char(1) NOT NULL,
            doc_id text NOT NULL,
            abstract text NOT NULL,
            source text NOT NULL,
            PRIMARY KEY (kind, doc_id)
        )""")
    op.execute("""
        CREATE TABLE tech.patent_areas (
            kind char(1) NOT NULL,
            doc_id text NOT NULL,
            area text NOT NULL,
            by_cpc boolean NOT NULL,
            by_text boolean NOT NULL,
            by_first_cpc boolean NOT NULL,
            evidence text,
            PRIMARY KEY (kind, doc_id, area)
        )""")
    op.execute("CREATE INDEX ix_tech_patent_areas_area ON tech.patent_areas (area)")
    op.execute("""
        CREATE TABLE tech.patent_domains (
            kind char(1) NOT NULL,
            doc_id text NOT NULL,
            domain text NOT NULL,
            PRIMARY KEY (kind, doc_id, domain)
        )""")
    op.execute("""
        CREATE TABLE tech.award_areas (
            award_action_id integer NOT NULL REFERENCES award_actions(id) ON DELETE CASCADE,
            area text NOT NULL,
            by_text boolean NOT NULL,
            by_psc boolean NOT NULL,
            evidence text,
            PRIMARY KEY (award_action_id, area)
        )""")
    op.execute("CREATE INDEX ix_tech_award_areas_area ON tech.award_areas (area)")
    op.execute("""
        CREATE TABLE tech.award_profile (
            award_action_id integer PRIMARY KEY REFERENCES award_actions(id) ON DELETE CASCADE,
            rd_stage text,
            domain text,
            psc_code text
        )""")
    op.execute("""
        CREATE TABLE tech.baseline_area_year (
            kind char(1) NOT NULL,
            basis text NOT NULL,
            year integer NOT NULL,
            area text NOT NULL,
            docs integer NOT NULL,
            PRIMARY KEY (kind, basis, year, area)
        )""")
    op.execute("""
        CREATE TABLE tech.term_year (
            source text NOT NULL,
            kind char(1) NOT NULL,
            basis text NOT NULL,
            year integer NOT NULL,
            term text NOT NULL,
            docs integer NOT NULL,
            PRIMARY KEY (source, kind, basis, year, term)
        )""")


def downgrade() -> None:
    op.execute("DROP SCHEMA tech CASCADE")
    op.execute("DROP TABLE patents.abstracts")
