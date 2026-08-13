"""Deterministic, fail-closed extraction of official annual-report values."""

from __future__ import annotations

import hashlib
import multiprocessing
import re
import unicodedata
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path
from types import MappingProxyType

from ashare_ai_agent.source_contract import (
    CapturedDataset,
    Conflict,
    CoverageProof,
    Gap,
    Observation,
)


FINANCIAL_FIELDS = (
    "basic_eps",
    "total_revenue",
    "revenue",
    "operate_profit",
    "total_profit",
    "n_income",
    "n_income_attr_p",
)

FIELD_UNITS = MappingProxyType(
    {
        "basic_eps": "CNY/share",
        "total_revenue": "CNY",
        "revenue": "CNY",
        "operate_profit": "CNY",
        "total_profit": "CNY",
        "n_income": "CNY",
        "n_income_attr_p": "CNY",
    }
)

FIELD_LABELS = MappingProxyType(
    {
        "basic_eps": ("基本每股收益",),
        "total_revenue": ("营业总收入",),
        "revenue": ("营业收入",),
        "operate_profit": ("营业利润",),
        "total_profit": ("利润总额",),
        "n_income": ("净利润",),
        "n_income_attr_p": (
            "归属于母公司股东的净利润",
            "归属于母公司所有者的净利润",
        ),
    }
)

_NUMBER = re.compile(r"(?<![\d.])[(]?[+\-]?\d[\d,]*(?:\.\d+)?[)]?")
_FULL_ANNUAL_TITLE = re.compile(
    r"(?<!\d)(20\d{2})(?:年?年度报告|\s+annual report)"
    r"(?:\((?:修订版?|修订稿|更正后)\))?\s*$",
    re.IGNORECASE,
)
_STOP_HEADINGS = (
    "母公司利润表",
    "合并现金流量表",
    "母公司现金流量表",
    "合并资产负债表",
    "母公司资产负债表",
)
PDF_MAX_PAGES = 400
PDF_MAX_TEXT_BYTES = 20 * 1024 * 1024
PDF_TIMEOUT_SECONDS = 60


class FilingExtractionError(ValueError):
    """An extraction gate failed without allowing a guessed value."""

    def __init__(self, detail_code: str, gap_code: str, message: str):
        self.detail_code = detail_code
        self.gap_code = gap_code
        super().__init__(message)


@dataclass(frozen=True, slots=True)
class ExtractedIncomeStatement:
    fiscal_period: date
    page_start: int
    page_end: int
    unit_text: str
    values: Mapping[str, Decimal]
    labels: Mapping[str, str]

    def __post_init__(self) -> None:
        object.__setattr__(self, "values", MappingProxyType(dict(self.values)))
        object.__setattr__(self, "labels", MappingProxyType(dict(self.labels)))


def _pdf_error(detail_code: str, gap_code: str, message: str) -> tuple[str, str, str]:
    return detail_code, gap_code, message


def _enforce_pdf_limits(*, page_count: int, text_bytes: int) -> None:
    if not 1 <= page_count <= PDF_MAX_PAGES:
        raise FilingExtractionError(
            "pdf_resource_limit",
            "truncated",
            "PDF page count is outside the approved limit",
        )
    if text_bytes > PDF_MAX_TEXT_BYTES:
        raise FilingExtractionError(
            "pdf_resource_limit",
            "truncated",
            "PDF extracted text exceeds the approved limit",
        )


def _pdf_worker(path: str, connection) -> None:
    try:
        from pypdf import PdfReader

        reader = PdfReader(path, strict=True)
        if reader.is_encrypted:
            connection.send(
                (
                    "error",
                    _pdf_error("pdf_encrypted", "source_error", "PDF is encrypted"),
                )
            )
            return
        _enforce_pdf_limits(page_count=len(reader.pages), text_bytes=0)
        pages = []
        text_bytes = 0
        for page in reader.pages:
            text = page.extract_text() or ""
            if not isinstance(text, str):
                raise TypeError("PDF page text must be a string")
            text_bytes += len(text.encode("utf-8"))
            _enforce_pdf_limits(page_count=len(reader.pages), text_bytes=text_bytes)
            pages.append(text)
        if not any(page.strip() for page in pages):
            connection.send(
                (
                    "error",
                    _pdf_error(
                        "pdf_text_missing",
                        "unavailable",
                        "PDF contains no usable text",
                    ),
                )
            )
            return
        connection.send(("ok", tuple(pages)))
    except FilingExtractionError as exc:
        connection.send(
            ("error", _pdf_error(exc.detail_code, exc.gap_code, str(exc)))
        )
    except Exception:  # noqa: BLE001 - child errors are deliberately sanitized
        connection.send(
            (
                "error",
                _pdf_error("pdf_invalid", "source_error", "PDF parsing failed"),
            )
        )
    finally:
        connection.close()


