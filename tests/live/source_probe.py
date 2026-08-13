"""Explicit, sanitized live acceptance for the production data path."""

from __future__ import annotations

import hashlib
import json
import os
import sys
from collections import Counter
from collections.abc import Mapping
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from tempfile import NamedTemporaryFile
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo


if os.environ.get("ASHARE_LIVE_TESTS") != "1":
    sys.stderr.write(
        "error: set ASHARE_LIVE_TESTS=1 for explicit local live acceptance\n"
    )
    raise SystemExit(2)


ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

import httpx  # noqa: E402

from ashare_ai_agent.announcement_events import EVENT_TYPES  # noqa: E402
from ashare_ai_agent.data_collection import DataCollector  # noqa: E402
from ashare_ai_agent.exchange_announcements import (  # noqa: E402
    AnnouncementRecord,
    ExchangeAnnouncementClient,
    parse_bse_jsonp,
)
from ashare_ai_agent.filing_extraction import FINANCIAL_FIELDS  # noqa: E402
from ashare_ai_agent.source_contract import SourceFailure  # noqa: E402
from ashare_ai_agent.tushare_client import TushareHttpClient  # noqa: E402


SHANGHAI = ZoneInfo("Asia/Shanghai")
EVIDENCE_DIR = ROOT / ".ashare-agent" / "live-evidence"


def _digest(values) -> str:
    material = "\n".join(sorted(str(value) for value in values))
    return hashlib.sha256(material.encode("utf-8")).hexdigest()


def _probe(
    provider: str,
    endpoint_host: str,
    *,
    status: str,
    content_type: str,
    row_count: int,
    coverage_complete: bool,
    response_hash: str,
    application_code: int = 0,
) -> dict[str, object]:
    return {
        "provider": provider,
        "endpoint_host": endpoint_host,
        "status": status,
        "content_type": content_type,
        "application_code": application_code,
        "row_count": row_count,
        "coverage_complete": coverage_complete,
        "response_hash": response_hash,
    }


def _failure(provider: str, host: str, code: str) -> dict[str, object]:
    return _probe(
        provider,
        host,
        status="failed",
        content_type="unavailable",
        application_code=-1,
        row_count=0,
        coverage_complete=False,
        response_hash=_digest((provider, code)),
    )


def _write_manifest(payload: dict[str, object]) -> None:
    EVIDENCE_DIR.mkdir(parents=True, exist_ok=True)
    name = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ.json")
    target = EVIDENCE_DIR / name
    temporary_path = None
    try:
        with NamedTemporaryFile(
            "w",
            encoding="utf-8",
            dir=EVIDENCE_DIR,
            prefix=f".{name}.",
            suffix=".tmp",
            delete=False,
        ) as temporary:
            temporary_path = Path(temporary.name)
            json.dump(
                payload,
                temporary,
                ensure_ascii=True,
                sort_keys=True,
                separators=(",", ":"),
            )
            temporary.write("\n")
        temporary_path.replace(target)
    finally:
        if temporary_path is not None:
            temporary_path.unlink(missing_ok=True)


def _tushare_probes() -> tuple[list[dict[str, object]], int]:
    probes = []
    exit_code = 0
    try:
        with TushareHttpClient() as client:
            datasets = client.source_check()
        for dataset in datasets:
            coverage = dataset.coverage
            complete = coverage.complete and not dataset.gaps
            probes.append(
                _probe(
                    f"tushare:{dataset.dataset_type}",
                    "api.tushare.pro",
                    status="passed" if complete else "failed",
                    content_type="application/json",
                    row_count=coverage.row_count,
                    coverage_complete=complete,
                    response_hash=_digest(
                        item.raw_hash for item in dataset.observations
                    ),
                )
            )
            if not complete:
                exit_code = max(exit_code, 3)
    except SourceFailure as error:
        probes.append(_failure("tushare", "api.tushare.pro", error.code))
        exit_code = max(exit_code, int(error.exit_code))
    return probes, exit_code


