"""Lossy, fail-closed projection from data-snapshot-v1 to analysis-v1."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal, localcontext
from types import MappingProxyType
from zoneinfo import ZoneInfo

from ashare_ai_agent.data_snapshot import thaw, validate_snapshot
from ashare_ai_agent.evidence import EvidenceGate, EvidenceRejected
from ashare_ai_agent.filing_extraction import FIELD_UNITS, FINANCIAL_FIELDS


SHANGHAI_TZ = ZoneInfo("Asia/Shanghai")
_QUOTE_IDS = ("tencent_quote", "sina_quote")
_RISK_EVIDENCE = (
    "risk.horizon",
    "risk.loss_tolerance",
    "risk.key_risks",
    "risk.invalidators",
    "risk.adverse_scenario",
)
_BASE_GAPS = (
    "historical_price:no_audited_independent_source",
    "corporate_actions:unresolved",
)
_FINANCIAL_GAP = "financials:no_official_filing_extraction"
_NEWS_CLASSIFICATION_GAP = "news_policy:announcement_classification_missing"
_NEWS_POLICY_GAP = "news_policy:first_party_policy_missing"


def _freeze(value: object) -> object:
    if isinstance(value, Mapping):
        return MappingProxyType({key: _freeze(item) for key, item in value.items()})
    if isinstance(value, (list, tuple)):
        return tuple(_freeze(item) for item in value)
    return value


class SnapshotProjectionError(ValueError):
    """Raised when a valid snapshot cannot support the strict analysis bridge."""


@dataclass(frozen=True, slots=True)
class SnapshotAnalysisResult:
    snapshot: Mapping[str, object]
    analysis: Mapping[str, object]
    snapshot_hash: str

    def thaw_analysis(self) -> dict[str, object]:
        value = thaw(self.analysis)
        if not isinstance(value, dict):
            raise TypeError("analysis must thaw to an object")
        return value


class SnapshotAnalysisAdapter:
    def __init__(self, *, now: Callable[[], datetime] | None = None):
        self._now = now or (lambda: datetime.now(SHANGHAI_TZ))

    def project(self, snapshot: Mapping[str, object]) -> SnapshotAnalysisResult:
        validated = validate_snapshot(snapshot)
        payload = validated.thaw_snapshot()
        quote_items = self._quote_items(payload)
        analysis = self._analysis(payload, quote_items)

        try:
            EvidenceGate(now=self._now).validate(
                analysis,
                require_independent=True,
            )
        except EvidenceRejected as exc:
            critical = {issue.code for issue in exc.issues if issue.critical}
            if critical != {"corporate_actions"}:
                codes = ", ".join(sorted(critical)) or "unknown"
                raise SnapshotProjectionError(
                    f"projected analysis failed evidence validation: {codes}"
                ) from exc
        else:
            raise SnapshotProjectionError(
                "unresolved corporate actions must fail closed in EvidenceGate"
            )

        return SnapshotAnalysisResult(
            snapshot=validated.snapshot,
            analysis=_freeze(analysis),
            snapshot_hash=validated.snapshot_hash,
        )

    @staticmethod
    def _quote_items(payload: dict[str, object]) -> tuple[dict[str, object], ...]:
        observations = payload["observations"]
        if not isinstance(observations, list):
            raise SnapshotProjectionError("snapshot observations must be a list")
        by_id = {
            item.get("observation_id"): item
            for item in observations
            if isinstance(item, dict) and item.get("dataset_type") == "current_quote"
        }
        try:
            items = tuple(by_id[source_id] for source_id in _QUOTE_IDS)
        except KeyError as exc:
            raise SnapshotProjectionError(
                "projection requires verified Tencent and Sina quote sources"
            ) from exc
        if len(by_id) != 2 or any(item.get("source_status") != "ok" for item in items):
            raise SnapshotProjectionError(
                "projection requires verified Tencent and Sina quote sources"
            )
        groups = {item.get("values", {}).get("independent_group") for item in items}
        if groups != {"tencent", "sina"}:
            raise SnapshotProjectionError(
                "projection requires verified Tencent and Sina quote sources"
            )
        return items

    def _analysis(
        self,
        payload: dict[str, object],
        quote_items: tuple[dict[str, object], ...],
    ) -> dict[str, object]:
        instrument = payload["instrument"]
        if not isinstance(instrument, dict):
            raise SnapshotProjectionError("snapshot instrument must be an object")
        name = str(instrument["name"])
        price_checks = [self._price_check(item, name) for item in quote_items]
        trade_dates = {item["trade_date"] for item in price_checks}
        if len(trade_dates) != 1:
            raise SnapshotProjectionError("quote trade dates must agree")
        trade_date = str(price_checks[0]["trade_date"])
        calculation = self._calculation(price_checks[0], trade_date)
        financial_sources, financial_calculations = self._financial_evidence(payload)
        sources = [self._source(item) for item in quote_items] + financial_sources
        calculations = [calculation, *financial_calculations]
        rounds = self._rounds(
            payload,
            source_ids=[str(item["id"]) for item in sources],
            calculation_ids=[str(item["id"]) for item in calculations],
        )
        financial_verified = bool(financial_calculations)

        analysis: dict[str, object] = {
            "schema_version": "1.0",
            "instrument": {
                "code": instrument["code"],
                "name": name,
                "market": "A_SHARE",
                "exchange": instrument["exchange"],
            },
            "as_of": payload["cutoff_at"],
            "market_status": payload["market_status"],
            "verification": {
                "method": "Deterministic Tencent and Sina snapshot comparison",
                "verified_by": "snapshot-analysis-v1",
                "verified_at": payload["cutoff_at"],
                "not_independently_verified": False,
            },
            "trading_context": {
                "trade_date": trade_date,
                "suspended": payload["market_status"] == "suspended",
                "corporate_actions_status": "unresolved",
            },
            "sources": sources,
            "price_checks": price_checks,
            "validation_rounds": rounds,
            "calculations": calculations,
            "risk": {
                "horizon": "6-12 months",
                "loss_tolerance": "10%",
                "key_risks": [
                    "Historical price evidence lacks an audited independent source.",
                    (
                        "Financial cross-check coverage is limited to seven "
                        "consolidated income-statement fields."
                        if financial_verified
                        else "Financial values lack exact official filing extraction."
                    ),
                    "News and policy interpretation is not implemented in this release.",
                ],
                "invalidators": [
                    "Any quote identity, freshness, or calculation check becomes inconsistent."
                ],
                "adverse_scenario": (
                    "A bounded research scenario includes a value decline of at least 15%."
                ),
            },
            "conclusion": {
                "status": "insufficient_data",
                "confidence": "insufficient",
                "summary": (
                    "Available evidence is incomplete and supports no directional conclusion."
                ),
                "confidence_reason": (
                    (
                        "Audited historical corroboration, news interpretation, and "
                        "corporate-action classification remain incomplete."
                        if financial_verified
                        else "Official filing extraction, audited historical corroboration, "
                        "news interpretation, and corporate-action classification are incomplete."
                    )
                ),
            },
            "execution": dict(payload["execution"]),
            "assumptions": [
                "Tencent and Sina quote observations are used only for bounded price checks."
            ],
            "known_gaps": self._known_gaps(
                payload, financial_verified=financial_verified
            ),
            "scenario_questions": [
                "How would the evidence change after first-party filing extraction?"
            ],
            "opinions": [
                "The snapshot is suitable only for incomplete research evidence review."
            ],
        }
        return analysis

    @staticmethod
    def _financial_evidence(
        payload: dict[str, object],
    ) -> tuple[list[dict[str, object]], list[dict[str, object]]]:
        observations = payload.get("observations")
        conflicts = payload.get("conflicts")
        gaps = payload.get("gaps")
        instrument = payload.get("instrument")
        if (
            not isinstance(observations, list)
            or not isinstance(conflicts, list)
            or not isinstance(gaps, list)
            or not isinstance(instrument, dict)
        ):
            return [], []
        official_items = [
            item
            for item in observations
            if isinstance(item, dict)
            and item.get("dataset_type") == "official_filing_extraction"
            and item.get("source_status") == "ok"
            and item.get("source_kind") == "first_party_exchange"
            and item.get("evidence_class") == "first_party_reported"
            and item.get("known_gaps") == []
        ]
        if len(official_items) != 1:
            return [], []
        official = official_items[0]
        values = official.get("values")
        value_units = official.get("value_units")
        version = official.get("report_version")
        if (
            not isinstance(values, dict)
            or not isinstance(value_units, dict)
            or not isinstance(version, dict)
            or values.get("cross_check_status") != "matched"
            or values.get("cross_checked_fields") != list(FINANCIAL_FIELDS)
            or official.get("instrument_code") != instrument.get("code")
            or official.get("exchange") != instrument.get("exchange")
        ):
            return [], []
        vendor_id = values.get("matched_tushare_observation_id")
        vendors = [
            item
            for item in observations
            if isinstance(item, dict)
            and item.get("observation_id") == vendor_id
            and item.get("dataset_type") == "income"
            and item.get("source_status") == "ok"
            and item.get("evidence_class") == "licensed_vendor_reported"
            and item.get("instrument_code") == official.get("instrument_code")
            and item.get("exchange") == official.get("exchange")
            and item.get("report_version") == version
        ]
        if len(vendors) != 1:
            return [], []
        vendor = vendors[0]
        vendor_values = vendor.get("values")
        vendor_units = vendor.get("value_units")
        if not isinstance(vendor_values, dict) or not isinstance(vendor_units, dict):
            return [], []
        related_ids = {str(official.get("observation_id")), str(vendor_id)}
        if any(
            isinstance(item, dict)
            and not item.get("resolved")
            and related_ids.intersection(
                value for value in item.get("observation_ids", []) if isinstance(value, str)
            )
            for item in conflicts
        ) or any(
            isinstance(item, dict)
            and item.get("dataset_type") == "official_filing_extraction"
            and item.get("critical")
            for item in gaps
        ):
            return [], []

        code = str(official["instrument_code"])
        period = values.get("fiscal_period")
        if not isinstance(period, str) or version.get("end_date") != period:
            return [], []
        sources: list[dict[str, object]] = []
        calculations: list[dict[str, object]] = []
        for field in FINANCIAL_FIELDS:
            unit = FIELD_UNITS[field]
            if (
                value_units.get(f"official_{field}") != unit
                or value_units.get(f"tushare_{field}") != unit
                or value_units.get(f"delta_{field}") != unit
                or vendor_units.get(field) != unit
            ):
                return [], []
            try:
                official_value = Decimal(str(values[f"official_{field}"]))
                embedded_vendor_value = Decimal(str(values[f"tushare_{field}"]))
                vendor_value = Decimal(str(vendor_values[field]))
                delta = Decimal(str(values[f"delta_{field}"]))
            except (KeyError, ArithmeticError, ValueError):
                return [], []
            if (
                not all(
                    item.is_finite()
                    for item in (
                        official_value,
                        embedded_vendor_value,
                        vendor_value,
                        delta,
                    )
                )
                or embedded_vendor_value != vendor_value
                or official_value - vendor_value != 0
                or delta != 0
            ):
                return [], []
            official_source_id = f"official_filing.{code}.{period}.{field}"
            vendor_source_id = f"tushare_income.{code}.{period}.{field}"
            sources.extend(
                (
                    {
                        "id": official_source_id,
                        "provider": official["provider"],
                        "url": official["source_url"],
                        "retrieved_at": official["retrieved_at"],
                        "effective_at": official["effective_at"],
                        "status": "ok",
                        "adjustment": "none",
                        "currency": "CNY",
                        "unit": unit,
                        "independent_group": "official_exchange",
                        "reported_value": official_value,
                        "reported_period": period,
                    },
                    {
                        "id": vendor_source_id,
                        "provider": vendor["provider"],
                        "url": vendor["source_url"],
                        "retrieved_at": vendor["retrieved_at"],
                        "effective_at": vendor["effective_at"],
                        "status": "ok",
                        "adjustment": "none",
                        "currency": "CNY",
                        "unit": unit,
                        "independent_group": "tushare",
                        "reported_value": vendor_value,
                        "reported_period": period,
                    },
                )
            )
            calculations.append(
                {
                    "id": f"official_filing_cross_check.{field}",
                    "operation": "subtract",
                    "operands": [
                        {
                            "name": f"official_{field}",
                            "value": official_value,
                            "unit": unit,
                            "source_ids": [official_source_id],
                            "source_field": "reported_value",
                        },
                        {
                            "name": f"tushare_{field}",
                            "value": vendor_value,
                            "unit": unit,
                            "source_ids": [vendor_source_id],
                            "source_field": "reported_value",
                        },
                    ],
                    "expected": Decimal("0"),
                    "unit": unit,
                    "tolerance": Decimal("0"),
                    "period": period,
                    "adjustment": "none",
                }
            )
        return sources, calculations

    @staticmethod
    def _source(item: dict[str, object]) -> dict[str, object]:
        values = item["values"]
        if not isinstance(values, dict):
            raise SnapshotProjectionError("quote values must be an object")
        return {
            "id": item["observation_id"],
            "provider": item["provider"],
            "url": item["source_url"],
            "retrieved_at": item["retrieved_at"],
            "effective_at": item["effective_at"],
            "status": "ok",
            "adjustment": item["adjustment_method"] or "none",
            "currency": item["currency"],
            "unit": item["unit"],
            "independent_group": values["independent_group"],
        }

    @staticmethod
    def _price_check(item: dict[str, object], name: str) -> dict[str, object]:
        values = item["values"]
        if not isinstance(values, dict):
            raise SnapshotProjectionError("quote values must be an object")
        if values.get("name") != name:
            raise SnapshotProjectionError("quote instrument names must agree")
        try:
            price = Decimal(str(values["price"]))
            previous_close = Decimal(str(values["previous_close"]))
        except (KeyError, ArithmeticError) as exc:
            raise SnapshotProjectionError("quote values must be numeric") from exc
        if not price.is_finite() or not previous_close.is_finite():
            raise SnapshotProjectionError("quote values must be finite")
        return {
            "source_id": item["observation_id"],
            "instrument_name": name,
            "price": price,
            "previous_close": previous_close,
            "trade_date": values["trade_date"],
        }

    @staticmethod
    def _calculation(
        price_check: dict[str, object], trade_date: str
    ) -> dict[str, object]:
        old = price_check["previous_close"]
        new = price_check["price"]
        if not isinstance(old, Decimal) or not isinstance(new, Decimal) or old <= 0:
            raise SnapshotProjectionError("quote calculation requires positive Decimals")
        with localcontext() as context:
            context.prec = 28
            expected = (new - old) / abs(old) * Decimal(100)
        source_id = str(price_check["source_id"])
        return {
            "id": "current_price_percent_change",
            "operation": "percent_change",
            "operands": [
                {
                    "name": "previous_close",
                    "value": old,
                    "unit": "CNY/share",
                    "source_ids": [source_id],
                    "source_field": "previous_close",
                },
                {
                    "name": "current_price",
                    "value": new,
                    "unit": "CNY/share",
                    "source_ids": [source_id],
                    "source_field": "price",
                },
            ],
            "expected": expected,
            "unit": "%",
            "tolerance": Decimal("0.000001"),
            "period": trade_date,
            "adjustment": "none",
        }

    @staticmethod
    def _rounds(
        payload: dict[str, object],
        *,
        source_ids: list[str],
        calculation_ids: list[str],
    ) -> list[dict[str, object]]:
        snapshot_rounds = payload["validation_rounds"]
        if not isinstance(snapshot_rounds, list):
            raise SnapshotProjectionError("snapshot validation rounds must be a list")
        statuses = {
            item["id"]: item["status"]
            for item in snapshot_rounds
            if isinstance(item, dict)
        }
        return [
            {
                "id": "provenance_freshness",
                "status": statuses["provenance_freshness"],
                "evidence": source_ids,
            },
            {
                "id": "cross_source_consistency",
                "status": statuses["cross_source_consistency"],
                "evidence": source_ids,
            },
            {
                "id": "risk_calculation_review",
                "status": statuses["risk_calculation_review"],
                "evidence": [*calculation_ids, *_RISK_EVIDENCE],
            },
        ]

    @staticmethod
    def _known_gaps(
        payload: dict[str, object], *, financial_verified: bool
    ) -> list[str]:
        gaps = payload["gaps"]
        conflicts = payload["conflicts"]
        coverage = payload["coverage"]
        if (
            not isinstance(gaps, list)
            or not isinstance(conflicts, list)
            or not isinstance(coverage, list)
        ):
            raise SnapshotProjectionError(
                "snapshot gaps, conflicts, and coverage must be lists"
            )
        projected = {
            *(
                f"snapshot_gap:{item['dataset_type']}:{item['code']}"
                for item in gaps
                if isinstance(item, dict)
            ),
            *(
                "snapshot_conflict:"
                f"{item['conflict_type']}:{item['conflict_id']}"
                for item in conflicts
                if isinstance(item, dict) and not item["resolved"]
            ),
        }
        event_complete = any(
            isinstance(item, dict)
            and item.get("dataset_id") == "official_announcement_events"
            and item.get("complete") is True
            for item in coverage
        )
        event_gap = any(
            isinstance(item, dict)
            and item.get("dataset_type") == "official_announcement_event"
            for item in gaps
        )
        news_gap = (
            _NEWS_POLICY_GAP
            if event_complete and not event_gap
            else _NEWS_CLASSIFICATION_GAP
        )
        fixed = [_BASE_GAPS[0], news_gap, _BASE_GAPS[1]]
        if not financial_verified:
            fixed.insert(1, _FINANCIAL_GAP)
        return [*fixed, *sorted(projected)]
