"""patents schema: USPTO PatentsView final release (granted + pre-grant) and defense flags

Revision ID: e5a2c7d9f1b3
Revises: d7f3b9e1a2c4
Create Date: 2026-11-19
"""
from typing import Sequence, Union

from alembic import op

revision: str = "e5a2c7d9f1b3"
down_revision: Union[str, Sequence[str], None] = "d7f3b9e1a2c4"
branch_labels = None
depends_on = None

DDL = """
CREATE SCHEMA IF NOT EXISTS patents;

-- Documents. kind: 'g' = granted patent, 'p' = pre-grant publication (published application).
CREATE TABLE patents.documents (
    kind            char(1)  NOT NULL,
    doc_id          text     NOT NULL,
    application_id  text,
    patent_type     text,
    filing_date     date,
    issue_date      date,          -- grant date (g) or publication date (p)
    title           text,
    num_claims      integer,
    withdrawn       boolean,
    PRIMARY KEY (kind, doc_id)
);
CREATE INDEX ix_pat_docs_filing ON patents.documents (filing_date);
CREATE INDEX ix_pat_docs_issue ON patents.documents (issue_date);
CREATE INDEX ix_pat_docs_app ON patents.documents (application_id);

-- First (primary) CPC of every document: denominators for "share of all patents".
CREATE TABLE patents.cpc_first (
    kind char(1) NOT NULL, doc_id text NOT NULL, section char(1), cpc_class text, subclass text, cpc_group text,
    PRIMARY KEY (kind, doc_id)
);
CREATE INDEX ix_pat_cpcfirst_subclass ON patents.cpc_first (subclass);

-- All CPC rows, only for documents carrying at least one defense/topic class (see config/defense_patents.yaml).
CREATE TABLE patents.cpc (
    kind char(1) NOT NULL, doc_id text NOT NULL, seq integer NOT NULL, section char(1), cpc_class text,
    subclass text, cpc_group text, cpc_type text,
    PRIMARY KEY (kind, doc_id, seq)
);
CREATE INDEX ix_pat_cpc_group ON patents.cpc (cpc_group);
CREATE INDEX ix_pat_cpc_subclass ON patents.cpc (subclass);

CREATE TABLE patents.assignees (
    kind char(1) NOT NULL, doc_id text NOT NULL, seq integer NOT NULL, assignee_id text,
    organization text, individual_first text, individual_last text, assignee_type integer,
    PRIMARY KEY (kind, doc_id, seq)
);
CREATE INDEX ix_pat_asg_assignee ON patents.assignees (assignee_id);
CREATE INDEX ix_pat_asg_type ON patents.assignees (assignee_type);

CREATE TABLE patents.gov_interest (
    kind char(1) NOT NULL, doc_id text NOT NULL, statement text, PRIMARY KEY (kind, doc_id)
);
CREATE TABLE patents.gov_interest_org (
    kind char(1) NOT NULL, doc_id text NOT NULL, organization_id integer, agency text,
    level_one text, level_two text, level_three text
);
CREATE INDEX ix_pat_gorg_doc ON patents.gov_interest_org (kind, doc_id);
CREATE TABLE patents.gov_interest_contracts (
    kind char(1) NOT NULL, doc_id text NOT NULL, contract_number text, normalized text
);
CREATE INDEX ix_pat_gcon_doc ON patents.gov_interest_contracts (kind, doc_id);
CREATE INDEX ix_pat_gcon_norm ON patents.gov_interest_contracts (normalized);

CREATE TABLE patents.cpc_titles (
    level text NOT NULL, code text NOT NULL, title text, PRIMARY KEY (level, code)
);

-- Distinct assignee organizations matched to companies in the contract dataset.
CREATE TABLE patents.assignee_company_match (
    assignee_id text PRIMARY KEY, organization text, company_id integer, group_company_id integer,
    match_method text
);

-- Derived per-document flags and topics (rebuilt by `patents-flags`).
CREATE TABLE patents.doc_flags (
    kind char(1) NOT NULL, doc_id text NOT NULL,
    filing_year integer, issue_year integer,
    dod_funded boolean NOT NULL DEFAULT false,
    dod_components text[],
    other_federal_funded boolean NOT NULL DEFAULT false,
    us_gov_owned boolean NOT NULL DEFAULT false,
    dod_owned boolean NOT NULL DEFAULT false,
    dod_owner_component text,
    contractor_owned boolean NOT NULL DEFAULT false,
    contractor_group_ids integer[],
    defense_cpc_core boolean NOT NULL DEFAULT false,
    defense_cpc_dual boolean NOT NULL DEFAULT false,
    topics text[],
    linked_contract_ids integer[],
    PRIMARY KEY (kind, doc_id)
);
CREATE INDEX ix_pat_flags_fy ON patents.doc_flags (filing_year);
CREATE INDEX ix_pat_flags_topics ON patents.doc_flags USING gin (topics);

CREATE TABLE patents.load_log (
    id serial PRIMARY KEY, table_name text, source_file text, md5 text, rows_loaded bigint,
    loaded_at timestamptz DEFAULT now()
);
"""


def upgrade() -> None:
    op.execute(DDL)


def downgrade() -> None:
    op.execute("DROP SCHEMA IF EXISTS patents CASCADE")