def _exchange_page(
    client,
    code: str,
    start: date,
    end: date,
    page: int,
    *,
    annual_only: bool = False,
):
    exchange = code[-2:]
    if exchange == "SH":
        return client.fetch_sse_page(
            code,
            start=start,
            end=end,
            page=page,
            annual_only=annual_only,
        )
    if exchange == "SZ":
        return client.fetch_szse_page(
            code,
            start=start,
            end=end,
            page=page,
            annual_only=annual_only,
        )
    return client.fetch_bse_page(
        code,
        start=start,
        end=end,
        page=page,
        annual_only=annual_only,
    )


def _exchange_probes(today: date) -> tuple[list[dict[str, object]], int]:
    probes = []
    exit_code = 0
    windows = {
        "ordinary": (today - timedelta(days=365), today),
        "annual": (date(today.year - 6, 1, 1), today),
    }
    instruments = (
        ("sse", "600519.SH", 1, "query.sse.com.cn"),
        ("szse", "000858.SZ", 1, "www.szse.cn"),
        ("bse", "920670.BJ", 0, "www.bse.cn"),
    )
    with ExchangeAnnouncementClient() as client:
        for provider, code, first_page_number, endpoint_host in instruments:
            failure_provider = provider
            failure_host = endpoint_host
            try:
                first_record = None
                for label, (start, end) in windows.items():
                    failure_provider = f"{provider}:{label}"
                    failure_host = endpoint_host
                    first = _exchange_page(
                        client,
                        code,
                        start,
                        end,
                        first_page_number,
                        annual_only=label == "annual",
                    )
                    if first.records and first_record is None:
                        first_record = first.records[0]
                    exclusive = True
                    if first.total_pages >= 2:
                        second = _exchange_page(
                            client,
                            code,
                            start,
                            end,
                            first_page_number + 1,
                            annual_only=label == "annual",
                        )
                        first_ids = {
                            item.announcement_id for item in first.records
                        }
                        second_ids = {
                            item.announcement_id for item in second.records
                        }
                        exclusive = first_ids.isdisjoint(second_ids)
                    complete = bool(first.records) and exclusive
                    probes.append(
                        _probe(
                            f"{provider}:{label}",
                            endpoint_host,
                            status="passed" if complete else "failed",
                            content_type="application/json",
                            row_count=len(first.records),
                            coverage_complete=complete,
                            response_hash=first.raw_hash,
                        )
                    )
                    if not complete:
                        exit_code = max(exit_code, 3)
                if first_record is not None:
                    failure_provider = f"{provider}:pdf"
                    failure_host = (
                        urlsplit(first_record.pdf_url).hostname or "unknown"
                    )
                    document = client.download_pdf(
                        first_record,
                        remaining_bytes=50 * 1024 * 1024,
                    )
                    valid_document = (
                        document.body.startswith(b"%PDF-")
                        and document.size_bytes == len(document.body)
                        and document.sha256
                        == hashlib.sha256(document.body).hexdigest()
                    )
                    probes.append(
                        _probe(
                            f"{provider}:pdf",
                            urlsplit(document.final_url).hostname or "unknown",
                            status="passed" if valid_document else "failed",
                            content_type=document.mime_type,
                            row_count=1,
                            coverage_complete=valid_document,
                            response_hash=document.sha256,
                        )
                    )
                    if not valid_document:
                        exit_code = max(exit_code, 3)
            except SourceFailure as error:
                probes.append(_failure(failure_provider, failure_host, error.code))
                exit_code = max(exit_code, int(error.exit_code))
    return probes, exit_code


