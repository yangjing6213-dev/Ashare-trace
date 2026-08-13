"""Bounded first-party exchange announcement collection."""

from __future__ import annotations

import hashlib
import json
import math
import re
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime, time as wall_time
from typing import Any
from urllib.parse import urljoin
from zoneinfo import ZoneInfo

import httpx
import html5lib

from ashare_ai_agent.market_data import resolve_instrument
from ashare_ai_agent.source_contract import (
    CapturedDataset,
    CoverageProof,
    Gap,
    Observation,
    SourceFailure,
)


RETRYABLE_STATUS = {429, 500, 502, 503, 504}
REDIRECT_STATUS = {301, 302, 303, 307, 308}
RETRY_DELAYS = (0.5, 1.0)
JSON_LIMIT = 8 * 1024 * 1024
MAX_PAGES = 50
MAX_RECORDS = 1000
MAX_PDF_BYTES = 50 * 1024 * 1024

_SSE_URL = "https://query.sse.com.cn/security/stock/queryCompanyStatementNew.do"
_SSE_ANNUAL_URL = "https://query.sse.com.cn/security/stock/queryCompanyBulletin.do"
_SSE_PDF_HOST = "static.sse.com.cn"
_SSE_PDF_FALLBACK_HOST = "star.sse.com.cn"
_SSE_PDF_HOSTS = frozenset({_SSE_PDF_HOST, _SSE_PDF_FALLBACK_HOST})
_SZSE_URL = "https://www.szse.cn/api/disc/announcement/annList"
_SZSE_PDF_HOST = "disc.static.szse.cn"
_SZSE_PAGE_SIZE = 50
_BSE_SEED_URL = "https://www.bse.cn/disclosure/announcement.html"
_BSE_URL = "https://www.bse.cn/disclosureInfoController/companyAnnouncement.do"
_BSE_CODE_MAPPING_URL = "https://www.bse.cn/service/code_mapping.html"
_BSE_PDF_HOST = "www.bse.cn"
_SHANGHAI = ZoneInfo("Asia/Shanghai")
BSE_CALLBACK = "jQuery331_ashare_agent"
BSE_JSONP = re.compile(
    rb"\AjQuery331_ashare_agent\("
    rb"(?P<payload>(?:\{[\s\S]*\}|\[[\s\S]*\]))"
    rb"\);?\s*\Z"
)


@dataclass(frozen=True, slots=True)
class AnnouncementRecord:
    announcement_id: str
    instrument_code: str
    issuer_name: str | None
    title: str
    published_date: date
    category: str
    pdf_url: str
    exchange: str
    old_codes: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class AnnouncementPage:
    page_number: int
    page_size: int
    total_pages: int
    total_records: int
    records: tuple[AnnouncementRecord, ...]
    raw_hash: str


@dataclass(frozen=True, slots=True)
class PdfDocument:
    announcement_id: str
    final_url: str
    mime_type: str
    size_bytes: int
    sha256: str
    body: bytes


def _failure(source: str, code: str, *, transport: bool = False) -> SourceFailure:
    return SourceFailure(source, code, transport_failure=transport)


class _SseCookieChallenge(SourceFailure):
    pass


def _unique_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate JSON key")
        result[key] = value
    return result


def _integer(value: object, *, minimum: int = 0) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < minimum:
        raise ValueError("invalid integer")
    return value


def _text_value(values: dict[str, object], *keys: str) -> str:
    for key in keys:
        value = values.get(key)
        if value not in (None, ""):
            text = str(value).strip()
            if text:
                return text
    return ""


def parse_bse_jsonp(body: bytes) -> dict[str, object]:
    match = BSE_JSONP.fullmatch(body)
    if match is None:
        raise _failure("bse", "source_error")
    try:
        payload = json.loads(match.group("payload"), object_pairs_hook=_unique_object)
    except (UnicodeDecodeError, json.JSONDecodeError, ValueError) as exc:
        raise _failure("bse", "source_error") from exc
    if isinstance(payload, list):
        if len(payload) != 1 or not isinstance(payload[0], dict):
            raise _failure("bse", "source_error")
        payload = payload[0]
    if not isinstance(payload, dict):
        raise _failure("bse", "source_error")
    return payload


