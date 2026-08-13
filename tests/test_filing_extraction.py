import hashlib
from dataclasses import replace
from datetime import date, datetime
from decimal import Decimal
from zoneinfo import ZoneInfo

import pytest
from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

from ashare_ai_agent.filing_extraction import (
    FINANCIAL_FIELDS,
    PDF_MAX_TEXT_BYTES,
    FilingExtractionError,
    _enforce_pdf_limits,
    build_official_filing_dataset,
    parse_income_statement_pages,
    read_pdf_pages,
)
from ashare_ai_agent.source_contract import CapturedDataset, CoverageProof, Observation


SHANGHAI = ZoneInfo("Asia/Shanghai")


SAMPLE_PAGES = (
    "北京测试股份有限公司 股票代码 603266 2025年年度报告",
    """合并利润表
2025年度 2024年度
单位：元 币种：人民币
一、营业总收入 七、1 1,323,905,056.20 1,100,000,000.00
其中：营业收入 七、1 1,323,905,056.20 1,100,000,000.00
三、营业利润 119,314,351.47 100,000,000.00
四、利润总额 119,022,088.26 99,000,000.00
五、净利润 106,091,460.58 88,000,000.00
归属于母公司股东的净利润 106,091,460.58 88,000,000.00
八、每股收益
（一）基本每股收益 0.53 0.44""",
    "母公司利润表 2025年度",
)


def _write_ascii_pdf(path, text):
    writer = PdfWriter()
    page = writer.add_blank_page(width=612, height=792)
    font = DictionaryObject(
        {
            NameObject("/Type"): NameObject("/Font"),
            NameObject("/Subtype"): NameObject("/Type1"),
            NameObject("/BaseFont"): NameObject("/Helvetica"),
        }
    )
    page[NameObject("/Resources")] = DictionaryObject(
        {
            NameObject("/Font"): DictionaryObject(
                {NameObject("/F1"): writer._add_object(font)}
            )
        }
    )
    contents = DecodedStreamObject()
    contents.set_data(f"BT /F1 12 Tf 72 720 Td ({text}) Tj ET".encode("ascii"))
    page[NameObject("/Contents")] = writer._add_object(contents)
    with path.open("wb") as stream:
        writer.write(stream)


def _coverage(code, observations):
    return CoverageProof(
        requested_start="2025-01-01",
        requested_end="2026-08-01",
        actual_start="2026-03-13",
        actual_end="2026-03-14",
        requested_code=code,
        returned_codes=(code,),
        row_count=len(observations),
        page_count=1,
        file_count=0,
        source_reported_total=len(observations),
        configured_limits={"rows": 200},
        complete=True,
        reason=None,
        truncated=False,
    )


def _dataset(dataset_id, dataset_type, code, observations):
    return CapturedDataset(
        dataset_id=dataset_id,
        dataset_type=dataset_type,
        critical=True,
        observations=tuple(observations),
        coverage=_coverage(code, observations),
    )


def _announcement(
    *,
    code="920670.BJ",
    exchange="BJ",
    issuer="北京测试股份有限公司",
    published="2026-03-13",
    announcement_id="bse-2025-report",
    title="[定期报告]测试股份:2025年年度报告",
):
    day = date.fromisoformat(published)
    return Observation(
        observation_id=announcement_id,
        instrument_code=code,
        exchange=exchange,
        dataset_type="announcement_metadata",
        effective_at=f"{day.isoformat()}T00:00:00+08:00",
        retrieved_at="2026-08-01T15:00:00+08:00",
        timezone="Asia/Shanghai",
        market_status="closed",
        provider="Beijing Stock Exchange",
        source_url="https://www.bse.cn/disclosure/announcement.html",
        endpoint="bse_announcements",
        source_kind="first_party_exchange",
        source_status="ok",
        raw_hash="a" * 64,
        currency=None,
        unit="document_metadata",
        value_units={},
        adjustment_method=None,
        report_version=None,
        method_version="bse-announcements-v1",
        license_status="review_required",
        external_transmission_allowed=False,
        authorization_reference=None,
        known_gaps=(),
        evidence_class="first_party_reported",
        values={
            "issuer_name": issuer,
            "title": title,
            "published_date": published,
            "category": "年度报告",
            "pdf_url": "https://www.bse.cn/report.pdf",
            "body_available": False,
            "old_codes": (),
        },
    )