def _official_filing_probe(
    snapshot: Mapping[str, object], code: str
) -> tuple[dict[str, object], int]:
    exchange = code.rsplit(".", 1)[-1]
    gaps = [
        item
        for item in snapshot.get("gaps", ())
        if isinstance(item, Mapping)
        and item.get("dataset_type") == "official_filing_extraction"
    ]
    try:
        observations = [
            item
            for item in snapshot["observations"]
            if isinstance(item, Mapping)
            and item.get("dataset_type") == "official_filing_extraction"
            and item.get("source_status") == "ok"
        ]
        if len(observations) != 1 or gaps:
            raise ValueError("official filing observation is not uniquely complete")
        item = observations[0]
        values = item["values"]
        version = item["report_version"]
        if not isinstance(values, Mapping) or not isinstance(version, Mapping):
            raise ValueError("official filing metadata is incomplete")
        checked_fields = list(values.get("cross_checked_fields", ()))
        source_host = urlsplit(str(item["source_url"])).hostname
        expected_hosts = {
            "SH": {"static.sse.com.cn", "star.sse.com.cn"},
            "SZ": {"disc.static.szse.cn"},
            "BJ": {"www.bse.cn"},
        }
        page_start = values.get("statement_page_start")
        page_end = values.get("statement_page_end")
        freshness = values.get("freshness_days_at_cutoff")
        pdf_size = values.get("pdf_size_bytes")
        required_strings = (
            item.get("retrieved_at"),
            item.get("provider"),
            item.get("raw_hash"),
            snapshot.get("cutoff_at"),
            values.get("fiscal_period"),
            values.get("official_published_date"),
            values.get("statement_unit_text"),
            version.get("ann_date"),
            version.get("f_ann_date"),
        )
        valid = (
            item.get("instrument_code") == code
            and item.get("exchange") == exchange
            and item.get("unit") == "mixed"
            and source_host in expected_hosts.get(exchange, set())
            and checked_fields == list(FINANCIAL_FIELDS)
            and values.get("cross_check_status") == "matched"
            and isinstance(page_start, int)
            and isinstance(page_end, int)
            and 1 <= page_start <= page_end
            and isinstance(freshness, int)
            and freshness >= 0
            and isinstance(pdf_size, int)
            and pdf_size > 0
            and all(isinstance(value, str) and value for value in required_strings)
            and len(str(item["raw_hash"])) == 64
        )
        if not valid:
            raise ValueError("official filing metadata failed validation")
        probe = _probe(
            f"official_filing_extraction:{code}",
            str(source_host),
            status="passed",
            content_type="application/pdf",
            row_count=len(checked_fields),
            coverage_complete=True,
            response_hash=str(item["raw_hash"]),
        )
        probe.update(
            {
                "instrument_code": code,
                "exchange": exchange,
                "fiscal_period": values["fiscal_period"],
                "official_published_date": values["official_published_date"],
                "vendor_ann_date": version["ann_date"],
                "vendor_f_ann_date": version["f_ann_date"],
                "publication_date_delta_days": values[
                    "publication_date_delta_days"
                ],
                "unit": item["unit"],
                "original_unit": values["statement_unit_text"],
                "pdf_size_bytes": pdf_size,
                "statement_page_window": [page_start, page_end],
                "checked_fields": checked_fields,
                "matched_status": values["cross_check_status"],
                "cutoff_at": snapshot["cutoff_at"],
                "retrieved_at": item["retrieved_at"],
                "freshness_days": freshness,
            }
        )
        return probe, 0
    except (KeyError, TypeError, ValueError):
        probe = _failure(
            f"official_filing_extraction:{code}",
            "local-production-path",
            "insufficient_data",
        )
        probe.update(
            {
                "instrument_code": code,
                "exchange": exchange,
                "cutoff_at": snapshot.get("cutoff_at"),
                "gap_codes": sorted(
                    {
                        str(item.get("code"))
                        for item in gaps
                        if item.get("code")
                    }
                ),
            }
        )
        return probe, 3


