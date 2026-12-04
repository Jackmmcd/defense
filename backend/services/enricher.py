"""Stage E2 (enrich): join observed contracts to federal award data by PIID.

    python -m backend.cli enrich [--limit N] [--force] [--piid W58RGZ19C0003 ...]

Only contracts the normalizer created from a reliable PIID are looked up. Each
lookup writes one contract_enrichments row (matched, not_found, ambiguous or
error) so reruns skip work already done; not_found rows are retried after
ENRICH_RETRY_NOT_FOUND_DAYS because DoD reports to FPDS with a delay.

Network access goes to api.usaspending.gov only. Nothing in the announcement or
interpretation layers is modified.
"""
from __future__ import annotations

import logging
from datetime import timedelta

from sqlalchemy import and_, or_, select, text
from sqlalchemy.orm import Session

from backend.config import Settings, get_settings
from backend.crawler.http import AccessBlocked, FetchError
from backend.enrichment.usaspending import (
    UsaspendingClient,
    find_award,
    parse_award,
    parse_transaction,
)
from backend.models import AwardAction, AwardCompany, Contract, ContractEnrichment, ContractTransaction
from backend.normalization.companies import normalize_company_name, similarity
from backend.services.runs import now, record_error, resolve_error, tracked_run

log = logging.getLogger(__name__)
SOURCE = "usaspending"
AWARD_PAGE = "https://www.usaspending.gov/award/{}"
# PostgreSQL advisory lock key so only one enrich run works through the queue at a time.
ENRICH_LOCK_KEY = 0x454E5249  # "ENRI"
# Failures that mean "we cannot reach the API at all" rather than "this contract failed".
CONNECTIVITY_ERRORS = {"network", "timeout"}
MAX_CONSECUTIVE_CONNECTIVITY_ERRORS = 5


def contracts_due(session: Session, s: Settings, force: bool, piids: list[str] | None, limit: int | None) -> list[Contract]:
    q = select(Contract).outerjoin(ContractEnrichment, and_(ContractEnrichment.contract_id == Contract.id,
                                                            ContractEnrichment.source == SOURCE))
    if piids:
        q = q.where(Contract.normalized_primary_contract_number.in_(
            ["".join(ch for ch in p.upper() if ch.isalnum()) for p in piids]))
    if not force:
        t = now()
        q = q.where(or_(
            ContractEnrichment.id.is_(None),
            ContractEnrichment.match_status == "error",
            and_(ContractEnrichment.match_status.in_(("not_found", "ambiguous")),
                 ContractEnrichment.fetched_at < t - timedelta(days=s.enrich_retry_not_found_days)),
            and_(ContractEnrichment.match_status == "matched",
                 ContractEnrichment.fetched_at < t - timedelta(days=s.enrich_refresh_matched_days)),
        ))
    q = q.order_by(Contract.last_observed_date.desc().nullslast(), Contract.id)
    if limit:
        q = q.limit(limit)
    return list(session.scalars(q))


def published_names(session: Session, contract_id: int) -> list[str]:
    return list(session.scalars(select(AwardCompany.published_name).join(AwardAction)
                                .where(AwardAction.contract_id == contract_id).distinct()))


def recipient_matches(recipient: str | None, published: list[str]) -> bool | None:
    """Loose check that the federal recipient is one of the announced contractors.
    A mismatch usually means a misread PIID (or a parent/subsidiary naming difference)."""
    if not recipient or not published:
        return None
    r = normalize_company_name(recipient).match_key
    r_tokens = set(r.split())
    for name in published:
        p = normalize_company_name(name).match_key
        if not p:
            continue
        if similarity(r, p) >= 0.75 or r in p or p in r:
            return True
        p_tokens = p.split()
        # same leading word, e.g. "RAYTHEON" in RAYTHEON COMPANY vs Raytheon Missiles and Defense
        if p_tokens and p_tokens[0] in r_tokens and len(p_tokens[0]) >= 4:
            return True
    return False