def read_pdf_pages(
    path: Path, *, timeout_seconds: int = PDF_TIMEOUT_SECONDS
) -> tuple[str, ...]:
    """Read bounded PDF text in a disposable child process."""

    path = Path(path)
    if not path.is_file():
        raise FilingExtractionError(
            "pdf_invalid", "source_error", "validated PDF cache entry is unavailable"
        )
    if isinstance(timeout_seconds, bool) or not 1 <= timeout_seconds <= 300:
        raise ValueError("timeout_seconds must be between 1 and 300")

    context = multiprocessing.get_context("spawn")
    parent, child = context.Pipe(duplex=False)
    process = context.Process(target=_pdf_worker, args=(str(path), child), daemon=True)
    process.start()
    child.close()
    try:
        if not parent.poll(timeout_seconds):
            process.terminate()
            process.join(5)
            raise FilingExtractionError(
                "pdf_resource_limit", "truncated", "PDF parsing exceeded the deadline"
            )
        try:
            status, payload = parent.recv()
        except EOFError as exc:
            raise FilingExtractionError(
                "pdf_invalid", "source_error", "PDF worker ended without a result"
            ) from exc
    finally:
        parent.close()

    process.join(5)
    if process.is_alive():
        process.terminate()
        process.join(5)
        raise FilingExtractionError(
            "pdf_resource_limit", "truncated", "PDF worker did not terminate"
        )
    if process.exitcode != 0:
        raise FilingExtractionError(
            "pdf_invalid", "source_error", "PDF worker exited abnormally"
        )
    if status == "error":
        detail_code, gap_code, message = payload
        raise FilingExtractionError(detail_code, gap_code, message)
    if status != "ok" or not isinstance(payload, tuple):
        raise FilingExtractionError(
            "pdf_invalid", "source_error", "PDF worker returned an invalid result"
        )
    return payload


def _normalize(value: str) -> str:
    normalized = unicodedata.normalize("NFKC", value)
    normalized = normalized.replace("−", "-").replace("–", "-").replace("—", "-")
    return "\n".join(" ".join(line.split()) for line in normalized.splitlines())


def _compact(value: str) -> str:
    return re.sub(r"\s+", "", _normalize(value))


def full_annual_report_year(title: str) -> int | None:
    match = _FULL_ANNUAL_TITLE.search(_normalize(title))
    return int(match.group(1)) if match is not None else None


def _candidate_pages(pages: Sequence[str], fiscal_year: int) -> list[int]:
    current = str(fiscal_year)
    prior = str(fiscal_year - 1)
    return [
        index
        for index, page in enumerate(pages)
        if "合并利润表" in page
        and "单位" in page
        and "营业收入" in page
        and current in page
        and prior in page
    ]


def _line_matches(field: str, line: str) -> str | None:
    for label in FIELD_LABELS[field]:
        if label not in line:
            continue
        if field == "revenue" and "营业总收入" in line:
            continue
        if field == "n_income":
            match = re.search(r"(?:^|[、:：\s])净利润(?:[\s(（]|$)", line)
            if match is None:
                continue
        return label
    return None


def _decimal_token(token: str) -> Decimal:
    normalized = token.replace(",", "")
    negative = normalized.startswith("(") and normalized.endswith(")")
    if negative:
        normalized = "-" + normalized[1:-1]
    try:
        value = Decimal(normalized)
    except InvalidOperation as exc:
        raise FilingExtractionError(
            "number_invalid", "source_error", "statement number is invalid"
        ) from exc
    if not value.is_finite():
        raise FilingExtractionError(
            "number_invalid", "source_error", "statement number is not finite"
        )
    return value