def _official_announcement_event_probe(
    snapshot: Mapping[str, object], code: str
) -> tuple[dict[str, object], int]:
    exchange = code.rsplit(".", 1)[-1]
    expected_hosts = {
        "SH": {"query.sse.com.cn"},
        "SZ": {"www.szse.cn"},
        "BJ": {"www.bse.cn"},
    }
    gaps = [
        item
        for item in snapshot.get("gaps", ())
        if isinstance(item, Mapping)
        and item.get("dataset_type") == "official_announcement_event"
    ]
    try:
        coverage = [
            item
            for item in snapshot["coverage"]
            if isinstance(item, Mapping)
            and item.get("dataset_id") == "official_announcement_events"
            and item.get("complete") is True
        ]
        observations = [
            item
            for item in snapshot["observations"]
            if isinstance(item, Mapping)
            and item.get("dataset_type") == "official_announcement_event"
            and item.get("source_status") == "ok"
        ]
        if len(coverage) != 1 or not observations or gaps:
            raise ValueError("official announcement event coverage is incomplete")
        counts: Counter[str] = Counter()
        hosts = set()
        dated_freshness = []
        hashes = []
        cutoff = str(snapshot["cutoff_at"])
        cutoff_date = datetime.fromisoformat(cutoff).date()
        for item in observations:
            values = item.get("values")
            if not isinstance(values, Mapping):
                raise ValueError("official announcement event values are missing")
            event_types = values.get("event_types")
            published_value = values.get("published_date")
            freshness = values.get("freshness_days_at_cutoff")
            host = urlsplit(str(item.get("source_url"))).hostname
            if (
                item.get("instrument_code") != code
                or item.get("exchange") != exchange
                or host not in expected_hosts.get(exchange, set())
                or values.get("classification_scope") != "title_metadata_only"
                or values.get("cutoff_at") != cutoff
                or not isinstance(event_types, (list, tuple))
                or not event_types
                or any(value not in EVENT_TYPES for value in event_types)
                or not isinstance(published_value, str)
                or not isinstance(freshness, int)
                or freshness < 0
                or not isinstance(item.get("raw_hash"), str)
                or len(str(item["raw_hash"])) != 64
            ):
                raise ValueError("official announcement event metadata is invalid")
            published = date.fromisoformat(published_value)
            if published > cutoff_date or (cutoff_date - published).days != freshness:
                raise ValueError("official announcement event freshness is invalid")
            counts.update(str(value) for value in event_types)
            hosts.add(str(host))
            dated_freshness.append((published, freshness))
            hashes.append(str(item["raw_hash"]))
        newest_date, newest_freshness = max(dated_freshness)
        probe = _probe(
            f"official_announcement_events:{code}",
            ",".join(sorted(hosts)),
            status="passed",
            content_type="application/json",
            row_count=len(observations),
            coverage_complete=True,
            response_hash=_digest(hashes),
        )
        probe.update(
            {
                "instrument_code": code,
                "exchange": exchange,
                "source_hosts": sorted(hosts),
                "event_type_counts": dict(sorted(counts.items())),
                "newest_publication_date": newest_date.isoformat(),
                "newest_freshness_days": newest_freshness,
                "cutoff_at": cutoff,
            }
        )
        return probe, 0
    except (KeyError, TypeError, ValueError):
        probe = _failure(
            f"official_announcement_events:{code}",
            "local-production-path",
            "insufficient_data",
        )
        probe.update(
            {
                "instrument_code": code,
                "exchange": exchange,
                "cutoff_at": snapshot.get("cutoff_at"),
                "gap_codes": sorted(
                    {
                        str(item.get("code"))
                        for item in gaps
                        if item.get("code")
                    }
                ),
            }
        )
        return probe, 3


def _collector_probes(today: date) -> tuple[list[dict[str, object]], int]:
    probes = []
    exit_code = 0
    instruments = ("603266.SH", "000858.SZ", "920670.BJ")
    with DataCollector() as collector:
        for code in instruments:
            try:
                result = collector.collect(code, today)
                snapshot = result.snapshot.snapshot
                complete = result.exit_code == 0
                collector_probe = _probe(
                    f"data_collector:{code}",
                    "local-production-path",
                    status="passed" if complete else "failed",
                    content_type="application/json",
                    row_count=len(snapshot["observations"]),
                    coverage_complete=complete,
                    response_hash=result.snapshot.snapshot_hash,
                    application_code=int(result.exit_code),
                )
                collector_probe["gap_codes"] = sorted(
                    {
                        str(item["gap_id"])
                        for item in snapshot.get("gaps", ())
                        if isinstance(item, Mapping) and item.get("gap_id")
                    }
                )
                probes.append(collector_probe)
                official, official_exit = _official_filing_probe(snapshot, code)
                probes.append(official)
                events, events_exit = _official_announcement_event_probe(
                    snapshot, code
                )
                probes.append(events)
                exit_code = max(
                    exit_code,
                    int(result.exit_code),
                    official_exit,
                    events_exit,
                )
            except SourceFailure as error:
                probes.append(
                    _failure(
                        f"data_collector:{code}",
                        "local-production-path",
                        error.code,
                    )
                )
                exit_code = max(exit_code, int(error.exit_code))
    return probes, exit_code


