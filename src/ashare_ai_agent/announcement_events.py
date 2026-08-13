"""Deterministic title-metadata classification for official announcements."""

from __future__ import annotations

import hashlib
import json
import re
import unicodedata
from datetime import date, datetime, timedelta
from urllib.parse import urlsplit

from ashare_ai_agent.source_contract import (
    CapturedDataset,
    CoverageProof,
    Gap,
    Observation,
)


_EVENT_PHRASES = (
    (
        "periodic_report",
        ("年度报告", "半年度报告", "季度报告", "annualreport"),
    ),
    (
        "earnings_disclosure",
        ("业绩预告", "业绩快报", "业绩说明会"),
    ),
    (
        "corporate_action_candidate",
        (
            "权益分派",
            "利润分配",
            "分红",
            "派息",
            "送股",
            "转增",
            "配股",
            "股份回购",
            "股份注销",
            "股本变动",
        ),
    ),
    (
        "financing",
        ("非公开发行", "向特定对象发行", "可转换公司债", "再融资", "募集资金", "增发"),
    ),
    (
        "governance",
        ("董事会", "监事会", "股东大会", "高级管理人员", "公司章程"),
    ),
    (
        "legal_regulatory",
        ("诉讼", "仲裁", "立案", "处罚", "问询函", "关注函", "监管", "纪律处分"),
    ),
    (
        "trading_status",
        ("停牌", "复牌", "退市", "风险警示", "股票交易异常波动", "严重异常波动"),
    ),
)
EVENT_TYPES = tuple(item[0] for item in _EVENT_PHRASES) + ("other_disclosure",)
_METHOD_VERSION = "official-announcement-event-v1"
_SHANGHAI_OFFSET = timedelta(hours=8)
_OFFICIAL_SOURCE_IDENTITIES = {
    "SH": ("Shanghai Stock Exchange", "query.sse.com.cn"),
    "SZ": ("Shenzhen Stock Exchange", "www.szse.cn"),
    "BJ": ("Beijing Stock Exchange", "www.bse.cn"),
}


def _normalize_title(title: str) -> str:
    if not isinstance(title, str) or not title.strip():
        raise ValueError("announcement title must be a nonempty string")
    normalized = unicodedata.normalize("NFKC", title).casefold()
    return re.sub(r"\s+", "", normalized)


def classify_event_types(title: str) -> tuple[str, ...]:
    """Return stable factual labels inferred only from the announcement title."""

    normalized = _normalize_title(title)
    matched = tuple(
        event_type
        for event_type, phrases in _EVENT_PHRASES
        if any(phrase in normalized for phrase in phrases)
    )
    return matched or ("other_disclosure",)


def _event_observation(source: Observation, cutoff_at: datetime) -> Observation:
    expected_provider, expected_host = _OFFICIAL_SOURCE_IDENTITIES.get(
        source.exchange, (None, None)
    )
    source_location = urlsplit(source.source_url)
    if (
        source.dataset_type != "announcement_metadata"
        or source.source_status != "ok"
        or source.source_kind != "first_party_exchange"
        or source.evidence_class != "first_party_reported"
        or source.provider != expected_provider
        or not source.instrument_code.endswith(f".{source.exchange}")
        or source_location.scheme != "https"
        or source_location.hostname != expected_host
    ):
        raise ValueError("announcement source identity is invalid")
    title = source.values.get("title")
    published_value = source.values.get("published_date")
    if not isinstance(title, str) or not isinstance(published_value, str):
        raise ValueError("announcement title and publication date are required")
    published_date = date.fromisoformat(published_value)
    effective = datetime.fromisoformat(source.effective_at)
    if effective.date() != published_date or published_date > cutoff_at.date():
        raise ValueError("announcement publication date is inconsistent with cut-off")
    event_types = classify_event_types(title)
    material = {
        "source_observation_id": source.observation_id,
        "source_raw_hash": source.raw_hash,
        "title": title,
        "published_date": published_value,
        "event_types": event_types,
        "method_version": _METHOD_VERSION,
    }
    digest = hashlib.sha256(
        json.dumps(
            material,
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8")
    ).hexdigest()
    return Observation(
        observation_id=f"official-event-{digest}",
        instrument_code=source.instrument_code,
        exchange=source.exchange,
        dataset_type="official_announcement_event",
        effective_at=source.effective_at,
        retrieved_at=source.retrieved_at,
        timezone=source.timezone,
        market_status=source.market_status,
        provider=source.provider,
        source_url=source.source_url,
        endpoint=source.endpoint,
        source_kind="derived_first_party_metadata",
        source_status="ok",
        raw_hash=digest,
        currency=None,
        unit="event_metadata",
        value_units={},
        adjustment_method=None,
        report_version=None,
        method_version=_METHOD_VERSION,
        license_status=source.license_status,
        external_transmission_allowed=False,
        authorization_reference=None,
        known_gaps=tuple(dict.fromkeys((*source.known_gaps, "title_metadata_only"))),
        evidence_class="calculated",
        values={
            "source_observation_id": source.observation_id,
            "title": title,
            "published_date": published_value,
            "event_types": event_types,
            "classification_scope": "title_metadata_only",
            "cutoff_at": cutoff_at.isoformat(),
            "freshness_days_at_cutoff": (cutoff_at.date() - published_date).days,
        },
    )


def classify_announcement_dataset(
    source: CapturedDataset, *, cutoff_at: datetime
) -> CapturedDataset:
    """Derive bounded event labels while preserving first-party provenance."""

    if source.dataset_type != "announcement_metadata":
        raise ValueError("source dataset must contain announcement metadata")
    if cutoff_at.tzinfo is None or cutoff_at.utcoffset() != _SHANGHAI_OFFSET:
        raise ValueError("cutoff_at must use Asia/Shanghai offset +08:00")

    observations = []
    invalid = False
    for item in source.observations:
        try:
            observations.append(_event_observation(item, cutoff_at))
        except (TypeError, ValueError):
            invalid = True
    observations.sort(key=lambda item: (item.effective_at, item.observation_id))

    gaps = list(source.gaps)
    if invalid:
        gaps.append(
            Gap(
                gap_id="official_announcement_event.metadata_invalid",
                dataset_type="official_announcement_event",
                code="source_error",
                critical=True,
                reason="first-party announcement metadata failed classification",
                recovery_step="recover valid first-party title and publication metadata",
            )
        )
    unresolved_conflict = any(not item.resolved for item in source.conflicts)
    complete = source.coverage.complete and not gaps and not unresolved_conflict
    dates = [datetime.fromisoformat(item.effective_at).date() for item in observations]
    return CapturedDataset(
        dataset_id="official_announcement_events",
        dataset_type="official_announcement_event",
        critical=True,
        observations=tuple(observations),
        coverage=CoverageProof(
            requested_start=source.coverage.requested_start,
            requested_end=source.coverage.requested_end,
            actual_start=min(dates).isoformat() if dates else None,
            actual_end=max(dates).isoformat() if dates else None,
            requested_code=source.coverage.requested_code,
            returned_codes=tuple(
                sorted({item.instrument_code for item in observations})
            ),
            row_count=len(observations),
            page_count=source.coverage.page_count,
            file_count=0,
            source_reported_total=source.coverage.source_reported_total,
            configured_limits=dict(source.coverage.configured_limits),
            complete=complete,
            reason=(
                gaps[0].code
                if gaps
                else "version_conflict"
                if unresolved_conflict
                else None
            ),
            truncated=source.coverage.truncated,
        ),
        conflicts=source.conflicts,
        gaps=tuple({item.gap_id: item for item in gaps}.values()),
    )