def _income(
    *,
    code="920670.BJ",
    exchange="BJ",
    f_ann_date="2026-03-14",
    observation_id="tushare.income.920670.BJ.2025-12-31.2026-03-14.1",
    values=None,
    report_type="1",
    comp_type="1",
    update_flag="1",
):
    return Observation(
        observation_id=observation_id,
        instrument_code=code,
        exchange=exchange,
        dataset_type="income",
        effective_at=f"{f_ann_date}T00:00:00+08:00",
        retrieved_at="2026-08-01T15:00:00+08:00",
        timezone="Asia/Shanghai",
        market_status="closed",
        provider="Tushare Pro",
        source_url="https://api.tushare.pro",
        endpoint="income",
        source_kind="licensed_vendor",
        source_status="ok",
        raw_hash="b" * 64,
        currency="CNY",
        unit="mixed",
        value_units={
            "basic_eps": "CNY/share",
            "total_revenue": "CNY",
            "revenue": "CNY",
            "operate_profit": "CNY",
            "total_profit": "CNY",
            "n_income": "CNY",
            "n_income_attr_p": "CNY",
        },
        adjustment_method=None,
        report_version={
            "ann_date": f_ann_date,
            "f_ann_date": f_ann_date,
            "end_date": "2025-12-31",
            "report_type": report_type,
            "comp_type": comp_type,
            "update_flag": update_flag,
        },
        method_version="tushare-income-v1",
        license_status="personal_noncommercial",
        external_transmission_allowed=False,
        authorization_reference=None,
        known_gaps=("official_filing_extraction_missing",),
        evidence_class="licensed_vendor_reported",
        values=values
        or {
            "basic_eps": Decimal("0.53"),
            "total_revenue": Decimal("1323905056.20"),
            "revenue": Decimal("1323905056.20"),
            "operate_profit": Decimal("119314351.47"),
            "total_profit": Decimal("119022088.26"),
            "n_income": Decimal("106091460.58"),
            "n_income_attr_p": Decimal("106091460.58"),
        },
    )


def _filing_inputs(tmp_path, *, f_ann_date="2026-03-14"):
    code = "920670.BJ"
    issuer = "北京测试股份有限公司"
    announcement = _announcement(code=code, issuer=issuer)
    body = b"%PDF-1.7 synthetic annual report"
    pdf_hash = hashlib.sha256(body).hexdigest()
    cache_root = tmp_path / "cache"
    pdf_path = cache_root / "pdfs" / f"{pdf_hash}.pdf"
    pdf_path.parent.mkdir(parents=True)
    pdf_path.write_bytes(body)
    downloaded = replace(
        announcement,
        values={
            **dict(announcement.values),
            "body_available": True,
            "pdf_hash": pdf_hash,
            "pdf_size": len(body),
            "pdf_mime": "application/pdf",
            "final_url": "https://www.bse.cn/report.pdf",
        },
    )
    pages = tuple(
        page.replace("603266", "920670") for page in SAMPLE_PAGES
    )
    return {
        "code": code,
        "exchange": "BJ",
        "issuer_name": issuer,
        "cutoff_at": datetime(2026, 8, 1, 15, tzinfo=SHANGHAI),
        "announcements": _dataset(
            "bse.announcements", "announcement_metadata", code, (announcement,)
        ),
        "downloaded_filings": _dataset(
            "announcements", "announcement_metadata", code, (downloaded,)
        ),
        "income": _dataset("tushare.income", "income", code, (_income(f_ann_date=f_ann_date),)),
        "cache_root": cache_root,
        "page_reader": lambda path: pages,
    }


def test_parses_exact_consolidated_income_fields():
    result = parse_income_statement_pages(
        SAMPLE_PAGES,
        code="603266.SH",
        issuer_name="北京测试股份有限公司",
        fiscal_year=2025,
    )

    assert result.fiscal_period == date(2025, 12, 31)
    assert result.page_start == 2
    assert result.page_end == 2
    assert tuple(result.values) == FINANCIAL_FIELDS
    assert result.values == {
        "basic_eps": Decimal("0.53"),
        "total_revenue": Decimal("1323905056.20"),
        "revenue": Decimal("1323905056.20"),
        "operate_profit": Decimal("119314351.47"),
        "total_profit": Decimal("119022088.26"),
        "n_income": Decimal("106091460.58"),
        "n_income_attr_p": Decimal("106091460.58"),
    }


