"""Bounded coordination of licensed and first-party A-share evidence."""

from __future__ import annotations

import hashlib
from collections.abc import Callable, Mapping
from dataclasses import dataclass, replace
from datetime import date, datetime, time, timedelta
from pathlib import Path
from tempfile import NamedTemporaryFile
from zoneinfo import ZoneInfo

from ashare_ai_agent.announcement_events import classify_announcement_dataset
from ashare_ai_agent.data_snapshot import DataSnapshotBuilder, SnapshotResult
from ashare_ai_agent.errors import ExitCode
from ashare_ai_agent.exchange_announcements import (
    AnnouncementRecord,
    ExchangeAnnouncementClient,
    PdfDocument,
)
from ashare_ai_agent.filing_extraction import (
    build_official_filing_dataset,
    full_annual_report_year,
    read_pdf_pages,
)
from ashare_ai_agent.market_data import (
    ProviderQuoteFailure,
    QuoteEvidence,
    collect_quote_evidence,
    resolve_instrument,
)
from ashare_ai_agent.source_contract import (
    CapturedDataset,
    CoverageProof,
    Gap,
    Observation,
    SourceFailure,
)
from ashare_ai_agent.tushare_client import TushareHttpClient


DAILY_CALENDAR_LOOKBACK_DAYS = 547
DAILY_REQUIRED_ROWS = 260
DAILY_MAX_ROWS = 400
MONEYFLOW_CALENDAR_LOOKBACK_DAYS = 126
MONEYFLOW_REQUIRED_ROWS = 60
MONEYFLOW_MAX_ROWS = 100
INCOME_LOOKBACK_YEARS = 8
INCOME_REQUIRED_PERIODS = 20
INCOME_MAX_ROWS = 200
ANNOUNCEMENT_LOOKBACK_DAYS = 365
ANNUAL_REPORT_YEARS = 5
ORDINARY_PDF_LIMIT = 20
ANNUAL_PDF_LIMIT = 5
TOTAL_PDF_BYTES = 250 * 1024 * 1024

_SHANGHAI = ZoneInfo("Asia/Shanghai")
@dataclass(frozen=True, slots=True)
class CollectionResult:
    snapshot: SnapshotResult
    completed_trade_date: date | None
    exit_code: ExitCode

    def to_public_dict(self, *, output: Path | None = None) -> dict[str, object]:
        payload = {
            "status": self.snapshot.snapshot["collection_status"],
            "snapshot_hash": self.snapshot.snapshot_hash,
            "instrument": self.snapshot.snapshot["instrument"],
            "as_of": self.snapshot.snapshot["as_of"],
            "cutoff_at": self.snapshot.snapshot["cutoff_at"],
            "completed_trade_date": (
                self.completed_trade_date.isoformat()
                if self.completed_trade_date is not None
                else None
            ),
            "coverage": [
                {
                    "dataset_id": item["dataset_id"],
                    "complete": item["complete"],
                    "truncated": item["truncated"],
                    "row_count": item["row_count"],
                }
                for item in self.snapshot.snapshot["coverage"]
            ],
            "conflicts": [
                {
                    "conflict_id": item["conflict_id"],
                    "severity": item["severity"],
                }
                for item in self.snapshot.snapshot["conflicts"]
            ],
            "gaps": [
                {
                    "gap_id": item["gap_id"],
                    "code": item["code"],
                    "recovery_step": item["recovery_step"],
                }
                for item in self.snapshot.snapshot["gaps"]
            ],
            "execution": self.snapshot.snapshot["execution"],
        }
        if output is not None:
            payload["output"] = output
        return payload


@dataclass(frozen=True, slots=True)
class SourceCheckResult:
    status: str
    exit_code: ExitCode
    checks: tuple[Mapping[str, object], ...]

    def to_public_dict(self) -> dict[str, object]:
        return {"status": self.status, "checks": [dict(item) for item in self.checks]}


