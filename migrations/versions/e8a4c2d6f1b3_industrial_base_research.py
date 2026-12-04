"""Industrial-base research: DoD obligations by recipient, pilot-market awards and citations, and the
evidence-typed technology-transfer relationship table

Revision ID: e8a4c2d6f1b3
Revises: c8f0b2d4e6a8
Create Date: 2026-11-23 12:00:00.000000

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql as pg

revision: str = 'e8a4c2d6f1b3'
down_revision: Union[str, Sequence[str], None] = 'c8f0b2d4e6a8'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

MONEY = sa.Numeric(20, 2)


def upgrade() -> None:
    op.execute("CREATE SCHEMA IF NOT EXISTS research")
    # DoD-wide obligations by recipient per fiscal year and scope (USAspending; contracts A-D)
    op.create_table(
        'recipient_obligations',
        sa.Column('fiscal_year', sa.Integer(), nullable=False),
        sa.Column('scope', sa.String(20), nullable=False),          # all / rd / product / service
        sa.Column('rank', sa.Integer(), nullable=False),
        sa.Column('recipient_name', sa.Text()),
        sa.Column('uei', sa.String(20)),
        sa.Column('amount', MONEY),
        sa.Column('fetched_at', sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.PrimaryKeyConstraint('fiscal_year', 'scope', 'rank'),
        schema='research')
    op.create_table(
        'scope_totals',
        sa.Column('fiscal_year', sa.Integer(), nullable=False),
        sa.Column('scope', sa.String(20), nullable=False),
        sa.Column('amount', MONEY),
        sa.Column('fetched_at', sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.PrimaryKeyConstraint('fiscal_year', 'scope'),
        schema='research')
    # Awards in a pilot technology market (USAspending keyword search), with their stage
    op.create_table(
        'market_awards',
        sa.Column('market', sa.String(40), nullable=False),
        sa.Column('generated_id', sa.Text(), nullable=False),
        sa.Column('award_id', sa.Text()),
        sa.Column('award_kind', sa.String(20)),                     # contract / grant / ot
        sa.Column('recipient_name', sa.Text()),
        sa.Column('uei', sa.String(20)),
        sa.Column('amount', MONEY),
        sa.Column('start_date', sa.Date()),
        sa.Column('fiscal_year', sa.Integer()),
        sa.Column('awarding_subagency', sa.Text()),
        sa.Column('psc_code', sa.String(10)),
        sa.Column('stage', sa.String(20)),                          # research / prototype / production / unknown
        sa.Column('description', sa.Text()),
        sa.Column('matched_terms', sa.Text()),
        sa.PrimaryKeyConstraint('market', 'generated_id'),
        schema='research')
    # Patent citations touching a pilot market's patents (PatentsView g_us_patent_citation)
    op.create_table(
        'citations',
        sa.Column('citing_patent', sa.String(20), nullable=False),
        sa.Column('cited_patent', sa.String(20), nullable=False),
        sa.Column('category', sa.String(40)),                       # cited by applicant / examiner / other
        sa.Column('citation_date', sa.Date()),
        sa.PrimaryKeyConstraint('citing_patent', 'cited_patent'),
        schema='research')
    op.create_index('ix_research_citations_cited', 'citations', ['cited_patent'], schema='research')
    # Evidence-typed relationships between entities (the technology-transfer graph)
    op.create_table(
        'relationships',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('market', sa.String(40)),
        sa.Column('src_kind', sa.String(20), nullable=False),       # company / patent / award / agreement
        sa.Column('src_key', sa.Text(), nullable=False),
        sa.Column('src_label', sa.Text()),
        sa.Column('rel_type', sa.String(40), nullable=False),       # original_assignee / cites / acquired / subcontractor / prime_recipient ...
        sa.Column('dst_kind', sa.String(20), nullable=False),
        sa.Column('dst_key', sa.Text(), nullable=False),
        sa.Column('dst_label', sa.Text()),
        sa.Column('evidence_level', sa.String(20), nullable=False), # confirmed / supported_candidate / exploratory / unresolved / rejected
        sa.Column('observed_date', sa.Date()),
        sa.Column('evidence', pg.JSONB()),
        sa.Column('sources', pg.ARRAY(sa.Text())),
        sa.Column('method', sa.Text()),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.UniqueConstraint('src_kind', 'src_key', 'rel_type', 'dst_kind', 'dst_key', name='uq_relationship'),
        schema='research')
    op.create_index('ix_research_rel_market', 'relationships', ['market', 'rel_type'], schema='research')


def downgrade() -> None:
    op.execute("DROP SCHEMA IF EXISTS research CASCADE")