@pytest.mark.parametrize(
    ("pages", "issuer_name", "detail_code", "gap_code"),
    [
        (
            SAMPLE_PAGES,
            "另一家公司",
            "report_identity_mismatch",
            "identity_mismatch",
        ),
        (
            tuple(page.replace("合并利润表", "利润表附注") for page in SAMPLE_PAGES),
            "北京测试股份有限公司",
            "statement_missing",
            "unavailable",
        ),
        (
            (*SAMPLE_PAGES, SAMPLE_PAGES[1]),
            "北京测试股份有限公司",
            "statement_ambiguous",
            "source_error",
        ),
        (
            tuple(page.replace("单位：元", "单位：万元") for page in SAMPLE_PAGES),
            "北京测试股份有限公司",
            "unit_missing_or_unsupported",
            "unit_unknown",
        ),
        (
            (
                SAMPLE_PAGES[0],
                SAMPLE_PAGES[1].replace(
                    "三、营业利润 119,314,351.47 100,000,000.00",
                    "三、营业利润 119,314,351.47 100,000,000.00\n"
                    "三、营业利润 119,314,351.47 100,000,000.00",
                ),
                SAMPLE_PAGES[2],
            ),
            "北京测试股份有限公司",
            "field_ambiguous",
            "source_error",
        ),
        (
            tuple(page.replace("基本每股收益", "稀释每股收益") for page in SAMPLE_PAGES),
            "北京测试股份有限公司",
            "field_missing",
            "unavailable",
        ),
        (
            (
                SAMPLE_PAGES[0],
                SAMPLE_PAGES[1].replace(
                    "五、净利润 106,091,460.58 88,000,000.00\n", ""
                ),
                SAMPLE_PAGES[2],
            ),
            "北京测试股份有限公司",
            "field_missing",
            "unavailable",
        ),
        (
            (
                SAMPLE_PAGES[0],
                SAMPLE_PAGES[1].replace(
                    "三、营业利润 119,314,351.47 100,000,000.00",
                    "三、营业利润 119,314,351.47 100,000,000.00 90,000,000.00",
                ),
                SAMPLE_PAGES[2],
            ),
            "北京测试股份有限公司",
            "number_invalid",
            "source_error",
        ),
    ],
)
def test_parser_failures_remain_typed_and_fail_closed(
    pages, issuer_name, detail_code, gap_code
):
    with pytest.raises(FilingExtractionError) as rejected:
        parse_income_statement_pages(
            pages,
            code="603266.SH",
            issuer_name=issuer_name,
            fiscal_year=2025,
        )

    assert rejected.value.detail_code == detail_code
    assert rejected.value.gap_code == gap_code


def test_accepts_owner_label_variant_and_lossless_negative_formats():
    pages = (
        SAMPLE_PAGES[0],
        SAMPLE_PAGES[1]
        .replace("归属于母公司股东的净利润", "归属于母公司所有者的净利润")
        .replace(
            "三、营业利润 119,314,351.47 100,000,000.00",
            "三、营业利润 （119,314,351.47） （100,000,000.00）",
        )
        .replace("（一）基本每股收益 0.53 0.44", "（一）基本每股收益 −0.53 −0.44"),
        SAMPLE_PAGES[2],
    )

    result = parse_income_statement_pages(
        pages,
        code="603266.SH",
        issuer_name="北京测试股份有限公司",
        fiscal_year=2025,
    )

    assert result.values["operate_profit"] == Decimal("-119314351.47")
    assert result.values["basic_eps"] == Decimal("-0.53")
    assert result.labels["n_income_attr_p"] == "归属于母公司所有者的净利润"


def test_pdf_reader_returns_text_from_valid_local_pdf(tmp_path):
    path = tmp_path / "valid.pdf"
    _write_ascii_pdf(path, "HELLO")

    assert tuple(page.strip() for page in read_pdf_pages(path, timeout_seconds=5)) == (
        "HELLO",
    )


def test_pdf_reader_rejects_encrypted_pdf(tmp_path):
    path = tmp_path / "encrypted.pdf"
    writer = PdfWriter()
    writer.add_blank_page(width=612, height=792)
    writer.encrypt("secret")
    with path.open("wb") as stream:
        writer.write(stream)

    with pytest.raises(FilingExtractionError) as rejected:
        read_pdf_pages(path, timeout_seconds=5)

    assert rejected.value.detail_code == "pdf_encrypted"
    assert rejected.value.gap_code == "source_error"