def _extract_field(field: str, lines: Sequence[str]) -> tuple[Decimal, str]:
    matches: list[tuple[int, str, str]] = []
    for index, line in enumerate(lines):
        label = _line_matches(field, line)
        if label is not None:
            matches.append((index, line, label))
    if len(matches) != 1:
        detail = "field_missing" if not matches else "field_ambiguous"
        gap = "unavailable" if not matches else "source_error"
        raise FilingExtractionError(detail, gap, f"{field} row is not unique")
    index, line, label = matches[0]
    value_text = line[line.index(label) + len(label) :]
    tokens = _NUMBER.findall(value_text)
    for continuation in lines[index + 1 : index + 3]:
        if len(tokens) >= 2:
            break
        continuation_has_label = any(
            _line_matches(candidate, continuation) is not None
            for candidate in FINANCIAL_FIELDS
        )
        if not continuation or continuation_has_label:
            break
        value_text = f"{value_text} {continuation}"
        tokens = _NUMBER.findall(value_text)
    if len(tokens) < 2:
        raise FilingExtractionError(
            "number_invalid", "source_error", f"{field} lacks two value columns"
        )
    if len(tokens) > 2:
        note = tokens[0]
        if (
            len(tokens) != 3
            or not note.isdigit()
            or not 0 < int(note) <= 200
        ):
            raise FilingExtractionError(
                "number_invalid",
                "source_error",
                f"{field} has ambiguous value columns",
            )
    return _decimal_token(tokens[-2]), label


def parse_income_statement_pages(
    pages: Sequence[str],
    *,
    code: str,
    issuer_name: str,
    fiscal_year: int,
) -> ExtractedIncomeStatement:
    """Extract the current-period values from one unique consolidated statement."""

    normalized_pages = tuple(_normalize(page) for page in pages)
    document = _compact("\n".join(normalized_pages))
    ticker = code.split(".", 1)[0]
    annual_titles = (
        f"{fiscal_year}年年度报告",
        f"{fiscal_year}年度报告",
    )
    if (
        ticker not in document
        or _compact(issuer_name) not in document
        or not any(title in document for title in annual_titles)
    ):
        raise FilingExtractionError(
            "report_identity_mismatch",
            "identity_mismatch",
            "report identity does not match the requested instrument",
        )

    candidates = _candidate_pages(normalized_pages, fiscal_year)
    if len(candidates) != 1:
        detail = "statement_missing" if not candidates else "statement_ambiguous"
        gap = "unavailable" if not candidates else "source_error"
        raise FilingExtractionError(detail, gap, "consolidated statement is not unique")

    start = candidates[0]
    selected = []
    for page in normalized_pages[start : start + 4]:
        boundaries = [
            page.index(heading) for heading in _STOP_HEADINGS if heading in page
        ]
        if boundaries:
            prefix = page[: min(boundaries)].strip()
            if prefix:
                selected.append(prefix)
            break
        selected.append(page)
    statement = "\n".join(selected)
    compact_statement = _compact(statement)
    if "单位:元" not in compact_statement:
        raise FilingExtractionError(
            "unit_missing_or_unsupported",
            "unit_unknown",
            "statement must explicitly use CNY yuan",
        )
    if "币种:人民币" in compact_statement:
        unit_text = "单位:元 币种:人民币"
    elif "人民币作为记账本位币" in document:
        unit_text = "单位:元; 人民币作为记账本位币"
    elif "记账本位币人民币元" in document:
        unit_text = "单位:元; 记账本位币:人民币元"
    else:
        raise FilingExtractionError(
            "unit_missing_or_unsupported",
            "unit_unknown",
            "report must explicitly declare CNY as the accounting currency",
        )

    lines = tuple(line for line in statement.splitlines() if line)
    values: dict[str, Decimal] = {}
    labels: dict[str, str] = {}
    for field in FINANCIAL_FIELDS:
        values[field], labels[field] = _extract_field(field, lines)

    return ExtractedIncomeStatement(
        fiscal_period=date(fiscal_year, 12, 31),
        page_start=start + 1,
        page_end=start + len(selected),
        unit_text=unit_text,
        values=values,
        labels=labels,
    )