def enrich_contract(session: Session, client: UsaspendingClient, contract: Contract, s: Settings) -> str:
    piid = contract.normalized_primary_contract_number
    row = session.scalar(select(ContractEnrichment).where(ContractEnrichment.contract_id == contract.id,
                                                          ContractEnrichment.source == SOURCE))
    if row is None:
        row = ContractEnrichment(contract_id=contract.id, source=SOURCE, match_status="error")
        session.add(row)
    outcome = find_award(client, piid, contract.instrument_type_code)
    row.match_status, row.match_method, row.match_note = outcome.status, outcome.method, outcome.note
    row.external_award_id, row.error, row.fetched_at = outcome.generated_id, None, now()
    if outcome.status != "matched":
        row.source_url = None
        row.transactions.clear()
        return outcome.status

    detail = client.award(outcome.generated_id)
    for k, v in parse_award(detail).items():
        setattr(row, k, v)
    row.raw_award = detail
    row.source_url = AWARD_PAGE.format(outcome.generated_id)
    row.recipient_matches_announcement = recipient_matches(row.recipient_name, published_names(session, contract.id))

    txs = client.transactions(outcome.generated_id, s.enrich_max_transactions)
    row.transactions.clear()
    session.flush()
    seen: set[str] = set()
    for t in txs:
        vals = parse_transaction(t)
        if not vals["external_transaction_id"] or vals["external_transaction_id"] in seen:
            continue
        seen.add(vals["external_transaction_id"])
        row.transactions.append(ContractTransaction(**vals))
    return "matched"


def enrich(session: Session, force: bool = False, limit: int | None = None, piids: list[str] | None = None,
           client: UsaspendingClient | None = None) -> dict:
    s = get_settings()
    # Session-level advisory locks belong to one connection, and the ORM session returns its
    # connection to the pool on every commit, so the lock is held on a dedicated connection.
    lock_conn = session.get_bind().connect()
    if not lock_conn.scalar(text("SELECT pg_try_advisory_lock(:k)"), {"k": ENRICH_LOCK_KEY}):
        lock_conn.close()
        msg = "another enrich run is already in progress; not starting a second one"
        log.warning(msg)
        return {"skipped": msg}
    own = client is None
    client = client or UsaspendingClient(s)
    try:
        with tracked_run(session, "enrich") as (run, stats):
            todo = contracts_due(session, s, force, piids, limit)
            stats.update(candidates=len(todo), matched=0, not_found=0, ambiguous=0, errors=0,
                         recipient_mismatch=0)
            consecutive_conn = 0
            for c in todo:
                key = f"usaspending:{c.normalized_primary_contract_number}"
                try:
                    result = enrich_contract(session, client, c, s)
                    consecutive_conn = 0
                    stats[result] += 1
                    if result == "matched":
                        e = session.scalar(select(ContractEnrichment).where(
                            ContractEnrichment.contract_id == c.id, ContractEnrichment.source == SOURCE))
                        if e.recipient_matches_announcement is False:
                            stats["recipient_mismatch"] += 1
                    resolve_error(session, key, "enrich")
                    session.commit()
                except AccessBlocked as e:
                    session.rollback()
                    record_error(session, key, "enrich", e.error_type, str(e), e.status)
                    run.status, run.message = "blocked", str(e)
                    break
                except FetchError as e:
                    session.rollback()
                    if e.error_type in CONNECTIVITY_ERRORS:
                        consecutive_conn += 1
                        if consecutive_conn >= MAX_CONSECUTIVE_CONNECTIVITY_ERRORS:
                            # The API (or the network) is unreachable. Stop instead of marking every
                            # remaining contract as an error; nothing is recorded for this contract.
                            run.status = "partial"
                            run.message = (f"stopped after {consecutive_conn} consecutive connection failures "
                                           f"({e}); completed work is saved. Re-run when the network is back.")
                            stats["stopped_on_network_failure"] = True
                            break
                    else:
                        consecutive_conn = 0
                    stats["errors"] += 1
                    _mark_error(session, c.id, str(e))
                    record_error(session, key, "enrich", e.error_type, str(e), e.status)
                    session.commit()
            stats["requests"] = client.request_count
            if run.status == "running" and stats["errors"]:
                run.status = "partial"
        return stats
    finally:
        if own:
            client.close()
        try:
            lock_conn.scalar(text("SELECT pg_advisory_unlock(:k)"), {"k": ENRICH_LOCK_KEY})
            lock_conn.commit()
        finally:
            lock_conn.close()


def _mark_error(session: Session, contract_id: int, msg: str) -> None:
    row = session.scalar(select(ContractEnrichment).where(ContractEnrichment.contract_id == contract_id,
                                                          ContractEnrichment.source == SOURCE))
    if row is None:
        row = ContractEnrichment(contract_id=contract_id, source=SOURCE, match_status="error")
        session.add(row)
    elif row.match_status != "matched":   # keep a previous good match rather than discarding it
        row.match_status = "error"
    row.error, row.fetched_at = msg[:2000], now()