def _captured_announcements(
    *,
    source: str,
    provider: str,
    source_url: str,
    code: str,
    start: date,
    end: date,
    pages: list[AnnouncementPage],
    records: list[AnnouncementRecord],
    record_hashes: dict[str, str],
    total_records: int,
    truncated: bool,
    retrieved_at: datetime,
) -> CapturedDataset:
    observations = tuple(
        Observation(
            observation_id=record.announcement_id,
            instrument_code=record.instrument_code,
            exchange=record.exchange,
            dataset_type="announcement_metadata",
            effective_at=datetime.combine(
                record.published_date, wall_time(0), tzinfo=_SHANGHAI
            ).isoformat(),
            retrieved_at=retrieved_at.isoformat(),
            timezone="Asia/Shanghai",
            market_status="closed",
            provider=provider,
            source_url=source_url,
            endpoint=f"{source}_announcements",
            source_kind="first_party_exchange",
            source_status="ok",
            raw_hash=record_hashes[record.announcement_id],
            currency=None,
            unit="document_metadata",
            value_units={},
            adjustment_method=None,
            report_version=None,
            method_version=f"{source}-announcements-v1",
            license_status="review_required",
            external_transmission_allowed=False,
            authorization_reference=None,
            known_gaps=(),
            evidence_class="first_party_reported",
            values={
                **(
                    {"issuer_name": record.issuer_name}
                    if record.issuer_name is not None
                    else {}
                ),
                "title": record.title,
                "published_date": record.published_date.isoformat(),
                "category": record.category,
                "pdf_url": record.pdf_url,
                "body_available": False,
                "old_codes": record.old_codes,
            },
        )
        for record in sorted(records, key=lambda item: item.announcement_id)
    )
    actual_dates = [record.published_date for record in records]
    gap = Gap(
        gap_id=f"{source}.{code}.truncated",
        dataset_type="announcement_metadata",
        code="truncated",
        critical=True,
        reason="announcement pagination was incomplete or inconsistent",
        recovery_step="retry the bounded first-party metadata query",
    )
    return CapturedDataset(
        dataset_id=f"{source}.announcements.{code}",
        dataset_type="announcement_metadata",
        critical=True,
        observations=observations,
        coverage=CoverageProof(
            requested_start=start.isoformat(),
            requested_end=end.isoformat(),
            actual_start=min(actual_dates).isoformat() if actual_dates else None,
            actual_end=max(actual_dates).isoformat() if actual_dates else None,
            requested_code=code,
            returned_codes=(code,),
            row_count=len(records),
            page_count=len(pages),
            file_count=0,
            source_reported_total=total_records,
            configured_limits={"pages": MAX_PAGES, "records": MAX_RECORDS},
            complete=not truncated,
            reason=None if not truncated else "truncated",
            truncated=truncated,
        ),
        gaps=(gap,) if truncated else (),
    )