def _observation_date(item: Observation, field: str) -> date:
    value = item.values.get(field)
    if not isinstance(value, str):
        raise FilingExtractionError(
            "report_version_ambiguous", "version_conflict", f"{field} is missing"
        )
    try:
        return date.fromisoformat(value)
    except ValueError as exc:
        raise FilingExtractionError(
            "report_version_ambiguous", "version_conflict", f"{field} is invalid"
        ) from exc


def _eligible_annual_year(item: Observation, *, code: str, cutoff_at: datetime) -> int | None:
    if item.instrument_code != code or item.dataset_type != "announcement_metadata":
        return None
    published = _observation_date(item, "published_date")
    if published > cutoff_at.date():
        return None
    return full_annual_report_year(str(item.values.get("title", "")))


def select_latest_annual_report(
    observations: Sequence[Observation],
    *,
    code: str,
    cutoff_at: datetime,
) -> tuple[Observation, int]:
    by_year: dict[int, list[Observation]] = {}
    for item in observations:
        year = _eligible_annual_year(item, code=code, cutoff_at=cutoff_at)
        if year is not None:
            by_year.setdefault(year, []).append(item)
    if not by_year:
        raise FilingExtractionError(
            "report_version_ambiguous",
            "version_conflict",
            "no eligible complete annual report is available at the cutoff",
        )
    year = max(by_year)
    candidates = by_year[year]
    if len(candidates) != 1:
        raise FilingExtractionError(
            "report_version_ambiguous",
            "version_conflict",
            "the latest annual report version is not unique",
        )
    return candidates[0], year


def _version_date(version: Mapping[str, object], field: str) -> date:
    value = version.get(field)
    if not isinstance(value, str):
        raise FilingExtractionError(
            "vendor_version_missing_or_ambiguous",
            "version_conflict",
            f"vendor {field} is missing",
        )
    try:
        return date.fromisoformat(value)
    except ValueError as exc:
        raise FilingExtractionError(
            "vendor_version_missing_or_ambiguous",
            "version_conflict",
            f"vendor {field} is invalid",
        ) from exc


def _vendor_values(item: Observation) -> dict[str, Decimal]:
    values: dict[str, Decimal] = {}
    for field in FINANCIAL_FIELDS:
        raw = item.values.get(field)
        if raw is None or item.value_units.get(field) != FIELD_UNITS[field]:
            raise FilingExtractionError(
                "vendor_version_missing_or_ambiguous",
                "version_conflict",
                f"vendor {field} or its unit is unavailable",
            )
        try:
            value = Decimal(str(raw))
        except (InvalidOperation, TypeError, ValueError) as exc:
            raise FilingExtractionError(
                "vendor_version_missing_or_ambiguous",
                "version_conflict",
                f"vendor {field} is invalid",
            ) from exc
        if not value.is_finite():
            raise FilingExtractionError(
                "vendor_version_missing_or_ambiguous",
                "version_conflict",
                f"vendor {field} is not finite",
            )
        values[field] = value
    return values


def select_tushare_income_version(
    observations: Sequence[Observation],
    *,
    code: str,
    fiscal_period: date,
    official_published_date: date,
    cutoff_at: datetime,
) -> tuple[Observation, int]:
    candidates = []
    for item in observations:
        version = item.report_version
        if (
            item.instrument_code != code
            or item.dataset_type != "income"
            or item.source_status != "ok"
            or item.evidence_class != "licensed_vendor_reported"
            or not isinstance(version, Mapping)
        ):
            continue
        if (
            version.get("end_date") != fiscal_period.isoformat()
            or version.get("report_type") != "1"
            or version.get("comp_type") != "1"
            or version.get("update_flag") != "1"
        ):
            continue
        ann_date = _version_date(version, "ann_date")
        f_ann_date = _version_date(version, "f_ann_date")
        if ann_date > cutoff_at.date() or f_ann_date > cutoff_at.date():
            continue
        _vendor_values(item)
        candidates.append((item, (f_ann_date - official_published_date).days))
    if len(candidates) != 1:
        raise FilingExtractionError(
            "vendor_version_missing_or_ambiguous",
            "version_conflict",
            "the matching vendor annual report version is not unique",
        )
    item, delta_days = candidates[0]
    if delta_days not in {0, 1}:
        raise FilingExtractionError(
            "publication_date_conflict",
            "version_conflict",
            "official and vendor publication dates do not match the approved rule",
        )
    return item, delta_days


