"""contract enrichment (USAspending / FPDS)

Revision ID: a1c9e2f4b7d0
Revises: 7376b4787f20
Create Date: 2026-11-19 15:30:00.000000

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = 'a1c9e2f4b7d0'
down_revision: Union[str, Sequence[str], None] = '7376b4787f20'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

MONEY = sa.Numeric(20, 2)


def upgrade() -> None:
    op.create_table(
        'contract_enrichments',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('contract_id', sa.Integer(), sa.ForeignKey('contracts.id', ondelete='CASCADE'), nullable=False),
        sa.Column('source', sa.String(20), nullable=False),
        sa.Column('match_status', sa.String(20), nullable=False),
        sa.Column('match_method', sa.String(30)),
        sa.Column('match_note', sa.Text()),
        sa.Column('external_award_id', sa.Text()),
        sa.Column('source_url', sa.Text()),
        sa.Column('award_category', sa.String(20)),
        sa.Column('award_type_description', sa.Text()),
        sa.Column('description', sa.Text()),
        sa.Column('psc_code', sa.String(10)),
        sa.Column('psc_description', sa.Text()),
        sa.Column('psc_category', sa.Text()),
        sa.Column('naics_code', sa.String(10)),
        sa.Column('naics_description', sa.Text()),
        sa.Column('dod_acquisition_program', sa.Text()),
        sa.Column('dod_claimant_program', sa.Text()),
        sa.Column('awarding_subtier', sa.Text()),
        sa.Column('awarding_office', sa.Text()),
        sa.Column('funding_subtier', sa.Text()),
        sa.Column('funding_office', sa.Text()),
        sa.Column('recipient_name', sa.Text()),
        sa.Column('recipient_uei', sa.String(20)),
        sa.Column('recipient_matches_announcement', sa.Boolean()),
        sa.Column('parent_award_piid', sa.Text()),
        sa.Column('solicitation_identifier', sa.Text()),
        sa.Column('extent_competed', sa.Text()),
        sa.Column('number_of_offers', sa.Integer()),
        sa.Column('pricing_type', sa.Text()),
        sa.Column('date_signed', sa.Date()),
        sa.Column('period_start', sa.Date()),
        sa.Column('period_end', sa.Date()),
        sa.Column('place_of_performance', postgresql.JSONB()),
        sa.Column('total_obligation', MONEY),
        sa.Column('base_and_all_options', MONEY),
        sa.Column('raw_award', postgresql.JSONB()),
        sa.Column('error', sa.Text()),
        sa.Column('fetched_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint('contract_id', 'source', name='uq_enrichment_contract_source'),
    )
    op.create_index('ix_contract_enrichments_contract_id', 'contract_enrichments', ['contract_id'])
    op.create_index('ix_contract_enrichments_match_status', 'contract_enrichments', ['match_status'])
    op.create_index('ix_contract_enrichments_external_award_id', 'contract_enrichments', ['external_award_id'])
    op.create_index('ix_contract_enrichments_psc_code', 'contract_enrichments', ['psc_code'])
    op.create_index('ix_contract_enrichments_naics_code', 'contract_enrichments', ['naics_code'])

    op.create_table(
        'contract_transactions',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('enrichment_id', sa.Integer(), sa.ForeignKey('contract_enrichments.id', ondelete='CASCADE'),
                  nullable=False),
        sa.Column('external_transaction_id', sa.Text(), nullable=False),
        sa.Column('modification_number', sa.String(30)),
        sa.Column('action_date', sa.Date()),
        sa.Column('action_type', sa.String(5)),
        sa.Column('action_type_description', sa.Text()),
        sa.Column('description', sa.Text()),
        sa.Column('federal_action_obligation', MONEY),
        sa.UniqueConstraint('enrichment_id', 'external_transaction_id', name='uq_enrichment_transaction'),
    )
    op.create_index('ix_contract_transactions_enrichment_id', 'contract_transactions', ['enrichment_id'])
    op.create_index('ix_contract_transactions_modification_number', 'contract_transactions', ['modification_number'])


def downgrade() -> None:
    op.drop_table('contract_transactions')
    op.drop_table('contract_enrichments')
