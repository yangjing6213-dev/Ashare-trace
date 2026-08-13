"""Strict, environment-token-only access to the fixed Tushare Pro endpoint."""

from __future__ import annotations

import hashlib
import json
import os
import time
from collections import deque
from collections.abc import Callable
from datetime import date, datetime, time as wall_time, timedelta
from decimal import Decimal, InvalidOperation
from typing import Any
from zoneinfo import ZoneInfo

import httpx

from ashare_ai_agent.market_data import resolve_instrument
from ashare_ai_agent.source_contract import (
    CapturedDataset,
    CoverageProof,
    Observation,
    SourceFailure,
)


TUSHARE_URL = "https://api.tushare.pro"
STOCK_BASIC_FIELDS = (
    "ts_code",
    "symbol",
    "name",
    "area",
    "industry",
    "market",
    "exchange",
    "list_date",
)
DAILY_FIELDS = (
    "ts_code",
    "trade_date",
    "open",
    "high",
    "low",
    "close",
    "pre_close",
    "change",
    "pct_chg",
    "vol",
    "amount",
)
INCOME_FIELDS = (
    "ts_code",
    "ann_date",
    "f_ann_date",
    "end_date",
    "report_type",
    "comp_type",
    "update_flag",
    "basic_eps",
    "total_revenue",
    "revenue",
    "operate_profit",
    "total_profit",
    "n_income",
    "n_income_attr_p",
)
MONEYFLOW_FIELDS = (
    "ts_code",
    "trade_date",
    "buy_sm_vol",
    "buy_sm_amount",
    "sell_sm_vol",
    "sell_sm_amount",
    "buy_md_vol",
    "buy_md_amount",
    "sell_md_vol",
    "sell_md_amount",
    "buy_lg_vol",
    "buy_lg_amount",
    "sell_lg_vol",
    "sell_lg_amount",
    "buy_elg_vol",
    "buy_elg_amount",
    "sell_elg_vol",
    "sell_elg_amount",
    "net_mf_vol",
    "net_mf_amount",
)

_SHANGHAI = ZoneInfo("Asia/Shanghai")
_JSON_LIMIT = 8 * 1024 * 1024
_REQUESTS_PER_MINUTE = 50
_EXCHANGE_NAMES = {"SH": "SSE", "SZ": "SZSE", "BJ": "BSE"}


def _failure(code: str, *, transport: bool = False) -> SourceFailure:
    return SourceFailure("tushare", code, transport_failure=transport)


def _unique_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate JSON key")
        result[key] = value
    return result


def _decimal(value: object) -> Decimal:
    try:
        parsed = Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError) as exc:
        raise _failure("source_error") from exc
    if not parsed.is_finite():
        raise _failure("source_error")
    return parsed


def _date(value: object) -> date:
    try:
        return datetime.strptime(str(value), "%Y%m%d").date()
    except (TypeError, ValueError) as exc:
        raise _failure("source_error") from exc


def _timestamp(day: date, *, hour: int = 15) -> str:
    return datetime.combine(day, wall_time(hour), tzinfo=_SHANGHAI).isoformat()