def _coverage(
    *,
    code: str,
    cutoff_at: datetime,
    published_date: date | None,
    complete: bool,
    reason: str | None,
    file_count: int,
) -> CoverageProof:
    actual = published_date.isoformat() if published_date is not None else None
    return CoverageProof(
        requested_start=f"{cutoff_at.year - 6}-01-01",
        requested_end=cutoff_at.date().isoformat(),
        actual_start=actual,
        actual_end=actual,
        requested_code=code,
        returned_codes=(code,) if published_date is not None else (),
        row_count=1 if published_date is not None else 0,
        page_count=0,
        file_count=file_count,
        source_reported_total=1 if published_date is not None else None,
        configured_limits={
            "files": 1,
            "pdf_pages": PDF_MAX_PAGES,
            "text_bytes": PDF_MAX_TEXT_BYTES,
            "timeout_seconds": PDF_TIMEOUT_SECONDS,
        },
        complete=complete,
        reason=reason,
        truncated=reason == "truncated",
    )


def _failure_dataset(
    *,
    code: str,
    cutoff_at: datetime,
    error: FilingExtractionError,
    published_date: date | None = None,
) -> CapturedDataset:
    return CapturedDataset(
        dataset_id="official_filing_extraction",
        dataset_type="official_filing_extraction",
        critical=True,
        observations=(),
        coverage=_coverage(
            code=code,
            cutoff_at=cutoff_at,
            published_date=published_date,
            complete=False,
            reason=error.gap_code,
            file_count=0,
        ),
        gaps=(
            Gap(
                gap_id=f"official_filing_extraction.{error.detail_code}",
                dataset_type="official_filing_extraction",
                code=error.gap_code,
                critical=True,
                reason=str(error),
                recovery_step="resolve the exact official filing and vendor version",
            ),
        ),
    )