def _expect_source_failure(action) -> bool:
    try:
        action()
    except SourceFailure:
        return True
    return False


def _local_policy_controls() -> bool:
    def boundary_handler(request: httpx.Request) -> httpx.Response:
        if request.method != "GET" or "Referer" not in request.headers:
            return httpx.Response(403, headers={"content-type": "application/json"})
        return httpx.Response(200, headers={"content-type": "application/json"}, json={})

    with httpx.Client(transport=httpx.MockTransport(boundary_handler)) as local:
        wrong_method = local.post("https://policy.invalid/check").status_code == 403
        missing_referer = local.get("https://policy.invalid/check").status_code == 403

    wrong_callback = _expect_source_failure(
        lambda: parse_bse_jsonp(b"unexpected({\"result\":[]})")
    )

    def mime_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, headers={"content-type": "text/plain"}, text="{}")

    with ExchangeAnnouncementClient(
        transport=httpx.MockTransport(mime_handler), sleep=lambda _: None
    ) as client:
        wrong_mime = _expect_source_failure(
            lambda: client._request(
                "sse",
                "GET",
                "https://query.sse.com.cn/check",
                headers={"Referer": "https://www.sse.com.cn/"},
                expected_mime="application/json",
            )
        )

    def html_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, headers={"content-type": "text/html"}, text="<html></html>")

    record = AnnouncementRecord(
        announcement_id="local-control",
        instrument_code="600519.SH",
        issuer_name="Local Control",
        title="Local Control",
        published_date=date(2026, 1, 1),
        category="control",
        pdf_url="https://static.sse.com.cn/control.pdf",
        exchange="SH",
        old_codes=(),
    )
    with ExchangeAnnouncementClient(
        transport=httpx.MockTransport(html_handler), sleep=lambda _: None
    ) as client:
        html_confusion = _expect_source_failure(
            lambda: client.download_pdf(record, remaining_bytes=1024)
        )

    def seed_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200, headers={"content-type": "application/json"}, json={}
        )

    with ExchangeAnnouncementClient(
        transport=httpx.MockTransport(seed_handler), sleep=lambda _: None
    ) as client:
        failed_seed = _expect_source_failure(
            lambda: client.fetch_bse_page(
                "920670.BJ",
                start=date(2026, 1, 1),
                end=date(2026, 1, 2),
                page=0,
            )
        )
    return all(
        (
            wrong_method,
            missing_referer,
            wrong_callback,
            wrong_mime,
            html_confusion,
            failed_seed,
        )
    )


def main() -> int:
    observed = datetime.now(SHANGHAI)
    probes: list[dict[str, object]] = []
    exit_code = 0

    try:
        tushare, tushare_exit = _tushare_probes()
        probes.extend(tushare)
        exit_code = max(exit_code, tushare_exit)

        exchanges, exchange_exit = _exchange_probes(observed.date())
        probes.extend(exchanges)
        exit_code = max(exit_code, exchange_exit)

        collector, collector_exit = _collector_probes(observed.date())
        probes.extend(collector)
        exit_code = max(exit_code, collector_exit)

        controls_passed = _local_policy_controls()
        probes.append(
            _probe(
                "local_policy_controls",
                "mock.invalid",
                status="passed" if controls_passed else "failed",
                content_type="application/json",
                row_count=6,
                coverage_complete=controls_passed,
                response_hash=_digest(("local-policy-v1", controls_passed)),
            )
        )
        if not controls_passed:
            exit_code = max(exit_code, 3)
    except Exception as error:
        probes.append(
            _failure("live_probe", "local-production-path", type(error).__name__)
        )
        exit_code = 4

    manifest = {
        "schema_version": "1.0",
        "observed_at": observed.isoformat(),
        "timezone": "Asia/Shanghai",
        "secret_material_included": False,
        "probes": probes,
    }
    _write_manifest(manifest)
    if exit_code:
        sys.stderr.write(
            "error: live source acceptance failed; inspect the sanitized manifest\n"
        )
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