def test_pdf_reader_rejects_textless_and_over_page_limit_documents(tmp_path):
    textless = tmp_path / "textless.pdf"
    writer = PdfWriter()
    writer.add_blank_page(width=612, height=792)
    with textless.open("wb") as stream:
        writer.write(stream)

    with pytest.raises(FilingExtractionError) as rejected:
        read_pdf_pages(textless, timeout_seconds=5)
    assert rejected.value.detail_code == "pdf_text_missing"

    oversized = tmp_path / "too-many-pages.pdf"
    writer = PdfWriter()
    for _ in range(401):
        writer.add_blank_page(width=1, height=1)
    with oversized.open("wb") as stream:
        writer.write(stream)

    with pytest.raises(FilingExtractionError) as rejected:
        read_pdf_pages(oversized, timeout_seconds=5)
    assert rejected.value.detail_code == "pdf_resource_limit"
    assert rejected.value.gap_code == "truncated"


def test_pdf_text_limit_is_fail_closed_before_accumulation():
    with pytest.raises(FilingExtractionError) as rejected:
        _enforce_pdf_limits(page_count=1, text_bytes=PDF_MAX_TEXT_BYTES + 1)

    assert rejected.value.detail_code == "pdf_resource_limit"
    assert rejected.value.gap_code == "truncated"


def test_pdf_timeout_terminates_worker(monkeypatch, tmp_path):
    path = tmp_path / "blocked.pdf"
    path.write_bytes(b"%PDF-1.7")

    class Parent:
        def poll(self, timeout):
            assert timeout == 1
            return False

        def close(self):
            return None

    class Child:
        def close(self):
            return None

    class Process:
        exitcode = None

        def __init__(self):
            self.terminated = False

        def start(self):
            return None

        def terminate(self):
            self.terminated = True

        def join(self, timeout):
            assert timeout == 5

    process = Process()

    class Context:
        def Pipe(self, *, duplex):
            assert duplex is False
            return Parent(), Child()

        def Process(self, *, target, args, daemon):
            assert callable(target)
            assert args[0] == str(path)
            assert daemon is True
            return process

    monkeypatch.setattr(
        "ashare_ai_agent.filing_extraction.multiprocessing.get_context",
        lambda method: Context(),
    )

    with pytest.raises(FilingExtractionError) as rejected:
        read_pdf_pages(path, timeout_seconds=1)

    assert rejected.value.detail_code == "pdf_resource_limit"
    assert process.terminated is True


def test_bse_one_day_vendor_date_delta_is_accepted_when_unique(tmp_path):
    result = build_official_filing_dataset(**_filing_inputs(tmp_path))

    assert result.coverage.complete is True
    assert result.gaps == ()
    assert result.conflicts == ()
    observation = result.observations[0]
    assert observation.source_status == "ok"
    assert observation.dataset_type == "official_filing_extraction"
    assert observation.report_version["f_ann_date"] == "2026-03-14"
    assert observation.values["publication_date_delta_days"] == 1
    assert observation.values["pdf_size_bytes"] > 0
    assert observation.values["cross_check_status"] == "matched"
    assert tuple(observation.values["cross_checked_fields"]) == FINANCIAL_FIELDS


@pytest.mark.parametrize("f_ann_date", ["2026-03-12", "2026-03-15"])
def test_publication_date_outside_zero_or_one_day_fails_closed(tmp_path, f_ann_date):
    result = build_official_filing_dataset(
        **_filing_inputs(tmp_path, f_ann_date=f_ann_date)
    )

    assert result.observations == ()
    assert result.coverage.complete is False
    assert result.gaps[0].code == "version_conflict"
    assert result.gaps[0].gap_id.endswith("publication_date_conflict")


def test_duplicate_official_or_vendor_versions_fail_closed(tmp_path):
    official_inputs = _filing_inputs(tmp_path / "official")
    official = official_inputs["announcements"].observations[0]
    duplicate_official = replace(
        official,
        observation_id="bse-2025-report-correction",
        effective_at="2026-03-14T00:00:00+08:00",
        values={**dict(official.values), "published_date": "2026-03-14"},
    )
    official_inputs["announcements"] = _dataset(
        "bse.announcements",
        "announcement_metadata",
        official.instrument_code,
        (official, duplicate_official),
    )
    official_result = build_official_filing_dataset(**official_inputs)
    assert official_result.observations == ()
    assert official_result.gaps[0].gap_id.endswith("report_version_ambiguous")

    vendor_inputs = _filing_inputs(tmp_path / "vendor")
    vendor = vendor_inputs["income"].observations[0]
    duplicate_vendor = replace(
        vendor,
        observation_id="tushare.income.920670.BJ.2025-12-31.2026-03-14.duplicate",
    )
    vendor_inputs["income"] = _dataset(
        "tushare.income", "income", vendor.instrument_code, (vendor, duplicate_vendor)
    )
    vendor_result = build_official_filing_dataset(**vendor_inputs)
    assert vendor_result.observations == ()
    assert vendor_result.gaps[0].gap_id.endswith(
        "vendor_version_missing_or_ambiguous"
    )