def build_official_filing_dataset(
    *,
    code: str,
    exchange: str,
    issuer_name: str,
    cutoff_at: datetime,
    announcements: CapturedDataset,
    downloaded_filings: CapturedDataset,
    income: CapturedDataset,
    cache_root: Path,
    page_reader: Callable[[Path], tuple[str, ...]] = read_pdf_pages,
) -> CapturedDataset:
    """Build one strict first-party extraction and vendor cross-check dataset."""

    published_date = None
    try:
        official, fiscal_year = select_latest_annual_report(
            announcements.observations, code=code, cutoff_at=cutoff_at
        )
        published_date = _observation_date(official, "published_date")
        if official.exchange != exchange or _compact(
            str(official.values.get("issuer_name", ""))
        ) != _compact(issuer_name):
            raise FilingExtractionError(
                "report_identity_mismatch",
                "identity_mismatch",
                "official metadata identity does not match the target",
            )
        downloaded = [
            item
            for item in downloaded_filings.observations
            if item.observation_id == official.observation_id
            and item.values.get("body_available") is True
        ]
        if len(downloaded) != 1:
            raise FilingExtractionError(
                "pdf_invalid", "unavailable", "validated official PDF is unavailable"
            )
        filing = downloaded[0]
        pdf_hash = filing.values.get("pdf_hash")
        pdf_size = filing.values.get("pdf_size")
        final_url = filing.values.get("final_url")
        if (
            not isinstance(pdf_hash, str)
            or not isinstance(pdf_size, int)
            or pdf_size <= 0
            or not isinstance(final_url, str)
        ):
            raise FilingExtractionError(
                "pdf_invalid", "source_error", "validated PDF provenance is incomplete"
            )
        pdf_path = Path(cache_root) / "pdfs" / f"{pdf_hash}.pdf"
        if not pdf_path.is_file() or hashlib.sha256(pdf_path.read_bytes()).hexdigest() != pdf_hash:
            raise FilingExtractionError(
                "pdf_invalid", "source_error", "validated PDF cache hash does not match"
            )
        statement = parse_income_statement_pages(
            page_reader(pdf_path),
            code=code,
            issuer_name=issuer_name,
            fiscal_year=fiscal_year,
        )
        vendor, delta_days = select_tushare_income_version(
            income.observations,
            code=code,
            fiscal_period=statement.fiscal_period,
            official_published_date=published_date,
            cutoff_at=cutoff_at,
        )
        vendor_values = _vendor_values(vendor)
        deltas = {
            field: statement.values[field] - vendor_values[field]
            for field in FINANCIAL_FIELDS
        }
        mismatched_fields = tuple(
            field for field in FINANCIAL_FIELDS if deltas[field] != 0
        )

        values: dict[str, object] = {
            "official_announcement_id": official.observation_id,
            "official_published_date": published_date.isoformat(),
            "official_published_precision": "date",
            "official_pdf_url": str(official.values["pdf_url"]),
            "official_final_url": final_url,
            "pdf_size_bytes": pdf_size,
            "fiscal_period": statement.fiscal_period.isoformat(),
            "publication_date_delta_days": delta_days,
            "freshness_days_at_cutoff": (cutoff_at.date() - published_date).days,
            "statement_page_start": statement.page_start,
            "statement_page_end": statement.page_end,
            "statement_unit_text": statement.unit_text,
            "matched_tushare_observation_id": vendor.observation_id,
            "cross_checked_fields": FINANCIAL_FIELDS,
            "cross_check_status": "mismatch" if mismatched_fields else "matched",
        }
        value_units: dict[str, str] = {}
        for field in FINANCIAL_FIELDS:
            values[f"official_{field}"] = statement.values[field]
            values[f"tushare_{field}"] = vendor_values[field]
            values[f"delta_{field}"] = deltas[field]
            values[f"label_{field}"] = statement.labels[field]
            for prefix in ("official", "tushare", "delta"):
                value_units[f"{prefix}_{field}"] = FIELD_UNITS[field]

        observation = Observation(
            observation_id=(
                f"official_filing_extraction.{code}."
                f"{statement.fiscal_period.isoformat()}"
            ),
            instrument_code=code,
            exchange=exchange,
            dataset_type="official_filing_extraction",
            effective_at=official.effective_at,
            retrieved_at=filing.retrieved_at,
            timezone="Asia/Shanghai",
            market_status="closed",
            provider=official.provider,
            source_url=final_url,
            endpoint="official_filing_pdf",
            source_kind="first_party_exchange",
            source_status="partial" if mismatched_fields else "ok",
            raw_hash=pdf_hash,
            currency="CNY",
            unit="mixed",
            value_units=value_units,
            adjustment_method=None,
            report_version=dict(vendor.report_version or {}),
            method_version="official-income-statement-v1",
            license_status="review_required",
            external_transmission_allowed=False,
            authorization_reference=None,
            known_gaps=("cross_check_mismatch",) if mismatched_fields else (),
            evidence_class="first_party_reported",
            values=values,
        )
        gap = Gap(
            gap_id="official_filing_extraction.cross_check_mismatch",
            dataset_type="official_filing_extraction",
            code="source_error",
            critical=True,
            reason="official and vendor financial values differ",
            recovery_step="resolve the official filing and vendor value conflict",
        )
        conflict = Conflict(
            conflict_id="official_filing_extraction.cross_check_mismatch",
            conflict_type="cross_check_mismatch",
            severity="critical",
            observation_ids=(observation.observation_id, vendor.observation_id),
            candidate_values=tuple(
                f"{field}:official={statement.values[field]}:vendor={vendor_values[field]}"
                for field in mismatched_fields
            ),
            attempted_resolution="exact Decimal comparison with zero tolerance",
            rationale="one or more official values differ from the vendor version",
            resolved=False,
        )
        return CapturedDataset(
            dataset_id="official_filing_extraction",
            dataset_type="official_filing_extraction",
            critical=True,
            observations=(observation,),
            coverage=_coverage(
                code=code,
                cutoff_at=cutoff_at,
                published_date=published_date,
                complete=not mismatched_fields,
                reason="source_error" if mismatched_fields else None,
                file_count=1,
            ),
            conflicts=(conflict,) if mismatched_fields else (),
            gaps=(gap,) if mismatched_fields else (),
        )
    except FilingExtractionError as error:
        return _failure_dataset(
            code=code,
            cutoff_at=cutoff_at,
            error=error,
            published_date=published_date,
        )
