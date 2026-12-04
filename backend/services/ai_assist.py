"""Optional, targeted AI assistance for low-confidence blocks (disabled by default).

Enabled only when AI_PROVIDER=anthropic and the `anthropic` package is installed
(`pip install -e .[ai]`). Only the single award paragraph is sent. The model must
return structured JSON (validated by Pydantic) with a verbatim supporting quote
for every value; any value whose quote is not found in the source text, or whose
number/name does not appear in its quote, is rejected. AI values only fill fields
the deterministic rules left empty - they never overwrite rule-based or
human-reviewed values. Results are cached by (block hash, task, model, prompt version).
"""
from __future__ import annotations

import logging
import re
from decimal import Decimal, InvalidOperation

from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.config import get_settings
from backend.models import NormalizationCache, Segment
from backend.parsers.extract import ExtractedAward, ExtractedCompany
from backend.parsers.text_utils import clean_ws

log = logging.getLogger("ai_assist")
TASK = "ai_extract_award"
PROMPT_VERSION = "1"

SYSTEM = (
    "You extract facts from one U.S. Department of Defense contract announcement paragraph. "
    "Use only information explicitly stated in the paragraph. For every value you return, include "
    "a verbatim quote from the paragraph that contains it. If a field is not explicitly stated, "
    "return null for it and list it in fields_requiring_review when the text is ambiguous. "
    "Never infer amounts, companies, dates or contract numbers that are not written in the text."
)


class QuotedValue(BaseModel):
    value: str | None = None
    quote: str | None = None


class AIContractor(BaseModel):
    name: str
    location: str | None = None
    quote: str


class AIExtraction(BaseModel):
    contractors: list[AIContractor] = Field(default_factory=list)
    announced_amount_usd: QuotedValue = QuotedValue()
    amount_semantic_type: str | None = Field(default=None, description="e.g. single_award, collective_ceiling, modification_amount, maximum")
    contract_type: QuotedValue = QuotedValue()
    action_type: str | None = Field(default=None, description="new_award | modification | option_exercise | task_order | delivery_order | correction | other")
    description: QuotedValue = QuotedValue()
    uncertainty_notes: list[str] = Field(default_factory=list)
    fields_requiring_review: list[str] = Field(default_factory=list)


def _supported(quote: str | None, source: str) -> bool:
    return bool(quote) and clean_ws(quote) in source


def validate_against_source(result: AIExtraction, source: str) -> tuple[dict, list[str]]:
    """Return (accepted_fields, rejections)."""
    accepted: dict = {}
    rejected: list[str] = []
    src = clean_ws(source)
    comps = []
    for c in result.contractors:
        if _supported(c.quote, src) and c.name in src and c.name in c.quote:
            comps.append(c)
        else:
            rejected.append(f"contractor '{c.name}' not supported by source")
    if comps:
        accepted["contractors"] = comps
    amt = result.announced_amount_usd
    if amt.value:
        try:
            val = Decimal(re.sub(r"[^0-9.]", "", amt.value))
            digits = re.sub(r"[^0-9]", "", amt.quote or "")
            if _supported(amt.quote, src) and str(int(val)) in digits:
                accepted["announced_value"] = (val, amt.quote)
            else:
                rejected.append(f"amount {amt.value} not supported by quote")
        except (InvalidOperation, ValueError):
            rejected.append(f"amount {amt.value!r} not numeric")
    for key in ("contract_type", "description"):
        qv: QuotedValue = getattr(result, key)
        if qv.value:
            if _supported(qv.quote, src) and qv.value.lower() in clean_ws(qv.quote).lower():
                accepted[key] = (qv.value, qv.quote)
            else:
                rejected.append(f"{key} not supported by quote")
    return accepted, rejected


def _call_model(text: str) -> AIExtraction | None:
    s = get_settings()
    try:
        import anthropic
    except ImportError:
        log.warning("AI_PROVIDER=anthropic but the 'anthropic' package is not installed; skipping")
        return None
    client = anthropic.Anthropic(api_key=s.anthropic_api_key or None)
    try:
        resp = client.messages.parse(
            model=s.ai_model,
            max_tokens=4000,
            system=SYSTEM,
            messages=[{"role": "user", "content": f"Paragraph:\n\n{text}"}],
            output_format=AIExtraction,
        )
    except anthropic.APIStatusError as e:
        log.warning("AI extraction failed (%s): %s", e.status_code, e.message)
        return None
    except anthropic.APIConnectionError as e:
        log.warning("AI extraction connection error: %s", e)
        return None
    if resp.stop_reason == "refusal":
        log.warning("AI extraction refused")
        return None
    return resp.parsed_output


def assist_award(session: Session, seg: Segment, award: ExtractedAward) -> bool:
    """Fill empty fields of `award` from a validated, cached AI extraction. Returns True if anything was filled."""
    s = get_settings()
    if s.ai_provider != "anthropic":
        return False
    cached = session.scalar(select(NormalizationCache).where(
        NormalizationCache.content_hash == seg.block_hash, NormalizationCache.task_name == TASK,
        NormalizationCache.parser_or_model_version == s.ai_model, NormalizationCache.prompt_version == PROMPT_VERSION))
    if cached is not None:
        cached.hit_count += 1
        result = AIExtraction.model_validate(cached.result_json)
    else:
        result = _call_model(award.raw_text)
        if result is None:
            return False
        session.add(NormalizationCache(content_hash=seg.block_hash, task_name=TASK, parser_or_model_version=s.ai_model,
                                       prompt_version=PROMPT_VERSION, result_json=result.model_dump()))
        session.flush()
    accepted, rejected = validate_against_source(result, award.raw_text)
    filled = False
    if not award.companies and "contractors" in accepted:
        award.companies = [ExtractedCompany(i, c.name, c.location, None, None, None, confident_location=False)
                           for i, c in enumerate(accepted["contractors"])]
        award.evidence["companies"] = "; ".join(c.quote for c in accepted["contractors"])
        filled = True
    if award.announced_value is None and "announced_value" in accepted:
        award.announced_value, award.evidence["announced_value"] = accepted["announced_value"]
        award.value_type = result.amount_semantic_type or "unknown"
        filled = True
    for key in ("contract_type", "description"):
        if getattr(award, key) is None and key in accepted:
            setattr(award, key, accepted[key][0])
            award.evidence[key] = accepted[key][1]
            filled = True
    for r in rejected:
        award.review_reasons.append(("ai", "ai_value_rejected", r))
    if filled:
        award.review_reasons.append(("ai", "ai_suggested_values",
                                     "Some fields were filled by AI assistance and require human review."))
        award.missing_fields = [f for f in award.missing_fields
                                if not (f == "company" and award.companies) and not (f == "announced_value" and award.announced_value)]
    return filled
