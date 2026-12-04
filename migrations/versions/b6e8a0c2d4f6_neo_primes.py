"""neo schema: DoD obligations and awards for the neo-prime cohort and the traditional-prime benchmark

Revision ID: b6e8a0c2d4f6
Revises: a3d5f7b9c1e2
"""
from alembic import op

revision = "b6e8a0c2d4f6"
down_revision = "a3d5f7b9c1e2"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
    CREATE SCHEMA IF NOT EXISTS neo;
    CREATE TABLE neo.obligations_year (
        entity_key text NOT NULL, entity_kind text NOT NULL, fiscal_year int NOT NULL, amount numeric NOT NULL,
        source text NOT NULL, fetched_at timestamptz NOT NULL DEFAULT now(),
        PRIMARY KEY (entity_key, source, fiscal_year));
    CREATE TABLE neo.awards (
        entity_key text NOT NULL, generated_id text NOT NULL, award_id text, recipient_name text, amount numeric,
        start_date date, end_date date, awarding_subagency text, description text, award_type text,
        fetched_at timestamptz NOT NULL DEFAULT now(),
        PRIMARY KEY (entity_key, generated_id));
    COMMENT ON TABLE neo.obligations_year IS 'USAspending: DoD contract obligations (award types A-D) per fiscal year, by recipient UEI (neo-primes) or recipient name (benchmark primes); dod_total = all DoD contracts';
    COMMENT ON TABLE neo.awards IS 'USAspending: DoD prime contract awards of each neo-prime (award amount = obligations to date)';
    """)


def downgrade() -> None:
    op.execute("DROP SCHEMA neo CASCADE")