def _atomic_write_bytes(path: Path, body: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary_path = None
    try:
        with NamedTemporaryFile(
            "wb",
            dir=path.parent,
            prefix=f".{path.name}.",
            suffix=".tmp",
            delete=False,
        ) as temporary:
            temporary_path = Path(temporary.name)
            temporary.write(body)
        temporary_path.replace(path)
    finally:
        if temporary_path is not None:
            temporary_path.unlink(missing_ok=True)


def _gap(
    dataset_type: str,
    code: str,
    *,
    critical: bool,
    reason: str,
    recovery_step: str,
    suffix: str | None = None,
) -> Gap:
    return Gap(
        gap_id=f"{dataset_type}.{suffix or code}",
        dataset_type=dataset_type,
        code=code,
        critical=critical,
        reason=reason,
        recovery_step=recovery_step,
    )


def _failure_dataset(
    dataset_type: str,
    code: str,
    start: date,
    end: date,
    failure: SourceFailure,
) -> CapturedDataset:
    return CapturedDataset(
        dataset_id=dataset_type,
        dataset_type=dataset_type,
        critical=True,
        observations=(),
        coverage=CoverageProof(
            requested_start=start.isoformat(),
            requested_end=end.isoformat(),
            actual_start=None,
            actual_end=None,
            requested_code=code,
            returned_codes=(),
            row_count=0,
            page_count=0,
            file_count=0,
            source_reported_total=None,
            configured_limits={},
            complete=False,
            reason=failure.code,
            truncated=failure.code == "truncated",
        ),
        gaps=(
            _gap(
                dataset_type,
                failure.code,
                critical=True,
                reason="source collection failed",
                recovery_step="check source access and retry collection",
            ),
        ),
    )


def _trade_date(item: Observation) -> date:
    value = item.values.get("trade_date")
    if not isinstance(value, str):
        raise ValueError("trade_date is missing")
    return date.fromisoformat(value)


def _trim_rows(
    dataset: CapturedDataset,
    *,
    required: int,
    maximum: int,
    period_field: str,
) -> CapturedDataset:
    raw = tuple(dataset.observations)
    gaps = list(dataset.gaps)
    truncated = dataset.coverage.truncated or len(raw) > maximum
    if truncated:
        selected = raw
        gaps.append(
            _gap(
                dataset.dataset_type,
                "truncated",
                critical=True,
                reason=f"source returned more than {maximum} rows",
                recovery_step="narrow the approved window or verify source pagination",
            )
        )
    elif period_field == "end_date":
        periods = sorted(
            {
                str(item.report_version["end_date"])
                for item in raw
                if item.report_version is not None
            },
            reverse=True,
        )
        selected_periods = set(periods[:required])
        selected = tuple(
            item
            for item in raw
            if item.report_version is not None
            and str(item.report_version["end_date"]) in selected_periods
        )
        if len(periods) < required:
            gaps.append(
                _gap(
                    dataset.dataset_type,
                    "unavailable",
                    critical=True,
                    reason=f"fewer than {required} distinct reporting periods",
                    recovery_step="obtain the missing licensed financial periods",
                )
            )
    else:
        ordered = sorted(raw, key=_trade_date, reverse=True)
        selected = tuple(sorted(ordered[:required], key=_trade_date))
        if len(raw) < required:
            gaps.append(
                _gap(
                    dataset.dataset_type,
                    "unavailable",
                    critical=True,
                    reason=f"fewer than {required} completed trading-day rows",
                    recovery_step="obtain the missing licensed historical rows",
                )
            )
    limits = dict(dataset.coverage.configured_limits)
    limits["rows"] = maximum
    return replace(
        dataset,
        observations=selected,
        coverage=replace(
            dataset.coverage,
            row_count=len(raw) if truncated else len(selected),
            source_reported_total=len(raw),
            configured_limits=limits,
            complete=not gaps,
            reason=gaps[0].code if gaps else None,
            truncated=truncated,
        ),
        gaps=tuple({item.gap_id: item for item in gaps}.values()),
    )


def _merge_announcements(
    ordinary: CapturedDataset, annual: CapturedDataset
) -> CapturedDataset:
    observations = {}
    for dataset in (ordinary, annual):
        for item in dataset.observations:
            identity = (
                item.instrument_code,
                item.exchange,
                str(item.values.get("title", "")),
                str(item.values.get("published_date", "")),
                str(item.values.get("pdf_url", "")),
            )
            existing = observations.get(identity)
            item_has_issuer = bool(item.values.get("issuer_name"))
            existing_has_issuer = bool(
                existing and existing.values.get("issuer_name")
            )
            if existing is None or (
                item_has_issuer and not existing_has_issuer
            ) or (
                item_has_issuer == existing_has_issuer
                and item.observation_id < existing.observation_id
            ):
                observations[identity] = item
    gaps = {
        item.gap_id: item for dataset in (ordinary, annual) for item in dataset.gaps
    }
    conflicts = {
        item.conflict_id: item
        for dataset in (ordinary, annual)
        for item in dataset.conflicts
    }
    dates = [date.fromisoformat(str(item.values["published_date"])) for item in observations.values()]
    return CapturedDataset(
        dataset_id="announcements",
        dataset_type="announcement_metadata",
        critical=True,
        observations=tuple(observations.values()),
        coverage=CoverageProof(
            requested_start=min(
                ordinary.coverage.requested_start, annual.coverage.requested_start
            ),
            requested_end=max(
                ordinary.coverage.requested_end, annual.coverage.requested_end
            ),
            actual_start=min(dates).isoformat() if dates else None,
            actual_end=max(dates).isoformat() if dates else None,
            requested_code=ordinary.coverage.requested_code,
            returned_codes=ordinary.coverage.returned_codes,
            row_count=len(observations),
            page_count=ordinary.coverage.page_count + annual.coverage.page_count,
            file_count=0,
            source_reported_total=(
                (ordinary.coverage.source_reported_total or 0)
                + (annual.coverage.source_reported_total or 0)
            ),
            configured_limits={"pages": 50, "records": 1000, "pdf_bytes": TOTAL_PDF_BYTES},
            complete=ordinary.coverage.complete and annual.coverage.complete and not gaps,
            reason=next(iter(gaps.values())).code if gaps else None,
            truncated=ordinary.coverage.truncated or annual.coverage.truncated,
        ),
        conflicts=tuple(conflicts.values()),
        gaps=tuple(gaps.values()),
    )


class DataCollector:
    def __init__(
        self,
        *,
        tushare=None,
        announcements=None,
        quote_collector=None,
        filing_page_reader=None,
        now: Callable[[], datetime] | None = None,
        cache_root: Path | None = None,
    ):
        self._tushare = tushare or TushareHttpClient()
        self._announcements = announcements or ExchangeAnnouncementClient()
        self._quote_collector = quote_collector or collect_quote_evidence
        self._filing_page_reader = filing_page_reader or read_pdf_pages
        self._now = now or (lambda: datetime.now(_SHANGHAI))
        self._cache_root = Path(cache_root or Path(".ashare-agent/cache"))

    def __enter__(self) -> DataCollector:
        return self

    def __exit__(self, exc_type, exc, traceback) -> None:
        self.close()

    def close(self) -> None:
        self._tushare.close()
        self._announcements.close()

    def source_check(self) -> SourceCheckResult:
        try:
            datasets = self._tushare.source_check()
        except SourceFailure as failure:
            return SourceCheckResult(
                status="not_ready",
                exit_code=failure.exit_code,
                checks=(failure.to_public_dict(),),
            )
        checks = tuple(
            {
                "dataset_id": dataset.dataset_id,
                "status": "ready" if dataset.coverage.complete else "not_ready",
                "row_count": dataset.coverage.row_count,
            }
            for dataset in datasets
        )
        ready = bool(checks) and all(item["status"] == "ready" for item in checks)
        return SourceCheckResult(
            status="ready" if ready else "not_ready",
            exit_code=ExitCode.OK if ready else ExitCode.EVIDENCE_REJECTED,
            checks=checks,
        )

    def _download_filings(
        self, dataset: CapturedDataset, *, as_of: date
    ) -> CapturedDataset:
        annual_by_year: dict[int, list[Observation]] = {}
        ordinary = []
        for item in dataset.observations:
            title = str(item.values.get("title", ""))
            annual_year = full_annual_report_year(title)
            if annual_year is not None:
                annual_by_year.setdefault(annual_year, []).append(item)
            else:
                ordinary.append(item)
        ordinary.sort(key=lambda item: (item.effective_at, item.observation_id), reverse=True)
        selected = ordinary[:ORDINARY_PDF_LIMIT]
        gaps = list(dataset.gaps)
        for year in range(as_of.year - 1, as_of.year - ANNUAL_REPORT_YEARS - 1, -1):
            candidates = sorted(
                annual_by_year.get(year, ()),
                key=lambda item: (
                    item.effective_at,
                    item.observation_id,
                ),
                reverse=True,
            )
            if not candidates:
                gaps.append(
                    _gap(
                        "announcement_metadata",
                        "unavailable",
                        critical=True,
                        reason=f"annual report for fiscal year {year} is missing",
                        recovery_step="retry the first-party annual-report query",
                        suffix=f"annual_report_{year}",
                    )
                )
            else:
                selected.append(candidates[0])
        selected = selected[: ORDINARY_PDF_LIMIT + ANNUAL_PDF_LIMIT]
        remaining = TOTAL_PDF_BYTES
        downloaded = []
        for item in selected:
            values = dict(item.values)
            try:
                record = AnnouncementRecord(
                    announcement_id=item.observation_id,
                    instrument_code=item.instrument_code,
                    issuer_name=(
                        str(values["issuer_name"])
                        if values.get("issuer_name") not in (None, "")
                        else None
                    ),
                    title=str(values["title"]),
                    published_date=date.fromisoformat(str(values["published_date"])),
                    category=str(values["category"]),
                    pdf_url=str(values["pdf_url"]),
                    exchange=item.exchange,
                    old_codes=tuple(values.get("old_codes", ())),
                )
                document: PdfDocument = self._announcements.download_pdf(
                    record, remaining_bytes=remaining
                )
                if (
                    document.sha256 != hashlib.sha256(document.body).hexdigest()
                    or document.size_bytes != len(document.body)
                ):
                    raise SourceFailure(
                        "exchange_pdf", "source_error", transport_failure=False
                    )
                target = self._cache_root / "pdfs" / f"{document.sha256}.pdf"
                if not target.exists():
                    _atomic_write_bytes(target, document.body)
                remaining -= document.size_bytes
                values.update(
                    {
                        "body_available": True,
                        "pdf_hash": document.sha256,
                        "pdf_size": document.size_bytes,
                        "pdf_mime": document.mime_type,
                        "final_url": document.final_url,
                    }
                )
                downloaded.append(
                    replace(
                        item,
                        retrieved_at=self._now().astimezone(_SHANGHAI).isoformat(),
                        values=values,
                    )
                )
            except (KeyError, TypeError, ValueError, SourceFailure) as failure:
                code = failure.code if isinstance(failure, SourceFailure) else "source_error"
                gaps.append(
                    _gap(
                        "announcement_metadata",
                        code,
                        critical=True,
                        reason="validated filing body is unavailable",
                        recovery_step="retry the bounded first-party PDF download",
                        suffix=f"{item.observation_id}.pdf",
                    )
                )
                downloaded.append(item)
        return replace(
            dataset,
            observations=tuple(downloaded),
            coverage=replace(
                dataset.coverage,
                row_count=len(downloaded),
                file_count=sum(
                    item.values.get("body_available") is True for item in downloaded
                ),
                complete=not gaps,
                reason=gaps[0].code if gaps else None,
            ),
            gaps=tuple({item.gap_id: item for item in gaps}.values()),
        )

    def collect(self, code: str, as_of: date) -> CollectionResult:
        instrument = resolve_instrument(code)
        now = self._now().astimezone(_SHANGHAI)
        if as_of > now.date():
            raise ValueError("as_of must not be in the future")
        starts = {
            "daily": as_of - timedelta(days=DAILY_CALENDAR_LOOKBACK_DAYS - 1),
            "moneyflow": as_of - timedelta(days=MONEYFLOW_CALENDAR_LOOKBACK_DAYS),
            "income": date(as_of.year - INCOME_LOOKBACK_YEARS, 1, 1),
            "ordinary": as_of - timedelta(days=ANNOUNCEMENT_LOOKBACK_DAYS),
            "annual": date(as_of.year - 6, 1, 1),
        }
        transport_failed = False

        def capture(dataset_type, start, call):
            nonlocal transport_failed
            try:
                return call()
            except SourceFailure as failure:
                transport_failed = transport_failed or failure.transport_failure
                return _failure_dataset(dataset_type, code, start, as_of, failure)

        stock = capture(
            "stock_basic", as_of, lambda: self._tushare.stock_basic(code)
        )
        daily_raw = capture(
            "daily",
            starts["daily"],
            lambda: self._tushare.daily(code, starts["daily"], as_of),
        )
        current_day_pending = (
            as_of == now.date()
            and as_of.weekday() < 5
            and now.time() < time(15, 30)
        )
        if current_day_pending:
            daily_raw = replace(
                daily_raw,
                observations=tuple(
                    item
                    for item in daily_raw.observations
                    if _trade_date(item) != as_of
                ),
            )
        daily = _trim_rows(
            daily_raw,
            required=DAILY_REQUIRED_ROWS,
            maximum=DAILY_MAX_ROWS,
            period_field="trade_date",
        )
        completed_dates = [
            _trade_date(item)
            for item in daily.observations
            if _trade_date(item) <= as_of
        ]
        completed_trade_date = max(completed_dates) if completed_dates else None
        moneyflow = _trim_rows(
            capture(
                "moneyflow",
                starts["moneyflow"],
                lambda: self._tushare.moneyflow(code, starts["moneyflow"], as_of),
            ),
            required=MONEYFLOW_REQUIRED_ROWS,
            maximum=MONEYFLOW_MAX_ROWS,
            period_field="trade_date",
        )
        income = _trim_rows(
            capture(
                "income",
                starts["income"],
                lambda: self._tushare.income(code, starts["income"], as_of),
            ),
            required=INCOME_REQUIRED_PERIODS,
            maximum=INCOME_MAX_ROWS,
            period_field="end_date",
        )
        if instrument.exchange == "SH":
            def ordinary_call():
                return self._announcements.collect_sse(
                    code, start=starts["ordinary"], end=as_of
                )

            def annual_call():
                return self._announcements.collect_sse(
                    code, start=starts["annual"], end=as_of, annual_only=True
                )
        else:
            method = (
                self._announcements.collect_szse
                if instrument.exchange == "SZ"
                else self._announcements.collect_bse
            )

            def ordinary_call():
                return method(code, start=starts["ordinary"], end=as_of)

            def annual_call():
                return method(
                    code,
                    start=starts["annual"],
                    end=as_of,
                    annual_only=True,
                )
        ordinary = capture(
            "announcement_metadata", starts["ordinary"], ordinary_call
        )
        annual = capture("announcement_metadata", starts["annual"], annual_call)
        announcement_metadata = _merge_announcements(ordinary, annual)
        filings = self._download_filings(announcement_metadata, as_of=as_of)
        current_time = now.time()
        session_open = as_of == now.date() and as_of.weekday() < 5 and (
            time(9, 30) <= current_time <= time(11, 30)
            or time(13) <= current_time <= time(15)
        )
        cutoff = (
            now
            if as_of == now.date()
            else datetime.combine(as_of, time(15), tzinfo=_SHANGHAI)
        )
        try:
            if session_open:
                quote_evidence = self._quote_collector(code)
            elif as_of == now.date():
                quote_evidence = self._quote_collector(
                    code, expected_trade_date=completed_trade_date
                )
            else:
                quote_evidence = self._quote_collector(code, cutoff=cutoff)
            cutoff = quote_evidence.cutoff
        except SourceFailure as failure:
            transport_failed = transport_failed or failure.transport_failure
            if session_open:
                cutoff = self._now().astimezone(_SHANGHAI)
            quote_evidence = QuoteEvidence(
                status="insufficient_data",
                code=code,
                exchange=instrument.exchange,
                name=None,
                cutoff=cutoff,
                timezone="Asia/Shanghai",
                observations=(),
                failures=(
                    ProviderQuoteFailure(
                        provider="fixed quote providers",
                        independent_group="quote",
                        code=failure.code,
                        message="quote collection failed",
                    ),
                ),
                price_relative_difference=None,
                previous_close_relative_difference=None,
                issues=(),
                summary="Quote evidence is unavailable.",
            )
        official_events = classify_announcement_dataset(
            announcement_metadata,
            cutoff_at=cutoff,
        )
        name = next(
            (
                str(item.values["name"])
                for item in stock.observations
                if item.values.get("name")
            ),
            quote_evidence.name or "Name unavailable",
        )
        market_open = (
            session_open
            and quote_evidence.status != "insufficient_data"
            and any(item.trade_date == as_of for item in quote_evidence.observations)
        )
        official_financials = build_official_filing_dataset(
            code=code,
            exchange=instrument.exchange,
            issuer_name=name,
            cutoff_at=cutoff,
            announcements=announcement_metadata,
            downloaded_filings=filings,
            income=income,
            cache_root=self._cache_root,
            page_reader=self._filing_page_reader,
        )
        snapshot = DataSnapshotBuilder().build(
            instrument=instrument,
            name=name,
            as_of=as_of,
            cutoff_at=cutoff,
            market_status="open" if market_open else "closed",
            datasets=(
                stock,
                daily,
                moneyflow,
                income,
                filings,
                official_events,
                official_financials,
            ),
            quote_evidence=quote_evidence,
        )
        exit_code = (
            ExitCode.ENDPOINT_POLICY_OR_NETWORK
            if transport_failed
            else ExitCode.OK
            if snapshot.snapshot["collection_status"] == "complete"
            else ExitCode.EVIDENCE_REJECTED
        )
        return CollectionResult(snapshot, completed_trade_date, exit_code)