class ExchangeAnnouncementClient:
    def __init__(
        self,
        *,
        transport: httpx.BaseTransport | None = None,
        now: Callable[[], datetime] | None = None,
        monotonic: Callable[[], float] | None = None,
        sleep: Callable[[float], None] | None = None,
    ):
        self._client = httpx.Client(
            timeout=httpx.Timeout(20.0, connect=5.0, write=5.0, pool=5.0),
            follow_redirects=False,
            trust_env=False,
            transport=transport,
            headers={"User-Agent": "ashare-ai-agent/0.1"},
        )
        self._now = now or (lambda: datetime.now(_SHANGHAI))
        self._monotonic = monotonic or time.monotonic
        self._sleep = sleep or time.sleep
        self._last_request: dict[str, float] = {}
        self._locks: dict[str, threading.Lock] = {}
        self._bse_seeded = False
        self._bse_code_mapping: dict[str, str] | None = None
        self._bse_mapping_hash: str | None = None

    def __enter__(self) -> ExchangeAnnouncementClient:
        return self

    def __exit__(self, exc_type, exc, traceback) -> None:
        self.close()

    def close(self) -> None:
        self._client.close()

    def _retrieved_at(self) -> datetime:
        value = self._now()
        if not isinstance(value, datetime) or value.tzinfo is None:
            raise _failure("exchange", "source_error")
        return value.astimezone(_SHANGHAI)

    def _pace(self, host: str) -> None:
        current = self._monotonic()
        previous = self._last_request.get(host)
        if previous is not None and current - previous < 1.0:
            self._sleep(1.0 - (current - previous))
            current = self._monotonic()
        self._last_request[host] = current

    def _request(
        self,
        source: str,
        method: str,
        url: str,
        *,
        headers: dict[str, str] | None = None,
        params: dict[str, object] | None = None,
        json_body: dict[str, object] | None = None,
        form: dict[str, object] | None = None,
        expected_mime: str | tuple[str, ...],
        size_limit: int = JSON_LIMIT,
        same_host_redirects: int = 0,
    ) -> tuple[bytes, httpx.URL]:
        request_url = httpx.URL(url)
        host = request_url.host
        if host is None:
            raise _failure(source, "source_error", transport=True)
        lock = self._locks.setdefault(host, threading.Lock())
        for redirect_count in range(same_host_redirects + 1):
            redirected = False
            for attempt in range(3):
                if not lock.acquire(blocking=False):
                    raise _failure(source, "rate_limited", transport=True)
                retry_delay = None
                try:
                    self._pace(host)
                    with self._client.stream(
                        method,
                        request_url,
                        headers=headers,
                        params=params,
                        json=json_body,
                        data=form,
                    ) as response:
                        status = response.status_code
                        if status == 403:
                            raise _failure(source, "permission_denied")
                        if status in REDIRECT_STATUS:
                            location = response.headers.get("location")
                            if (
                                method != "GET"
                                or redirect_count >= same_host_redirects
                                or not location
                            ):
                                raise _failure(source, "source_error", transport=True)
                            try:
                                next_url = response.url.join(location)
                            except httpx.InvalidURL as exc:
                                raise _failure(
                                    source, "source_error", transport=True
                                ) from exc
                            if (
                                next_url.scheme != "https"
                                or next_url.host != host
                                or next_url.port != request_url.port
                            ):
                                raise _failure(source, "source_error", transport=True)
                            request_url = next_url
                            redirected = True
                        elif status in RETRYABLE_STATUS:
                            if attempt == 2:
                                code = (
                                    "rate_limited" if status == 429 else "unavailable"
                                )
                                raise _failure(source, code, transport=True)
                            retry_after = response.headers.get("retry-after")
                            if retry_after is not None:
                                try:
                                    retry_delay = min(
                                        30.0, max(0.0, float(retry_after))
                                    )
                                except ValueError:
                                    retry_delay = RETRY_DELAYS[attempt]
                            else:
                                retry_delay = RETRY_DELAYS[attempt]
                        elif status != 200:
                            raise _failure(source, "unavailable", transport=True)
                        else:
                            mime = response.headers.get("content-type", "").split(
                                ";", 1
                            )[0]
                            accepted_mimes = (
                                (expected_mime,)
                                if isinstance(expected_mime, str)
                                else expected_mime
                            )
                            if mime.casefold() not in {
                                item.casefold() for item in accepted_mimes
                            }:
                                set_cookie = response.headers.get(
                                    "set-cookie", ""
                                ).casefold()
                                challenge_cookie_seen = any(
                                    cookie.name.casefold()
                                    in {"acw_tc", "cdn_sec_tc"}
                                    for cookie in self._client.cookies.jar
                                )
                                if (
                                    source == "sse"
                                    and request_url.host in _SSE_PDF_HOSTS
                                    and mime.casefold() == "text/html"
                                    and (
                                        "acw_tc=" in set_cookie
                                        or "cdn_sec_tc=" in set_cookie
                                        or challenge_cookie_seen
                                    )
                                ):
                                    raise _SseCookieChallenge(
                                        source,
                                        "permission_denied",
                                        transport_failure=False,
                                    )
                                raise _failure(source, "source_error")
                            declared = response.headers.get("content-length")
                            if declared is not None:
                                try:
                                    if int(declared) > size_limit:
                                        raise _failure(source, "truncated")
                                except ValueError as exc:
                                    raise _failure(source, "source_error") from exc
                            body = bytearray()
                            for chunk in response.iter_bytes():
                                if len(body) + len(chunk) > size_limit:
                                    raise _failure(source, "truncated")
                                body.extend(chunk)
                            return bytes(body), response.url
                except SourceFailure:
                    raise
                except httpx.TimeoutException as exc:
                    raise _failure(source, "unavailable", transport=True) from exc
                except httpx.HTTPError as exc:
                    raise _failure(source, "unavailable", transport=True) from exc
                finally:
                    lock.release()
                if redirected:
                    break
                if retry_delay is not None:
                    self._sleep(retry_delay)
            if not redirected:
                break
        raise _failure(source, "unavailable", transport=True)

    @staticmethod
    def _json(source: str, body: bytes) -> dict[str, object]:
        try:
            payload = json.loads(body, object_pairs_hook=_unique_object)
        except (UnicodeDecodeError, json.JSONDecodeError, ValueError) as exc:
            raise _failure(source, "source_error") from exc
        if not isinstance(payload, dict):
            raise _failure(source, "source_error")
        return payload

    def fetch_sse_page(
        self,
        code: str,
        *,
        start: date,
        end: date,
        page: int,
        annual_only: bool = False,
    ) -> AnnouncementPage:
        instrument = resolve_instrument(code)
        if instrument.exchange != "SH":
            raise _failure("sse", "identity_mismatch")
        if start > end or not 1 <= page <= MAX_PAGES:
            raise ValueError("invalid SSE date range or page")
        page_size = 25 if annual_only else 100
        url = _SSE_ANNUAL_URL if annual_only else _SSE_URL
        params = {
            "isPagination": "true",
            "productId": instrument.ticker,
            "keyWord": "",
            "isNew": 1,
            "reportType2": "DQBG" if annual_only else "",
            "reportType": "YEARLY" if annual_only else "",
            "beginDate": start.isoformat(),
            "endDate": end.isoformat(),
            "pageHelp.pageSize": page_size,
            "pageHelp.pageCount": 50,
            "pageHelp.pageNo": page,
            "pageHelp.beginPage": page,
            "pageHelp.cacheSize": 1,
            "pageHelp.endPage": page + 4,
        }
        if annual_only:
            params["securityType"] = "0101,120100,020100,020200,120200"
        body, final_url = self._request(
            "sse",
            "GET",
            url,
            headers={"Referer": "https://www.sse.com.cn/"},
            params=params,
            expected_mime="application/json",
        )
        if final_url.host != "query.sse.com.cn":
            raise _failure("sse", "source_error", transport=True)
        payload = self._json("sse", body)
        page_help = payload.get("pageHelp")
        records_payload = payload.get("result")
        if (
            "success" in payload
            and payload.get("success") is not True
            or not isinstance(page_help, dict)
        ):
            raise _failure("sse", "source_error")
        if not isinstance(records_payload, list):
            raise _failure("sse", "source_error")
        try:
            page_number = _integer(page_help.get("pageNo"), minimum=1)
            source_page_count = _integer(page_help.get("pageCount"))
            total_records = _integer(page_help.get("total"))
        except ValueError as exc:
            raise _failure("sse", "source_error") from exc
        if total_records:
            if source_page_count < 1:
                raise _failure("sse", "source_error")
            total_pages = source_page_count
        else:
            if source_page_count not in (0, 1):
                raise _failure("sse", "source_error")
            total_pages = 1
        if page_number != page or page > total_pages:
            raise _failure("sse", "source_error")
        if total_records and not records_payload:
            raise _failure("sse", "source_error")
        if not total_records and records_payload:
            raise _failure("sse", "source_error")
        records = []
        for raw in records_payload:
            if not isinstance(raw, dict):
                raise _failure("sse", "source_error")
            try:
                current_code = _text_value(raw, "SECURITY_CODE", "security_Code")
                if current_code != instrument.ticker:
                    raise _failure("sse", "identity_mismatch")
                published = date.fromisoformat(
                    _text_value(raw, "SSEDATE", "SSEDate")
                )
                pdf_url = urljoin(
                    "https://static.sse.com.cn/",
                    _text_value(raw, "PDF_URL", "URL"),
                )
                if httpx.URL(pdf_url).host != _SSE_PDF_HOST:
                    raise _failure("sse", "source_error")
                announcement_id = _text_value(raw, "BULLETIN_ID")
                if not announcement_id:
                    announcement_id = "sse-" + hashlib.sha256(
                        pdf_url.encode("utf-8")
                    ).hexdigest()
                issuer_name = _text_value(
                    raw, "SECURITY_NAME", "security_Name", "companyAbbr"
                ) or None
                values = (
                    announcement_id,
                    current_code,
                    _text_value(raw, "TITLE", "title"),
                    _text_value(
                        raw, "BULLETIN_TYPE", "bulletin_Type", "bulletinType"
                    )
                    or "listed_company_announcement",
                )
            except (KeyError, TypeError, ValueError) as exc:
                raise _failure("sse", "source_error") from exc
            if not all(values) or not start <= published <= end:
                raise _failure("sse", "source_error")
            records.append(
                AnnouncementRecord(
                    announcement_id=values[0],
                    instrument_code=code,
                    issuer_name=issuer_name,
                    title=values[2],
                    published_date=published,
                    category=values[3],
                    pdf_url=pdf_url,
                    exchange="SH",
                )
            )
        if len({record.announcement_id for record in records}) != len(records):
            raise _failure("sse", "source_error")
        return AnnouncementPage(
            page_number=page_number,
            page_size=page_size,
            total_pages=total_pages,
            total_records=total_records,
            records=tuple(records),
            raw_hash=hashlib.sha256(body).hexdigest(),
        )

    def collect_sse(
        self,
        code: str,
        *,
        start: date,
        end: date,
        annual_only: bool = False,
    ) -> CapturedDataset:
        pages = []
        records: list[AnnouncementRecord] = []
        record_hashes: dict[str, str] = {}
        fingerprints: set[str] = set()
        truncated = False
        first = self.fetch_sse_page(
            code, start=start, end=end, page=1, annual_only=annual_only
        )
        total_pages = first.total_pages
        total_records = first.total_records
        if total_pages > MAX_PAGES or total_records > MAX_RECORDS:
            truncated = True
        for page_number in range(1, min(total_pages, MAX_PAGES) + 1):
            current = (
                first
                if page_number == 1
                else self.fetch_sse_page(
                    code,
                    start=start,
                    end=end,
                    page=page_number,
                    annual_only=annual_only,
                )
            )
            pages.append(current)
            if (
                current.page_number != page_number
                or current.total_pages != total_pages
                or current.total_records != total_records
            ):
                truncated = True
                break
            fingerprint = hashlib.sha256(
                "\n".join(sorted(record.announcement_id for record in current.records)).encode()
            ).hexdigest()
            if fingerprint in fingerprints:
                truncated = True
                break
            fingerprints.add(fingerprint)
            for record in current.records:
                if record.announcement_id in record_hashes:
                    truncated = True
                    break
                record_hashes[record.announcement_id] = current.raw_hash
                records.append(record)
            if truncated:
                break
        if len(records) != total_records:
            truncated = True
        return _captured_announcements(
            source="sse",
            provider="Shanghai Stock Exchange",
            source_url=_SSE_ANNUAL_URL if annual_only else _SSE_URL,
            code=code,
            start=start,
            end=end,
            pages=pages,
            records=records,
            record_hashes=record_hashes,
            total_records=total_records,
            truncated=truncated,
            retrieved_at=self._retrieved_at(),
        )

    def fetch_szse_page(
        self,
        code: str,
        *,
        start: date,
        end: date,
        page: int,
        annual_only: bool = False,
    ) -> AnnouncementPage:
        instrument = resolve_instrument(code)
        if instrument.exchange != "SZ":
            raise _failure("szse", "identity_mismatch")
        if start > end or not 1 <= page <= MAX_PAGES:
            raise ValueError("invalid SZSE date range or page")
        request_body = {
            "seDate": [start.isoformat(), end.isoformat()],
            "stock": [instrument.ticker],
            "channelCode": ["listedNotice_disc"],
            "pageSize": _SZSE_PAGE_SIZE,
            "pageNum": page,
        }
        if annual_only:
            request_body["bigCategoryId"] = ["010301"]
        body, final_url = self._request(
            "szse",
            "POST",
            _SZSE_URL,
            headers={"Referer": "https://www.szse.cn/"},
            json_body=request_body,
            expected_mime="application/json",
        )
        if final_url.host != "www.szse.cn":
            raise _failure("szse", "source_error", transport=True)
        payload = self._json("szse", body)
        records_payload = payload.get("data")
        try:
            total_records = _integer(payload.get("announceCount"))
        except ValueError as exc:
            raise _failure("szse", "source_error") from exc
        if not isinstance(records_payload, list):
            raise _failure("szse", "source_error")
        total_pages = max(1, math.ceil(total_records / _SZSE_PAGE_SIZE))
        if page > total_pages:
            raise _failure("szse", "source_error")
        if total_records and not records_payload:
            raise _failure("szse", "source_error")
        if not total_records and records_payload:
            raise _failure("szse", "source_error")
        records = []
        for raw in records_payload:
            if not isinstance(raw, dict):
                raise _failure("szse", "source_error")
            try:
                codes = raw["secCode"]
                names = raw["secName"]
                if not isinstance(codes, list) or instrument.ticker not in codes:
                    raise _failure("szse", "identity_mismatch")
                if not isinstance(names, list) or not names:
                    raise _failure("szse", "source_error")
                index = codes.index(instrument.ticker)
                issuer_name = str(names[index if index < len(names) else 0]).strip()
                published = datetime.strptime(
                    str(raw["publishTime"]), "%Y-%m-%d %H:%M:%S"
                ).date()
                pdf_url = urljoin(
                    "https://disc.static.szse.cn/", str(raw["attachPath"])
                )
                if httpx.URL(pdf_url).host != _SZSE_PDF_HOST:
                    raise _failure("szse", "source_error")
                values = (
                    str(raw["id"]),
                    issuer_name,
                    str(raw["title"]).strip(),
                    _text_value(
                        raw,
                        "catalogName",
                        "bigCategoryId",
                        "smallCategoryId",
                        "channelCode",
                    )
                    or "listedNotice_disc",
                )
            except (KeyError, TypeError, ValueError) as exc:
                raise _failure("szse", "source_error") from exc
            if not all(values) or not start <= published <= end:
                raise _failure("szse", "source_error")
            records.append(
                AnnouncementRecord(
                    announcement_id=values[0],
                    instrument_code=code,
                    issuer_name=values[1],
                    title=values[2],
                    published_date=published,
                    category=values[3],
                    pdf_url=pdf_url,
                    exchange="SZ",
                )
            )
        if len(records) > _SZSE_PAGE_SIZE or len(
            {item.announcement_id for item in records}
        ) != len(records):
            raise _failure("szse", "source_error")
        return AnnouncementPage(
            page_number=page,
            page_size=_SZSE_PAGE_SIZE,
            total_pages=total_pages,
            total_records=total_records,
            records=tuple(records),
            raw_hash=hashlib.sha256(body).hexdigest(),
        )

    def collect_szse(
        self,
        code: str,
        *,
        start: date,
        end: date,
        annual_only: bool = False,
    ) -> CapturedDataset:
        first = self.fetch_szse_page(
            code, start=start, end=end, page=1, annual_only=annual_only
        )
        pages = []
        records: list[AnnouncementRecord] = []
        record_hashes: dict[str, str] = {}
        truncated = first.total_pages > MAX_PAGES or first.total_records > MAX_RECORDS
        for page_number in range(1, min(first.total_pages, MAX_PAGES) + 1):
            current = (
                first
                if page_number == 1
                else self.fetch_szse_page(
                    code,
                    start=start,
                    end=end,
                    page=page_number,
                    annual_only=annual_only,
                )
            )
            pages.append(current)
            if (
                current.total_pages != first.total_pages
                or current.total_records != first.total_records
            ):
                truncated = True
                break
            for record in current.records:
                if record.announcement_id in record_hashes:
                    truncated = True
                    break
                record_hashes[record.announcement_id] = current.raw_hash
                records.append(record)
            if truncated:
                break
        if len(records) != first.total_records:
            truncated = True
        return _captured_announcements(
            source="szse",
            provider="Shenzhen Stock Exchange",
            source_url=_SZSE_URL,
            code=code,
            start=start,
            end=end,
            pages=pages,
            records=records,
            record_hashes=record_hashes,
            total_records=first.total_records,
            truncated=truncated,
            retrieved_at=self._retrieved_at(),
        )

    def _seed_bse_session(self) -> None:
        if self._bse_seeded:
            return
        _, final_url = self._request(
            "bse",
            "GET",
            _BSE_SEED_URL,
            headers={"Referer": "https://www.bse.cn/"},
            expected_mime="text/html",
            same_host_redirects=2,
        )
        if final_url.host != _BSE_PDF_HOST:
            raise _failure("bse", "permission_denied")
        self._bse_seeded = True

    def _load_bse_code_mapping(self) -> dict[str, str]:
        if self._bse_code_mapping is not None:
            return self._bse_code_mapping
        body, final_url = self._request(
            "bse",
            "GET",
            _BSE_CODE_MAPPING_URL,
            headers={"Referer": _BSE_SEED_URL},
            expected_mime="text/html",
            same_host_redirects=2,
        )
        if final_url.host != _BSE_PDF_HOST:
            raise _failure("bse", "source_error", transport=True)
        try:
            document = html5lib.parse(body, namespaceHTMLElements=False)
        except Exception as exc:
            raise _failure("bse", "source_error") from exc
        mapping: dict[str, str] = {}
        for row in document.iter("tr"):
            cells = [
                "".join(cell.itertext()).strip()
                for cell in row
                if cell.tag == "td"
            ]
            if len(cells) < 5:
                continue
            old_code, new_code = cells[-2:]
            if not re.fullmatch(r"\d{6}", old_code) or not re.fullmatch(
                r"920\d{3}", new_code
            ):
                continue
            if old_code in mapping and mapping[old_code] != new_code:
                raise _failure("bse", "source_error")
            mapping[old_code] = new_code
        if not mapping:
            raise _failure("bse", "source_error")
        self._bse_code_mapping = mapping
        self._bse_mapping_hash = hashlib.sha256(body).hexdigest()
        return mapping

    def fetch_bse_page(
        self,
        code: str,
        *,
        start: date,
        end: date,
        page: int,
        annual_only: bool = False,
    ) -> AnnouncementPage:
        instrument = resolve_instrument(code)
        if instrument.exchange != "BJ":
            raise _failure("bse", "identity_mismatch")
        if start > end or not 0 <= page < MAX_PAGES:
            raise ValueError("invalid BSE date range or page")
        self._seed_bse_session()
        body, final_url = self._request(
            "bse",
            "POST",
            _BSE_URL,
            headers={
                "Referer": _BSE_SEED_URL,
                "X-Requested-With": "XMLHttpRequest",
                "Accept": (
                    "text/javascript, application/javascript, "
                    "application/ecmascript, application/x-ecmascript, "
                    "*/*; q=0.01"
                ),
            },
            params={"callback": BSE_CALLBACK},
            form={
                "disclosureType[]": "5",
                "disclosureSubtype[]": "9503-1001" if annual_only else "",
                "companyCd": instrument.ticker,
                "isNewThree": "1",
                "startTime": start.isoformat(),
                "endTime": end.isoformat(),
                "page": page,
                "keyword": "",
                "xxfcbj[]": "2",
                "needFields[]": (
                    "companyCd",
                    "companyName",
                    "disclosureTitle",
                    "disclosurePostTitle",
                    "destFilePath",
                    "publishDate",
                    "xxfcbj",
                    "fileExt",
                    "xxzrlx",
                ),
                "sortfield": "xxssdq",
                "sorttype": "asc",
            },
            expected_mime=("application/javascript", "text/html"),
        )
        if final_url.host != "www.bse.cn":
            raise _failure("bse", "source_error", transport=True)
        payload = parse_bse_jsonp(body)
        page_payload = payload.get("listInfo", payload)
        if not isinstance(page_payload, dict):
            raise _failure("bse", "source_error")
        records_payload = page_payload.get("content")
        try:
            page_number = _integer(page_payload.get("number"))
            page_size = _integer(page_payload.get("size"), minimum=1)
            total_records = _integer(page_payload.get("totalElements"))
            source_page_count = _integer(page_payload.get("totalPages"))
        except ValueError as exc:
            raise _failure("bse", "source_error") from exc
        expected_pages = max(1, math.ceil(total_records / 20))
        total_pages = max(1, source_page_count)
        if (
            page_number != page
            or page_size != 20
            or total_pages != expected_pages
            or page >= total_pages
            or not isinstance(records_payload, list)
        ):
            raise _failure("bse", "source_error")
        if total_records and not records_payload:
            raise _failure("bse", "source_error")
        if not total_records and records_payload:
            raise _failure("bse", "source_error")
        records = []
        mapping_used = False
        for raw in records_payload:
            if not isinstance(raw, dict):
                raise _failure("bse", "source_error")
            try:
                current_code = _text_value(raw, "companyCode", "companyCd")
                mapped_code = _text_value(raw, "newCompanyCode")
                old_value = raw.get("oldCompanyCode")
                if isinstance(old_value, list):
                    old_codes = tuple(str(value) for value in old_value if value)
                elif old_value:
                    old_codes = (str(old_value),)
                else:
                    old_codes = ()
                if current_code != instrument.ticker and mapped_code != instrument.ticker:
                    if self._load_bse_code_mapping().get(current_code) != instrument.ticker:
                        raise _failure("bse", "identity_mismatch")
                    old_codes = tuple(dict.fromkeys((*old_codes, current_code)))
                    mapping_used = True
                published = date.fromisoformat(
                    _text_value(raw, "disclosureTime", "publishDate")[:10]
                )
                pdf_url = urljoin(
                    "https://www.bse.cn/", _text_value(raw, "destFilePath")
                )
                if httpx.URL(pdf_url).host != _BSE_PDF_HOST:
                    raise _failure("bse", "source_error")
                announcement_id = _text_value(raw, "announcementId")
                if not announcement_id:
                    announcement_id = "bse-" + hashlib.sha256(
                        pdf_url.encode("utf-8")
                    ).hexdigest()
                title = _text_value(raw, "disclosureTitle") + _text_value(
                    raw, "disclosurePostTitle"
                )
                values = (
                    announcement_id,
                    _text_value(raw, "companyName"),
                    title,
                    _text_value(raw, "announcementType", "xxzrlx", "xxfcbj")
                    or "listed_company_announcement",
                )
            except (KeyError, TypeError, ValueError) as exc:
                raise _failure("bse", "source_error") from exc
            if not all(values) or not start <= published <= end:
                raise _failure("bse", "source_error")
            records.append(
                AnnouncementRecord(
                    announcement_id=values[0],
                    instrument_code=code,
                    issuer_name=values[1],
                    title=values[2],
                    published_date=published,
                    category=values[3],
                    pdf_url=pdf_url,
                    exchange="BJ",
                    old_codes=old_codes,
                )
            )
        if len(records) > 20 or len({item.announcement_id for item in records}) != len(
            records
        ):
            raise _failure("bse", "source_error")
        raw_hash = hashlib.sha256(body).hexdigest()
        if mapping_used:
            raw_hash = hashlib.sha256(
                f"{raw_hash}:{self._bse_mapping_hash}".encode("ascii")
            ).hexdigest()
        return AnnouncementPage(
            page_number=page_number,
            page_size=page_size,
            total_pages=total_pages,
            total_records=total_records,
            records=tuple(records),
            raw_hash=raw_hash,
        )

    def collect_bse(
        self,
        code: str,
        *,
        start: date,
        end: date,
        annual_only: bool = False,
    ) -> CapturedDataset:
        first = self.fetch_bse_page(
            code, start=start, end=end, page=0, annual_only=annual_only
        )
        pages = []
        records: list[AnnouncementRecord] = []
        record_hashes: dict[str, str] = {}
        truncated = first.total_pages > MAX_PAGES or first.total_records > MAX_RECORDS
        for page_number in range(min(first.total_pages, MAX_PAGES)):
            current = (
                first
                if page_number == 0
                else self.fetch_bse_page(
                    code,
                    start=start,
                    end=end,
                    page=page_number,
                    annual_only=annual_only,
                )
            )
            pages.append(current)
            if (
                current.total_pages != first.total_pages
                or current.total_records != first.total_records
            ):
                truncated = True
                break
            for record in current.records:
                if record.announcement_id in record_hashes:
                    truncated = True
                    break
                record_hashes[record.announcement_id] = current.raw_hash
                records.append(record)
            if truncated:
                break
        if len(records) != first.total_records:
            truncated = True
        return _captured_announcements(
            source="bse",
            provider="Beijing Stock Exchange",
            source_url=_BSE_URL,
            code=code,
            start=start,
            end=end,
            pages=pages,
            records=records,
            record_hashes=record_hashes,
            total_records=first.total_records,
            truncated=truncated,
            retrieved_at=self._retrieved_at(),
        )

    def download_pdf(
        self, record: AnnouncementRecord, *, remaining_bytes: int
    ) -> PdfDocument:
        allowed_hosts = {
            "SH": _SSE_PDF_HOST,
            "SZ": _SZSE_PDF_HOST,
            "BJ": _BSE_PDF_HOST,
        }
        sources = {"SH": "sse", "SZ": "szse", "BJ": "bse"}
        if (
            isinstance(remaining_bytes, bool)
            or not isinstance(remaining_bytes, int)
            or remaining_bytes < 0
        ):
            raise ValueError("remaining_bytes must be a non-negative integer")
        instrument = resolve_instrument(record.instrument_code)
        expected_host = allowed_hosts.get(record.exchange)
        record_url = httpx.URL(record.pdf_url)
        if (
            expected_host is None
            or instrument.exchange != record.exchange
            or record_url.scheme != "https"
            or record_url.host != expected_host
            or record_url.port is not None
            or bool(record_url.userinfo)
        ):
            raise _failure("exchange_pdf", "identity_mismatch")
        if remaining_bytes == 0:
            raise _failure(sources[record.exchange], "truncated")
        size_limit = min(MAX_PDF_BYTES, remaining_bytes)
        try:
            body, final_url = self._request(
                sources[record.exchange],
                "GET",
                record.pdf_url,
                expected_mime="application/pdf",
                size_limit=size_limit,
            )
        except _SseCookieChallenge:
            if record.exchange != "SH":
                raise
            expected_host = _SSE_PDF_FALLBACK_HOST
            fallback_url = str(record_url.copy_with(host=expected_host))
            body, final_url = self._request(
                sources[record.exchange],
                "GET",
                fallback_url,
                headers={"Cookie": ""},
                expected_mime="application/pdf",
                size_limit=size_limit,
            )
        if final_url.host != expected_host:
            raise _failure(sources[record.exchange], "identity_mismatch")
        if not body.startswith(b"%PDF-"):
            raise _failure(sources[record.exchange], "source_error")
        return PdfDocument(
            announcement_id=record.announcement_id,
            final_url=str(final_url),
            mime_type="application/pdf",
            size_bytes=len(body),
            sha256=hashlib.sha256(body).hexdigest(),
            body=body,
        )