@pytest.mark.parametrize(
    ("field", "value"),
    [("report_type", "2"), ("comp_type", "2"), ("update_flag", "0")],
)
def test_wrong_tushare_annual_version_flags_fail_closed(tmp_path, field, value):
    inputs = _filing_inputs(tmp_path)
    vendor = inputs["income"].observations[0]
    inputs["income"] = _dataset(
        "tushare.income",
        "income",
        vendor.instrument_code,
        (
            replace(
                vendor,
                report_version={**dict(vendor.report_version), field: value},
            ),
        ),
    )

    result = build_official_filing_dataset(**inputs)

    assert result.observations == ()
    assert result.gaps[0].code == "version_conflict"


def test_cancelled_competing_report_is_ineligible(tmp_path):
    inputs = _filing_inputs(tmp_path)
    official = inputs["announcements"].observations[0]
    cancelled = replace(
        official,
        observation_id="bse-cancelled-report",
        values={**dict(official.values), "title": "测试股份:2025年年度报告（已取消）"},
    )
    inputs["announcements"] = _dataset(
        "bse.announcements",
        "announcement_metadata",
        official.instrument_code,
        (official, cancelled),
    )

    result = build_official_filing_dataset(**inputs)

    assert result.coverage.complete is True
    assert result.observations[0].source_status == "ok"


def test_half_year_report_does_not_compete_with_full_annual_report(tmp_path):
    inputs = _filing_inputs(tmp_path)
    official = inputs["announcements"].observations[0]
    half_year = replace(
        official,
        observation_id="bse-2025-half-year-report",
        effective_at="2025-08-29T00:00:00+08:00",
        values={
            **dict(official.values),
            "title": "测试股份:2025年半年度报告",
            "published_date": "2025-08-29",
        },
    )
    inputs["announcements"] = _dataset(
        "bse.announcements",
        "announcement_metadata",
        official.instrument_code,
        (official, half_year),
    )

    result = build_official_filing_dataset(**inputs)

    assert result.coverage.complete is True
    assert result.observations[0].source_status == "ok"


@pytest.mark.parametrize(
    "title",
    [
        "五粮液：关于延期披露2025年度报告及2026年第一季度报告的公告",
        "[临时公告]数字人:2025年年度报告说明会预告公告",
    ],
)
def test_annual_report_mentions_do_not_compete_with_full_report(tmp_path, title):
    inputs = _filing_inputs(tmp_path)
    official = inputs["announcements"].observations[0]
    mention = replace(
        official,
        observation_id="annual-report-mention",
        values={**dict(official.values), "title": title},
    )
    inputs["announcements"] = _dataset(
        "bse.announcements",
        "announcement_metadata",
        official.instrument_code,
        (official, mention),
    )

    result = build_official_filing_dataset(**inputs)

    assert result.coverage.complete is True
    assert result.observations[0].source_status == "ok"


def test_statement_keeps_rows_before_same_page_parent_heading():
    statement, eps_rows = SAMPLE_PAGES[1].split("八、每股收益", 1)
    pages = (
        SAMPLE_PAGES[0],
        statement,
        f"八、每股收益{eps_rows}\n母公司利润表\n一、营业收入 1 2",
    )

    result = parse_income_statement_pages(
        pages,
        code="603266.SH",
        issuer_name="北京测试股份有限公司",
        fiscal_year=2025,
    )

    assert result.page_start == 2
    assert result.page_end == 3
    assert result.values["basic_eps"] == Decimal("0.53")


def test_statement_accepts_one_bounded_value_continuation_line():
    statement = SAMPLE_PAGES[1].replace(
        "四、利润总额 119,022,088.26 99,000,000.00",
        "四、利润总额（亏损总额以“－”号\n填列） 119,022,088.26 99,000,000.00",
    ).replace(
        "归属于母公司股东的净利润 106,091,460.58 88,000,000.00",
        "归属于母公司股东的净利润\n"
        "（净亏损以“－”号填列） 106,091,460.58 88,000,000.00",
    )

    result = parse_income_statement_pages(
        (SAMPLE_PAGES[0], statement, SAMPLE_PAGES[2]),
        code="603266.SH",
        issuer_name="北京测试股份有限公司",
        fiscal_year=2025,
    )

    assert result.values["total_profit"] == Decimal("119022088.26")
    assert result.values["n_income_attr_p"] == Decimal("106091460.58")