class TushareHttpClient:
    def __init__(
        self,
        *,
        transport: httpx.BaseTransport | None = None,
        now: Callable[[], datetime] | None = None,
        monotonic: Callable[[], float] | None = None,
        sleep: Callable[[float], None] | None = None,
    ):
        token = os.environ.get("TUSHARE_TOKEN")
        if not token:
            raise _failure("permission_denied")
        self._token = token
        self._now = now or (lambda: datetime.now(_SHANGHAI))
        self._monotonic = monotonic or time.monotonic
        self._sleep = sleep or time.sleep
        self._requests: deque[float] = deque()
        self._client = httpx.Client(
            timeout=httpx.Timeout(20.0, connect=5.0, write=5.0, pool=5.0),
            follow_redirects=False,
            trust_env=False,
            transport=transport,
            headers={"User-Agent": "ashare-ai-agent/0.1"},
        )

    def __enter__(self) -> TushareHttpClient:
        return self

    def __exit__(self, exc_type, exc, traceback) -> None:
        self.close()

    def close(self) -> None:
        self._client.close()

    def _retrieved_at(self) -> datetime:
        value = self._now()
        if not isinstance(value, datetime) or value.tzinfo is None:
            raise _failure("source_error")
        return value.astimezone(_SHANGHAI)

    def _wait_for_budget(self) -> None:
        current = self._monotonic()
        while self._requests and current - self._requests[0] >= 60.0:
            self._requests.popleft()
        if len(self._requests) >= _REQUESTS_PER_MINUTE:
            self._sleep(max(0.0, 60.0 - (current - self._requests[0])))
            current = self._monotonic()
            while self._requests and current - self._requests[0] >= 60.0:
                self._requests.popleft()
        self._requests.append(current)

    def _call(
        self, api_name: str, params: dict[str, object], fields: tuple[str, ...]
    ) -> tuple[list[dict[str, object]], str, datetime]:
        self._wait_for_budget()
        payload = {
            "api_name": api_name,
            "token": self._token,
            "params": params,
            "fields": ",".join(fields),
        }
        try:
            with self._client.stream("POST", TUSHARE_URL, json=payload) as response:
                request_url = response.request.url
                if request_url.scheme != "https" or request_url.host != "api.tushare.pro":
                    raise _failure("source_error", transport=True)
                if response.status_code == 403:
                    raise _failure("permission_denied")
                if response.status_code == 429:
                    raise _failure("rate_limited", transport=True)
                if response.status_code != 200:
                    raise _failure("unavailable", transport=True)
                mime = response.headers.get("content-type", "").split(";", 1)[0]
                if mime.casefold() != "application/json":
                    raise _failure("source_error")
                declared = response.headers.get("content-length")
                if declared is not None:
                    try:
                        if int(declared) > _JSON_LIMIT:
                            raise _failure("truncated")
                    except ValueError as exc:
                        raise _failure("source_error") from exc
                body = bytearray()
                for chunk in response.iter_bytes():
                    if len(body) + len(chunk) > _JSON_LIMIT:
                        raise _failure("truncated")
                    body.extend(chunk)
        except SourceFailure:
            raise
        except httpx.TimeoutException as exc:
            raise _failure("unavailable", transport=True) from exc
        except httpx.HTTPError as exc:
            raise _failure("unavailable", transport=True) from exc

        try:
            document = json.loads(bytes(body), object_pairs_hook=_unique_object)
        except (UnicodeDecodeError, json.JSONDecodeError, ValueError) as exc:
            raise _failure("source_error") from exc
        if not isinstance(document, dict):
            raise _failure("source_error")
        code = document.get("code")
        if code != 0:
            message = str(document.get("msg") or "").casefold()
            failure_code = (
                "permission_denied"
                if code == -2001
                or any(word in message for word in ("permission", "权限", "积分"))
                else "rate_limited"
                if any(word in message for word in ("rate", "频率", "每分钟"))
                else "source_error"
            )
            raise _failure(failure_code)
        data = document.get("data")
        if not isinstance(data, dict):
            raise _failure("source_error")
        returned_fields = data.get("fields")
        items = data.get("items")
        if (
            not isinstance(returned_fields, list)
            or not all(isinstance(field, str) for field in returned_fields)
            or len(set(returned_fields)) != len(returned_fields)
            or not isinstance(items, list)
        ):
            raise _failure("source_error")
        if not items:
            raise _failure("unavailable")
        if tuple(returned_fields) != fields:
            raise _failure("source_error")
        rows: list[dict[str, object]] = []
        for item in items:
            if not isinstance(item, list) or len(item) != len(returned_fields):
                raise _failure("source_error")
            rows.append(dict(zip(returned_fields, item, strict=True)))
        return rows, hashlib.sha256(body).hexdigest(), self._retrieved_at()

    @staticmethod
    def _coverage(
        *,
        code: str,
        start: date,
        end: date,
        actual_dates: list[date],
        rows: int,
        limit: int,
    ) -> CoverageProof:
        return CoverageProof(
            requested_start=start.isoformat(),
            requested_end=end.isoformat(),
            actual_start=min(actual_dates).isoformat() if actual_dates else None,
            actual_end=max(actual_dates).isoformat() if actual_dates else None,
            requested_code=code,
            returned_codes=(code,),
            row_count=rows,
            page_count=1,
            file_count=0,
            source_reported_total=rows,
            configured_limits={"rows": limit},
            complete=True,
            reason=None,
            truncated=False,
        )

    @staticmethod
    def _base_observation(
        *,
        observation_id: str,
        code: str,
        dataset_type: str,
        effective_at: str,
        retrieved_at: datetime,
        raw_hash: str,
        unit: str,
        value_units: dict[str, str],
        adjustment_method: str | None,
        report_version: dict[str, object] | None,
        known_gaps: tuple[str, ...],
        evidence_class: str,
        values: dict[str, object],
    ) -> Observation:
        instrument = resolve_instrument(code)
        return Observation(
            observation_id=observation_id,
            instrument_code=code,
            exchange=instrument.exchange,
            dataset_type=dataset_type,
            effective_at=effective_at,
            retrieved_at=retrieved_at.isoformat(),
            timezone="Asia/Shanghai",
            market_status="closed",
            provider="Tushare Pro",
            source_url=TUSHARE_URL,
            endpoint=dataset_type,
            source_kind="licensed_vendor",
            source_status="ok",
            raw_hash=raw_hash,
            currency="CNY" if dataset_type != "stock_basic" else None,
            unit=unit,
            value_units=value_units,
            adjustment_method=adjustment_method,
            report_version=report_version,
            method_version=f"tushare-{dataset_type}-v1",
            license_status="personal_noncommercial",
            external_transmission_allowed=False,
            authorization_reference=None,
            known_gaps=known_gaps,
            evidence_class=evidence_class,
            values=values,
        )

    def stock_basic(self, code: str) -> CapturedDataset:
        instrument = resolve_instrument(code)
        rows, raw_hash, retrieved_at = self._call(
            "stock_basic", {"ts_code": code}, STOCK_BASIC_FIELDS
        )
        if len(rows) != 1:
            raise _failure("identity_mismatch")
        row = rows[0]
        if (
            row["ts_code"] != code
            or row["symbol"] != instrument.ticker
            or row["exchange"] != _EXCHANGE_NAMES[instrument.exchange]
        ):
            raise _failure("identity_mismatch")
        day = retrieved_at.date()
        item = self._base_observation(
            observation_id=f"tushare.stock_basic.{code}",
            code=code,
            dataset_type="stock_basic",
            effective_at=retrieved_at.isoformat(),
            retrieved_at=retrieved_at,
            raw_hash=raw_hash,
            unit="identity",
            value_units={},
            adjustment_method=None,
            report_version=None,
            known_gaps=(),
            evidence_class="licensed_vendor_reported",
            values=row,
        )
        return CapturedDataset(
            dataset_id=f"tushare.stock_basic.{code}",
            dataset_type="stock_basic",
            critical=True,
            observations=(item,),
            coverage=self._coverage(
                code=code, start=day, end=day, actual_dates=[day], rows=1, limit=1
            ),
        )

    def daily(self, code: str, start: date, end: date) -> CapturedDataset:
        resolve_instrument(code)
        if start > end:
            raise ValueError("start must not exceed end")
        rows, raw_hash, retrieved_at = self._call(
            "daily",
            {
                "ts_code": code,
                "start_date": start.strftime("%Y%m%d"),
                "end_date": end.strftime("%Y%m%d"),
            },
            DAILY_FIELDS,
        )
        observations = []
        actual_dates = []
        for row in rows:
            if row["ts_code"] != code:
                raise _failure("identity_mismatch")
            day = _date(row["trade_date"])
            actual_dates.append(day)
            numeric = {field: _decimal(row[field]) for field in DAILY_FIELDS[2:]}
            if (
                numeric["low"] > min(numeric["open"], numeric["close"])
                or numeric["high"] < max(numeric["open"], numeric["close"])
                or numeric["low"] > numeric["high"]
                or numeric["pre_close"] <= 0
                or numeric["vol"] < 0
                or numeric["amount"] < 0
                or numeric["change"] != numeric["close"] - numeric["pre_close"]
            ):
                raise _failure("source_error")
            expected_pct = numeric["change"] / numeric["pre_close"] * 100
            if abs(numeric["pct_chg"] - expected_pct) > Decimal("0.0001"):
                raise _failure("source_error")
            observations.append(
                self._base_observation(
                    observation_id=f"tushare.daily.{code}.{day.isoformat()}",
                    code=code,
                    dataset_type="daily",
                    effective_at=_timestamp(day),
                    retrieved_at=retrieved_at,
                    raw_hash=raw_hash,
                    unit="mixed",
                    value_units={
                        "open": "CNY/share",
                        "high": "CNY/share",
                        "low": "CNY/share",
                        "close": "CNY/share",
                        "pre_close": "CNY/share",
                        "change": "CNY/share",
                        "pct_chg": "%",
                        "vol": "lot",
                        "amount": "CNY thousand",
                    },
                    adjustment_method="unadjusted",
                    report_version=None,
                    known_gaps=("no_audited_historical_second_source",),
                    evidence_class="licensed_vendor_reported",
                    values={**row, **numeric, "trade_date": day.isoformat()},
                )
            )
        return CapturedDataset(
            dataset_id=f"tushare.daily.{code}",
            dataset_type="daily",
            critical=True,
            observations=tuple(sorted(observations, key=lambda item: item.effective_at)),
            coverage=self._coverage(
                code=code,
                start=start,
                end=end,
                actual_dates=actual_dates,
                rows=len(rows),
                limit=400,
            ),
        )

    def income(self, code: str, start: date, end: date) -> CapturedDataset:
        resolve_instrument(code)
        if start > end:
            raise ValueError("start must not exceed end")
        rows, raw_hash, retrieved_at = self._call(
            "income",
            {
                "ts_code": code,
                "start_date": start.strftime("%Y%m%d"),
                "end_date": end.strftime("%Y%m%d"),
            },
            INCOME_FIELDS,
        )
        observations = []
        actual_dates = []
        version_fields = (
            "ann_date",
            "f_ann_date",
            "end_date",
            "report_type",
            "comp_type",
            "update_flag",
        )
        value_fields = INCOME_FIELDS[7:]
        for row in rows:
            if row["ts_code"] != code:
                raise _failure("identity_mismatch")
            if any(row[field] is None for field in version_fields):
                raise _failure("source_error")
            report_day = _date(row["f_ann_date"])
            actual_dates.append(report_day)
            version = {field: str(row[field]) for field in version_fields}
            version["ann_date"] = _date(row["ann_date"]).isoformat()
            version["f_ann_date"] = report_day.isoformat()
            version["end_date"] = _date(row["end_date"]).isoformat()
            values = {
                field: None if row[field] is None else _decimal(row[field])
                for field in value_fields
            }
            observations.append(
                self._base_observation(
                    observation_id=(
                        f"tushare.income.{code}.{version['end_date']}."
                        f"{version['f_ann_date']}.{version['update_flag']}"
                    ),
                    code=code,
                    dataset_type="income",
                    effective_at=_timestamp(report_day, hour=0),
                    retrieved_at=retrieved_at,
                    raw_hash=raw_hash,
                    unit="mixed",
                    value_units={
                        "basic_eps": "CNY/share",
                        **{field: "CNY" for field in value_fields if field != "basic_eps"},
                    },
                    adjustment_method=None,
                    report_version=version,
                    known_gaps=("official_filing_extraction_missing",),
                    evidence_class="licensed_vendor_reported",
                    values=values,
                )
            )
        return CapturedDataset(
            dataset_id=f"tushare.income.{code}",
            dataset_type="income",
            critical=True,
            observations=tuple(sorted(observations, key=lambda item: item.observation_id)),
            coverage=self._coverage(
                code=code,
                start=start,
                end=end,
                actual_dates=actual_dates,
                rows=len(rows),
                limit=200,
            ),
        )

    def moneyflow(self, code: str, start: date, end: date) -> CapturedDataset:
        resolve_instrument(code)
        if start > end:
            raise ValueError("start must not exceed end")
        rows, raw_hash, retrieved_at = self._call(
            "moneyflow",
            {
                "ts_code": code,
                "start_date": start.strftime("%Y%m%d"),
                "end_date": end.strftime("%Y%m%d"),
            },
            MONEYFLOW_FIELDS,
        )
        observations = []
        actual_dates = []
        for row in rows:
            if row["ts_code"] != code:
                raise _failure("identity_mismatch")
            day = _date(row["trade_date"])
            actual_dates.append(day)
            values = {
                field: None if row[field] is None else _decimal(row[field])
                for field in MONEYFLOW_FIELDS[2:]
            }
            values["trade_date"] = day.isoformat()
            value_units = {
                field: "CNY ten_thousand" if field.endswith("amount") else "lot"
                for field in MONEYFLOW_FIELDS[2:]
            }
            observations.append(
                self._base_observation(
                    observation_id=f"tushare.moneyflow.{code}.{day.isoformat()}",
                    code=code,
                    dataset_type="moneyflow",
                    effective_at=_timestamp(day),
                    retrieved_at=retrieved_at,
                    raw_hash=raw_hash,
                    unit="mixed",
                    value_units=value_units,
                    adjustment_method=None,
                    report_version=None,
                    known_gaps=("provider_model_only",),
                    evidence_class="provider_derived",
                    values=values,
                )
            )
        return CapturedDataset(
            dataset_id=f"tushare.moneyflow.{code}",
            dataset_type="moneyflow",
            critical=False,
            observations=tuple(sorted(observations, key=lambda item: item.effective_at)),
            coverage=self._coverage(
                code=code,
                start=start,
                end=end,
                actual_dates=actual_dates,
                rows=len(rows),
                limit=100,
            ),
        )

    def source_check(self) -> tuple[CapturedDataset, ...]:
        today = self._retrieved_at().date()
        recent = today - timedelta(days=14)
        return (
            self.stock_basic("600519.SH"),
            self.daily("600519.SH", recent, today),
            self.income("600519.SH", today.replace(year=today.year - 1), today),
            self.moneyflow("600519.SH", recent, today),
        )
