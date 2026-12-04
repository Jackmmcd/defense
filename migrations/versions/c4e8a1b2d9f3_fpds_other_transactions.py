"""FPDS Other Transaction records (separate source) and per-agreement view

Revision ID: c4e8a1b2d9f3
Revises: a1c9e2f4b7d0
Create Date: 2026-11-19 17:30:00.000000

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = 'c4e8a1b2d9f3'
down_revision: Union[str, Sequence[str], None] = 'a1c9e2f4b7d0'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

MONEY = sa.Numeric(20, 2)

from backend.models.views import FPDS_OT_AGREEMENTS_VIEW as AGREEMENTS_VIEW  # noqa: E402


def upgrade() -> None:
    op.create_table(
        'fpds_ot_transactions',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('natural_key', sa.Text(), nullable=False, unique=True),
        sa.Column('record_kind', sa.String(12)),
        sa.Column('agency_id', sa.String(8)),
        sa.Column('piid', sa.Text(), nullable=False),
        sa.Column('mod_number', sa.String(30), nullable=False),
        sa.Column('referenced_idv_agency_id', sa.String(8)),
        sa.Column('referenced_idv_piid', sa.Text()),
        sa.Column('action_type_code', sa.String(5)),
        sa.Column('action_type_description', sa.Text()),
        sa.Column('type_of_agreement', sa.Text()),
        sa.Column('reason_for_modification', sa.Text()),
        sa.Column('description', sa.Text()),
        sa.Column('nontraditional_participation', sa.Text()),
        sa.Column('signed_date', sa.Date()),
        sa.Column('effective_date', sa.Date()),
        sa.Column('current_completion_date', sa.Date()),
        sa.Column('ultimate_completion_date', sa.Date()),
        sa.Column('fiscal_year', sa.Integer()),
        sa.Column('obligated_amount', MONEY),
        sa.Column('base_and_exercised_value', MONEY),
        sa.Column('base_and_all_options_value', MONEY),
        sa.Column('non_government_dollars', MONEY),
        sa.Column('total_obligated_amount', MONEY),
        sa.Column('total_base_and_exercised_value', MONEY),
        sa.Column('total_base_and_all_options_value', MONEY),
        sa.Column('contracting_agency_code', sa.String(8)),
        sa.Column('contracting_agency_name', sa.Text()),
        sa.Column('contracting_office_code', sa.String(10)),
        sa.Column('contracting_office_name', sa.Text()),
        sa.Column('funding_agency_name', sa.Text()),
        sa.Column('funding_office_name', sa.Text()),
        sa.Column('psc_code', sa.String(10)),
        sa.Column('psc_description', sa.Text()),
        sa.Column('vendor_name', sa.Text()),
        sa.Column('uei', sa.String(20)),
        sa.Column('uei_legal_name', sa.Text()),
        sa.Column('parent_uei', sa.String(20)),
        sa.Column('parent_uei_name', sa.Text()),
        sa.Column('cage_code', sa.String(10)),
        sa.Column('vendor_city', sa.Text()),
        sa.Column('vendor_state', sa.Text()),
        sa.Column('vendor_country', sa.Text()),
        sa.Column('is_consortium', sa.Boolean()),
        sa.Column('extent_competed', sa.Text()),
        sa.Column('solicitation_procedures', sa.Text()),
        sa.Column('fpds_status', sa.String(20)),
        sa.Column('fpds_last_modified', sa.String(30)),
        sa.Column('fpds_url', sa.Text()),
        sa.Column('company_id', sa.Integer(), sa.ForeignKey('companies.id', ondelete='SET NULL')),
        sa.Column('match_method', sa.String(40)),
        sa.Column('raw_xml', sa.Text()),
        sa.Column('harvested_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    for col in ('record_kind', 'piid', 'referenced_idv_piid', 'signed_date', 'uei', 'company_id'):
        op.create_index(f'ix_fpds_ot_transactions_{col}', 'fpds_ot_transactions', [col])

    op.create_table(
        'fpds_harvest_windows',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('query', sa.Text(), nullable=False),
        sa.Column('window_start', sa.Date(), nullable=False),
        sa.Column('window_end', sa.Date(), nullable=False),
        sa.Column('status', sa.String(20), nullable=False),
        sa.Column('last_start_offset', sa.Integer()),
        sa.Column('next_offset', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('entries', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('error', sa.Text()),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint('query', name='uq_fpds_window_query'),
    )
    op.execute(AGREEMENTS_VIEW)


def downgrade() -> None:
    op.execute("DROP VIEW IF EXISTS fpds_ot_agreements")
    op.drop_table('fpds_harvest_windows')
    op.drop_table('fpds_ot_transactions')