def test_statement_accepts_two_bounded_continuation_lines():
    statement = SAMPLE_PAGES[1].replace(
        "四、利润总额 119,022,088.26 99,000,000.00",
        "四、利润总额（亏损总额以“－”号填\n"
        "列）\n"
        "119,022,088.26 99,000,000.00",
    )

    result = parse_income_statement_pages(
        (SAMPLE_PAGES[0], statement, SAMPLE_PAGES[2]),
        code="603266.SH",
        issuer_name="北京测试股份有限公司",
        fiscal_year=2025,
    )

    assert result.values["total_profit"] == Decimal("119022088.26")


def test_main_net_income_label_accepts_parenthesized_loss_note():
    statement = SAMPLE_PAGES[1].replace(
        "五、净利润 106,091,460.58 88,000,000.00",
        "五、净利润（净亏损以“－”号填列） 106,091,460.58 88,000,000.00\n"
        "1.持续经营净利润（净亏损以“－”号填列） 106,091,460.58 88,000,000.00",
    )

    result = parse_income_statement_pages(
        (SAMPLE_PAGES[0], statement, SAMPLE_PAGES[2]),
        code="603266.SH",
        issuer_name="北京测试股份有限公司",
        fiscal_year=2025,
    )

    assert result.values["n_income"] == Decimal("106091460.58")


def test_document_identity_accepts_compact_annual_title():
    pages = (
        SAMPLE_PAGES[0].replace("2025年年度报告", "2025年度报告"),
        *SAMPLE_PAGES[1:],
    )

    result = parse_income_statement_pages(
        pages,
        code="603266.SH",
        issuer_name="北京测试股份有限公司",
        fiscal_year=2025,
    )

    assert result.fiscal_period == date(2025, 12, 31)


def test_statement_unit_accepts_document_accounting_currency_declaration():
    pages = (
        SAMPLE_PAGES[0] + " 本公司采用人民币作为记账本位币。",
        SAMPLE_PAGES[1].replace(" 币种：人民币", ""),
        SAMPLE_PAGES[2],
    )

    result = parse_income_statement_pages(
        pages,
        code="603266.SH",
        issuer_name="北京测试股份有限公司",
        fiscal_year=2025,
    )

    assert result.unit_text == "单位:元; 人民币作为记账本位币"


def test_statement_unit_accepts_adjacent_accounting_currency_heading_value():
    pages = (
        SAMPLE_PAGES[0] + " 3、记账本位币\n人民币元。",
        SAMPLE_PAGES[1].replace(" 币种：人民币", ""),
        SAMPLE_PAGES[2],
    )

    result = parse_income_statement_pages(
        pages,
        code="603266.SH",
        issuer_name="北京测试股份有限公司",
        fiscal_year=2025,
    )

    assert result.unit_text == "单位:元; 记账本位币:人民币元"


def test_cached_pdf_hash_mismatch_fails_closed(tmp_path):
    inputs = _filing_inputs(tmp_path)
    cached = next((inputs["cache_root"] / "pdfs").glob("*.pdf"))
    cached.write_bytes(b"tampered")

    result = build_official_filing_dataset(**inputs)

    assert result.observations == ()
    assert result.gaps[0].gap_id.endswith("pdf_invalid")


def test_one_financial_value_mismatch_is_partial_with_unresolved_conflict(tmp_path):
    inputs = _filing_inputs(tmp_path)
    vendor = inputs["income"].observations[0]
    inputs["income"] = _dataset(
        "tushare.income",
        "income",
        vendor.instrument_code,
        (
            replace(
                vendor,
                values={**dict(vendor.values), "basic_eps": Decimal("0.52")},
            ),
        ),
    )

    result = build_official_filing_dataset(**inputs)

    assert result.coverage.complete is False
    assert result.gaps[0].gap_id.endswith("cross_check_mismatch")
    assert result.gaps[0].critical is True
    assert len(result.observations) == 1
    assert result.observations[0].source_status == "partial"
    assert result.observations[0].values["cross_check_status"] == "mismatch"
    assert result.conflicts[0].conflict_type == "cross_check_mismatch"
    assert result.conflicts[0].resolved is False
