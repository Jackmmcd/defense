"""tech missions: NSS/NSSTS national-security missions per patent and per award

Revision ID: c8f0b2d4e6a8
Revises: b6e8a0c2d4f6
"""
from alembic import op

revision = "c8f0b2d4e6a8"
down_revision = "b6e8a0c2d4f6"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
    CREATE TABLE tech.patent_missions (
        kind text NOT NULL, doc_id text NOT NULL, mission text NOT NULL,
        by_cpc boolean NOT NULL, by_text boolean NOT NULL, evidence text,
        PRIMARY KEY (kind, doc_id, mission));
    CREATE INDEX ix_tech_patent_missions_mission ON tech.patent_missions (mission);
    CREATE TABLE tech.award_missions (
        award_action_id integer NOT NULL REFERENCES award_actions(id) ON DELETE CASCADE,
        mission text NOT NULL, evidence text,
        PRIMARY KEY (award_action_id, mission));
    COMMENT ON TABLE tech.patent_missions IS 'National-security missions (2025 NSS / 2026 NSSTS) per patent: config/tech_areas.yaml missions';
    COMMENT ON TABLE tech.award_missions IS 'National-security missions (2025 NSS / 2026 NSSTS) per contract award';
    """)


def downgrade() -> None:
    op.execute("DROP TABLE tech.award_missions, tech.patent_missions")
