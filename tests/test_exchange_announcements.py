import hashlib
import json
from dataclasses import replace
from datetime import date
from urllib.parse import parse_qsl

import httpx
import pytest

from ashare_ai_agent.exchange_announcements import (
    AnnouncementRecord,
    ExchangeAnnouncementClient,
    PdfDocument,
    parse_bse_jsonp,
)
from ashare_ai_agent.source_contract import SourceFailure


def sse_payload(
    *,
    page=1,
    page_count=1,
    total=1,
    records=None,
    success=True,
):
    if records is None:
        records = [
            {
                "BULLETIN_ID": f"SSE-{page}",
                "SECURITY_CODE": "600519",
                "SECURITY_NAME": "Test Issuer",
                "TITLE": "2025 Annual Report",
                "SSEDATE": "2026-03-31",
                "BULLETIN_TYPE": "annual_report",
                "PDF_URL": (
                    "/disclosure/listedinfo/announcement/c/new/"
                    f"2026-03-31/600519_{page}.pdf"
                ),
            }
        ]
    return {
        "success": success,
        "pageHelp": {"pageNo": page, "pageCount": page_count, "total": total},
        "result": records,
    }


def test_sse_page_uses_required_headers_and_one_based_coupled_paging():
    requests = []

    def handler(request):
        requests.append(request)
        assert request.method == "GET"
        assert request.url.host == "query.sse.com.cn"
        assert request.headers["referer"] == "https://www.sse.com.cn/"
        assert request.url.params["pageHelp.pageNo"] == "1"
        assert request.url.params["pageHelp.beginPage"] == "1"
        return httpx.Response(
            200,
            headers={"content-type": "application/json"},
            json=sse_payload(page_count=2, total=2),
        )

    client = ExchangeAnnouncementClient(
        transport=httpx.MockTransport(handler), sleep=lambda seconds: None
    )
    page = client.fetch_sse_page(
        "600519.SH", start=date(2025, 8, 1), end=date(2026, 8, 1), page=1
    )
    client.close()

    assert page.page_number == 1
    assert page.total_pages == 2
    assert page.total_records == 2
    assert page.records[0].pdf_url.startswith("https://static.sse.com.cn/")
    assert len(page.raw_hash) == 64
    assert len(requests) == 1


def test_sse_accepts_current_shape_without_success_flag():
    payload = sse_payload()
    payload.pop("success")
    with ExchangeAnnouncementClient(
        transport=httpx.MockTransport(
            lambda request: httpx.Response(
                200,
                headers={"content-type": "application/json"},
                json=payload,
            )
        )
    ) as client:
        page = client.fetch_sse_page(
            "600519.SH",
            start=date(2025, 8, 1),
            end=date(2026, 8, 1),
            page=1,
        )

    assert page.total_records == 1


def test_sse_accepts_current_statement_fields_without_inventing_issuer_name():
    payload = {
        "pageHelp": {"pageNo": 1, "pageCount": 1, "total": 1},
        "result": [
            {
                "security_Code": "600519",
                "title": "Current statement",
                "SSEDate": "2026-07-18",
                "bulletin_Type": "other",
                "URL": (
                    "/disclosure/listedinfo/announcement/c/new/"
                    "2026-07-18/600519_current.pdf"
                ),
            }
        ],
    }
    with ExchangeAnnouncementClient(
        transport=httpx.MockTransport(
            lambda request: httpx.Response(
                200,
                headers={"content-type": "application/json"},
                json=payload,
            )
        )
    ) as client:
        page = client.fetch_sse_page(
            "600519.SH",
            start=date(2025, 8, 1),
            end=date(2026, 8, 1),
            page=1,
        )

    assert page.records[0].issuer_name is None
    assert page.records[0].announcement_id.startswith("sse-")
    assert page.records[0].category == "other"


def test_sse_omits_unreported_optional_issuer_name_from_observation_values():
    payload = {
        "pageHelp": {"pageNo": 1, "pageCount": 1, "total": 1},
        "result": [
            {
                "security_Code": "600519",
                "title": "Current statement",
                "SSEDate": "2026-07-18",
                "bulletin_Type": "other",
                "URL": (
                    "/disclosure/listedinfo/announcement/c/new/"
                    "2026-07-18/600519_current.pdf"
                ),
            }
        ],
    }
    with ExchangeAnnouncementClient(
        transport=httpx.MockTransport(
            lambda request: httpx.Response(
                200,
                headers={"content-type": "application/json"},
                json=payload,
            )
        )
    ) as client:
        dataset = client.collect_sse(
            "600519.SH",
            start=date(2025, 8, 1),
            end=date(2026, 8, 1),
        )

    assert "issuer_name" not in dataset.observations[0].values


def test_sse_annual_query_uses_official_regular_report_filter():
    def handler(request):
        assert request.url.path.endswith("/queryCompanyBulletin.do")
        assert request.url.params["securityType"] == (
            "0101,120100,020100,020200,120200"
        )
        assert request.url.params["reportType2"] == "DQBG"
        assert request.url.params["reportType"] == "YEARLY"
        assert request.url.params["pageHelp.pageSize"] == "25"
        return httpx.Response(
            200,
            headers={"content-type": "application/json"},
            json=sse_payload(),
        )

    with ExchangeAnnouncementClient(
        transport=httpx.MockTransport(handler)
    ) as client:
        page = client.fetch_sse_page(
            "600519.SH",
            start=date(2020, 1, 1),
            end=date(2026, 8, 1),
            page=1,
            annual_only=True,
        )

    assert page.page_size == 25


@pytest.mark.parametrize(
    "payload",
    [
        sse_payload(success=False, records=[]),
        sse_payload(page=2, page_count=2, total=1, records=[]),
        sse_payload(page=1, page_count=1, total=1, records=[]),
        sse_payload(
            records=[
                {
                    **sse_payload()["result"][0],
                    "SECURITY_CODE": "600000",
                }
            ]
        ),
        sse_payload(
            records=[
                {
                    **sse_payload()["result"][0],
                    "PDF_URL": "https://evil.invalid/report.pdf",
                }
            ]
        ),
    ],
    ids=("false-success", "page-mismatch", "false-empty", "wrong-code", "wrong-pdf-host"),
)
def test_sse_application_and_identity_violations_fail_closed(payload):
    transport = httpx.MockTransport(
        lambda request: httpx.Response(
            200, headers={"content-type": "application/json"}, json=payload
        )
    )
    with ExchangeAnnouncementClient(transport=transport) as client:
        with pytest.raises(SourceFailure):
            client.fetch_sse_page(
                "600519.SH",
                start=date(2025, 8, 1),
                end=date(2026, 8, 1),
                page=1,
            )


def test_sse_403_is_not_retried():
    calls = []

    def handler(request):
        calls.append(request)
        return httpx.Response(403)

    with ExchangeAnnouncementClient(
        transport=httpx.MockTransport(handler), sleep=lambda seconds: None
    ) as client:
        with pytest.raises(SourceFailure) as exc_info:
            client.fetch_sse_page(
                "600519.SH",
                start=date(2025, 8, 1),
                end=date(2026, 8, 1),
                page=1,
            )
    assert exc_info.value.code == "permission_denied"
    assert len(calls) == 1


def test_sse_retry_is_bounded_for_retryable_status():
    statuses = iter((503, 503, 200))
    sleeps = []
    clock = [0.0]

    def sleep(seconds):
        sleeps.append(seconds)
        clock[0] += seconds

    def handler(request):
        status = next(statuses)
        if status != 200:
            return httpx.Response(status)
        return httpx.Response(
            200,
            headers={"content-type": "application/json"},
            json=sse_payload(),
        )

    with ExchangeAnnouncementClient(
        transport=httpx.MockTransport(handler),
        monotonic=lambda: clock[0],
        sleep=sleep,
    ) as client:
        page = client.fetch_sse_page(
            "600519.SH",
            start=date(2025, 8, 1),
            end=date(2026, 8, 1),
            page=1,
        )
    assert page.total_records == 1
    assert len(sleeps) <= 4
    assert sum(sleeps) >= 2.0


def test_collect_sse_repeated_page_fingerprint_is_truncated():
    def handler(request):
        requested_page = int(request.url.params["pageHelp.pageNo"])
        payload = sse_payload(page=requested_page, page_count=2, total=2)
        payload["result"][0]["BULLETIN_ID"] = "SSE-duplicate"
        return httpx.Response(
            200,
            headers={"content-type": "application/json"},
            json=payload,
        )

    with ExchangeAnnouncementClient(
        transport=httpx.MockTransport(handler), sleep=lambda seconds: None
    ) as client:
        dataset = client.collect_sse(
            "600519.SH", start=date(2025, 8, 1), end=date(2026, 8, 1)
        )

    assert dataset.coverage.truncated is True
    assert dataset.coverage.complete is False
    assert {gap.code for gap in dataset.gaps} == {"truncated"}


def szse_payload(*, total=1, records=None):
    if records is None:
        records = [
            {
                "id": "SZSE-1",
                "secCode": ["000858"],
                "secName": ["Test Issuer"],
                "title": "2025 Annual Report",
                "publishTime": "2026-03-31 18:00:00",
                "catalogName": "annual_report",
                "attachPath": "/disc/disk03/finalpage/2026-03-31/SZSE-1.PDF",
            }
        ]
    return {"announceCount": total, "data": records}


def test_szse_page_posts_json_and_validates_announce_count():
    def handler(request):
        assert request.method == "POST"
        assert request.url == httpx.URL(
            "https://www.szse.cn/api/disc/announcement/annList"
        )
        assert request.headers["content-type"].startswith("application/json")
        assert request.headers["referer"] == "https://www.szse.cn/"
        assert request.content
        assert json.loads(request.content) == {
            "seDate": ["2025-08-01", "2026-08-01"],
            "stock": ["000858"],
            "channelCode": ["listedNotice_disc"],
            "pageSize": 50,
            "pageNum": 1,
        }
        return httpx.Response(
            200,
            headers={"content-type": "application/json"},
            json=szse_payload(),
        )

    with ExchangeAnnouncementClient(
        transport=httpx.MockTransport(handler), sleep=lambda seconds: None
    ) as client:
        page = client.fetch_szse_page(
            "000858.SZ",
            start=date(2025, 8, 1),
            end=date(2026, 8, 1),
            page=1,
        )
    assert page.total_records == 1
    assert page.total_pages == 1
    assert page.records[0].pdf_url.startswith("https://disc.static.szse.cn/")


def test_szse_annual_query_uses_official_annual_report_category():
    def handler(request):
        assert json.loads(request.content)["bigCategoryId"] == ["010301"]
        return httpx.Response(
            200,
            headers={"content-type": "application/json"},
            json=szse_payload(),
        )

    with ExchangeAnnouncementClient(
        transport=httpx.MockTransport(handler)
    ) as client:
        page = client.fetch_szse_page(
            "000858.SZ",
            start=date(2020, 1, 1),
            end=date(2026, 8, 1),
            page=1,
            annual_only=True,
        )

    assert page.total_records == 1


def test_szse_uses_current_category_identifier_when_catalog_name_is_absent():
    record = dict(szse_payload()["data"][0])
    record.pop("catalogName")
    record["bigCategoryId"] = "listed_notice"
    with ExchangeAnnouncementClient(
        transport=httpx.MockTransport(
            lambda request: httpx.Response(
                200,
                headers={"content-type": "application/json"},
                json=szse_payload(records=[record]),
            )
        )
    ) as client:
        page = client.fetch_szse_page(
            "000858.SZ",
            start=date(2025, 8, 1),
            end=date(2026, 8, 1),
            page=1,
        )

    assert page.records[0].category == "listed_notice"


def test_szse_uses_fixed_channel_when_response_has_no_category():
    record = dict(szse_payload()["data"][0])
    record.pop("catalogName")
    with ExchangeAnnouncementClient(
        transport=httpx.MockTransport(
            lambda request: httpx.Response(
                200,
                headers={"content-type": "application/json"},
                json=szse_payload(records=[record]),
            )
        )
    ) as client:
        page = client.fetch_szse_page(
            "000858.SZ",
            start=date(2025, 8, 1),
            end=date(2026, 8, 1),
            page=1,
        )

    assert page.records[0].category == "listedNotice_disc"


def test_szse_computes_pages_from_current_fifty_record_limit():
    records = []
    for index in range(50):
        record = dict(szse_payload()["data"][0])
        record["id"] = f"SZSE-{index}"
        records.append(record)
    with ExchangeAnnouncementClient(
        transport=httpx.MockTransport(
            lambda request: httpx.Response(
                200,
                headers={"content-type": "application/json"},
                json=szse_payload(total=101, records=records),
            )
        )
    ) as client:
        page = client.fetch_szse_page(
            "000858.SZ",
            start=date(2025, 8, 1),
            end=date(2026, 8, 1),
            page=1,
        )

    assert page.page_size == 50
    assert page.total_pages == 3


@pytest.mark.parametrize(
    ("headers", "payload"),
    [
        ({"content-type": "text/html"}, b"<html>busy</html>"),
        (
            {"content-type": "application/json"},
            b'{"announceCount":1,"data":[]}',
        ),
        (
            {"content-type": "application/json"},
            b'{"announceCount":1,"data":[{"id":"SZSE-1","secCode":["000001"],"secName":["Other"],"title":"Report","publishTime":"2026-03-31 18:00:00","catalogName":"annual_report","attachPath":"/disc/test.pdf"}]}',
        ),
    ],
    ids=("html", "false-empty", "wrong-code"),
)
def test_szse_policy_violations_fail_closed(headers, payload):
    with ExchangeAnnouncementClient(
        transport=httpx.MockTransport(
            lambda request: httpx.Response(200, headers=headers, content=payload)
        )
    ) as client:
        with pytest.raises(SourceFailure):
            client.fetch_szse_page(
                "000858.SZ",
                start=date(2025, 8, 1),
                end=date(2026, 8, 1),
                page=1,
            )


def test_szse_rejects_page_beyond_computed_total():
    with ExchangeAnnouncementClient(
        transport=httpx.MockTransport(
            lambda request: httpx.Response(
                200,
                headers={"content-type": "application/json"},
                json=szse_payload(total=1),
            )
        )
    ) as client:
        with pytest.raises(SourceFailure):
            client.fetch_szse_page(
                "000858.SZ",
                start=date(2025, 8, 1),
                end=date(2026, 8, 1),
                page=2,
            )


def test_collect_szse_requires_accumulated_count_to_match_total():
    with ExchangeAnnouncementClient(
        transport=httpx.MockTransport(
            lambda request: httpx.Response(
                200,
                headers={"content-type": "application/json"},
                json=szse_payload(total=2),
            )
        ),
        sleep=lambda seconds: None,
    ) as client:
        dataset = client.collect_szse(
            "000858.SZ", start=date(2025, 8, 1), end=date(2026, 8, 1)
        )
    assert dataset.coverage.complete is False
    assert dataset.coverage.truncated is True


def bse_payload(*, number=0, total=1, pages=1, records=None):
    if records is None:
        records = [
            {
                "announcementId": "BSE-1",
                "companyCode": "920670",
                "oldCompanyCode": "830670",
                "companyName": "Test Issuer",
                "disclosureTitle": "2025 Annual Report",
                "disclosureTime": "2026-03-31",
                "destFilePath": "/disclosure/2026/03/BSE-1.pdf",
                "announcementType": "annual_report",
            }
        ]
    return {
        "number": number,
        "size": 20,
        "totalElements": total,
        "totalPages": pages,
        "content": records,
    }


def test_bse_seeds_then_posts_zero_based_jsonp():
    calls = []

    def handler(request):
        calls.append(request)
        if request.method == "GET":
            assert request.url == httpx.URL(
                "https://www.bse.cn/disclosure/announcement.html"
            )
            return httpx.Response(
                200,
                headers={
                    "set-cookie": "JSESSIONID=test; Path=/; Secure",
                    "content-type": "text/html",
                },
                text="ready",
            )
        assert request.method == "POST"
        assert request.url.path == (
            "/disclosureInfoController/companyAnnouncement.do"
        )
        assert request.url.params["callback"] == "jQuery331_ashare_agent"
        assert request.headers["x-requested-with"] == "XMLHttpRequest"
        assert request.headers["referer"] == (
            "https://www.bse.cn/disclosure/announcement.html"
        )
        assert "JSESSIONID=test" in request.headers["cookie"]
        form = dict(parse_qsl(request.content.decode("ascii")))
        assert form["page"] == "0"
        assert form["companyCd"] == "920670"
        assert form["disclosureType[]"] == "5"
        assert form["xxfcbj[]"] == "2"
        assert form["sortfield"] == "xxssdq"
        assert form["sorttype"] == "asc"
        body = "jQuery331_ashare_agent(" + json.dumps(bse_payload()) + ");"
        return httpx.Response(
            200, headers={"content-type": "application/javascript"}, text=body
        )

    with ExchangeAnnouncementClient(
        transport=httpx.MockTransport(handler), sleep=lambda seconds: None
    ) as client:
        page = client.fetch_bse_page(
            "920670.BJ",
            start=date(2025, 8, 1),
            end=date(2026, 8, 1),
            page=0,
        )
    assert [call.method for call in calls] == ["GET", "POST"]
    assert page.page_number == 0
    assert page.records[0].old_codes == ("830670",)


def test_bse_annual_query_uses_official_full_annual_report_subtype():
    calls = []

    def handler(request):
        calls.append(request)
        if request.method == "GET":
            return httpx.Response(
                200, headers={"content-type": "text/html"}, text="ready"
            )
        form = dict(parse_qsl(request.content.decode("ascii")))
        assert form["disclosureSubtype[]"] == "9503-1001"
        body = "jQuery331_ashare_agent(" + json.dumps(bse_payload()) + ");"
        return httpx.Response(
            200, headers={"content-type": "application/javascript"}, text=body
        )

    with ExchangeAnnouncementClient(
        transport=httpx.MockTransport(handler), sleep=lambda seconds: None
    ) as client:
        page = client.fetch_bse_page(
            "920670.BJ",
            start=date(2020, 1, 1),
            end=date(2026, 8, 1),
            page=0,
            annual_only=True,
        )

    assert page.total_records == 1
    assert len(calls) == 2


def test_bse_seed_follows_one_same_host_https_redirect():
    calls = []

    def handler(request):
        calls.append(request)
        if request.url.path == "/disclosure/announcement.html":
            return httpx.Response(
                302,
                headers={"location": "/disclosure/announcement-v2.html"},
            )
        if request.url.path == "/disclosure/announcement-v2.html":
            return httpx.Response(
                200,
                headers={
                    "set-cookie": "JSESSIONID=test; Path=/; Secure",
                    "content-type": "text/html",
                },
                text="ready",
            )
        body = "jQuery331_ashare_agent(" + json.dumps(bse_payload()) + ");"
        return httpx.Response(
            200, headers={"content-type": "application/javascript"}, text=body
        )

    with ExchangeAnnouncementClient(
        transport=httpx.MockTransport(handler), sleep=lambda seconds: None
    ) as client:
        page = client.fetch_bse_page(
            "920670.BJ",
            start=date(2025, 8, 1),
            end=date(2026, 8, 1),
            page=0,
        )

    assert [call.url.path for call in calls] == [
        "/disclosure/announcement.html",
        "/disclosure/announcement-v2.html",
        "/disclosureInfoController/companyAnnouncement.do",
    ]
    assert page.page_number == 0


@pytest.mark.parametrize(
    "location",
    [
        "http://www.bse.cn/disclosure/announcement-v2.html",
        "https://redirect.invalid/disclosure/announcement-v2.html",
    ],
)
def test_bse_seed_rejects_non_https_or_cross_host_redirect(location):
    calls = []

    def handler(request):
        calls.append(request)
        return httpx.Response(302, headers={"location": location})

    with ExchangeAnnouncementClient(
        transport=httpx.MockTransport(handler), sleep=lambda seconds: None
    ) as client:
        with pytest.raises(SourceFailure):
            client.fetch_bse_page(
                "920670.BJ",
                start=date(2025, 8, 1),
                end=date(2026, 8, 1),
                page=0,
            )

    assert len(calls) == 1


def test_bse_seed_redirect_count_is_bounded():
    calls = []

    def handler(request):
        calls.append(request)
        return httpx.Response(
            302,
            headers={"location": f"/disclosure/redirect-{len(calls)}.html"},
        )

    with ExchangeAnnouncementClient(
        transport=httpx.MockTransport(handler), sleep=lambda seconds: None
    ) as client:
        with pytest.raises(SourceFailure):
            client.fetch_bse_page(
                "920670.BJ",
                start=date(2025, 8, 1),
                end=date(2026, 8, 1),
                page=0,
            )

    assert len(calls) == 3


@pytest.mark.parametrize(
    "body",
    [
        "other_callback({});",
        "jQuery331_ashare_agent({});alert(1)",
        "<script>jQuery331_ashare_agent({});</script>",
        "jQuery331_ashare_agent(not-json);",
        " jQuery331_ashare_agent({}) trailing",
    ],
)
def test_bse_rejects_non_exact_jsonp(body):
    with pytest.raises(SourceFailure):
        parse_bse_jsonp(body.encode("utf-8"))


def test_bse_accepts_current_cookie_free_seed_and_exact_list_jsonp():
    calls = []

    def handler(request):
        calls.append(request)
        if request.method == "GET":
            return httpx.Response(
                200, headers={"content-type": "text/html"}, text="ready"
            )
        payload = {
            "listInfo": {
                "number": 0,
                "size": 20,
                "totalElements": 1,
                "totalPages": 1,
                "content": [
                    {
                        "companyCd": "920670",
                        "companyName": "Test Issuer",
                        "disclosureTitle": "Current announcement",
                        "disclosurePostTitle": "",
                        "publishDate": "2026-07-31",
                        "destFilePath": "/disclosure/2026/current.pdf",
                        "xxzrlx": "B",
                    }
                ],
            }
        }
        body = "jQuery331_ashare_agent(" + json.dumps([payload]) + ")"
        return httpx.Response(
            200, headers={"content-type": "text/html"}, text=body
        )

    with ExchangeAnnouncementClient(
        transport=httpx.MockTransport(handler), sleep=lambda seconds: None
    ) as client:
        page = client.fetch_bse_page(
            "920670.BJ",
            start=date(2025, 8, 1),
            end=date(2026, 8, 1),
            page=0,
        )

    assert len(calls) == 2
    assert "cookie" not in calls[1].headers
    assert page.records[0].issuer_name == "Test Issuer"
    assert page.records[0].announcement_id.startswith("bse-")
    assert page.records[0].old_codes == ()


def test_bse_legacy_record_requires_first_party_code_mapping():
    calls = []
    legacy = dict(bse_payload()["content"][0])
    legacy["companyCode"] = "835670"
    legacy.pop("oldCompanyCode")

    def handler(request):
        calls.append(request)
        if request.url.path == "/disclosure/announcement.html":
            return httpx.Response(
                200, headers={"content-type": "text/html"}, text="ready"
            )
        if request.url.path == "/service/code_mapping.html":
            return httpx.Response(
                200,
                headers={"content-type": "text/html"},
                text=(
                    "<table><tr><td>1</td><td>Test Issuer</td>"
                    "<td>2024/01/01</td><td>835670</td>"
                    "<td>920670</td></tr></table>"
                ),
            )
        body = "jQuery331_ashare_agent(" + json.dumps(
            bse_payload(records=[legacy])
        ) + ");"
        return httpx.Response(
            200, headers={"content-type": "application/javascript"}, text=body
        )

    with ExchangeAnnouncementClient(
        transport=httpx.MockTransport(handler), sleep=lambda seconds: None
    ) as client:
        page = client.fetch_bse_page(
            "920670.BJ",
            start=date(2020, 1, 1),
            end=date(2026, 8, 1),
            page=0,
            annual_only=True,
        )

    assert [call.url.path for call in calls] == [
        "/disclosure/announcement.html",
        "/disclosureInfoController/companyAnnouncement.do",
        "/service/code_mapping.html",
    ]
    assert page.records[0].old_codes == ("835670",)


def test_bse_rejects_inconsistent_zero_based_paging():
    def handler(request):
        if request.method == "GET":
            return httpx.Response(
                200,
                headers={
                    "set-cookie": "JSESSIONID=test; Path=/; Secure",
                    "content-type": "text/html",
                },
                text="ready",
            )
        body = "jQuery331_ashare_agent(" + json.dumps(
            bse_payload(number=1, total=1, pages=1)
        ) + ");"
        return httpx.Response(
            200, headers={"content-type": "application/javascript"}, text=body
        )

    with ExchangeAnnouncementClient(
        transport=httpx.MockTransport(handler), sleep=lambda seconds: None
    ) as client:
        with pytest.raises(SourceFailure):
            client.fetch_bse_page(
                "920670.BJ",
                start=date(2025, 8, 1),
                end=date(2026, 8, 1),
                page=0,
            )


def test_collect_bse_preserves_old_code_mapping():
    def handler(request):
        if request.method == "GET":
            return httpx.Response(
                200,
                headers={
                    "set-cookie": "JSESSIONID=test; Path=/; Secure",
                    "content-type": "text/html",
                },
                text="ready",
            )
        body = "jQuery331_ashare_agent(" + json.dumps(bse_payload()) + ");"
        return httpx.Response(
            200, headers={"content-type": "application/javascript"}, text=body
        )

    with ExchangeAnnouncementClient(
        transport=httpx.MockTransport(handler), sleep=lambda seconds: None
    ) as client:
        dataset = client.collect_bse(
            "920670.BJ", start=date(2025, 8, 1), end=date(2026, 8, 1)
        )
    assert dataset.coverage.complete is True
    assert dataset.observations[0].values["old_codes"] == ("830670",)


def announcement_record(*, exchange="SZ", pdf_url=None):
    urls = {
        "SH": "https://static.sse.com.cn/disclosure/test.pdf",
        "SZ": "https://disc.static.szse.cn/disc/test.pdf",
        "BJ": "https://www.bse.cn/disclosure/test.pdf",
    }
    codes = {"SH": "600519.SH", "SZ": "000858.SZ", "BJ": "920670.BJ"}
    return AnnouncementRecord(
        announcement_id=f"{exchange}-1",
        instrument_code=codes[exchange],
        issuer_name="Test Issuer",
        title="2025 Annual Report",
        published_date=date(2026, 3, 31),
        category="annual_report",
        pdf_url=pdf_url or urls[exchange],
        exchange=exchange,
    )


def test_pdf_download_validates_final_host_mime_magic_size_and_hash():
    content = b"%PDF-1.7\nverified test body\n%%EOF\n"
    transport = httpx.MockTransport(
        lambda request: httpx.Response(
            200,
            headers={
                "content-type": "application/pdf",
                "content-length": str(len(content)),
            },
            content=content,
        )
    )
    with ExchangeAnnouncementClient(transport=transport) as client:
        document = client.download_pdf(
            announcement_record(), remaining_bytes=250 * 1024 * 1024
        )
    assert isinstance(document, PdfDocument)
    assert document.sha256 == hashlib.sha256(content).hexdigest()
    assert document.size_bytes == len(content)
    assert document.body == content


def test_sse_pdf_cookie_challenge_is_permission_denied_without_cookie_leak():
    challenge_cookie = "acw_tc=secret-value; path=/; HttpOnly"
    transport = httpx.MockTransport(
        lambda request: httpx.Response(
            200,
            headers={
                "content-type": "text/html; charset=utf-8",
                "set-cookie": challenge_cookie,
            },
            content=b"<html><script>challenge</script></html>",
        )
    )

    with ExchangeAnnouncementClient(transport=transport) as client:
        with pytest.raises(SourceFailure) as exc_info:
            client.download_pdf(
                announcement_record(exchange="SH"), remaining_bytes=100
            )

    assert exc_info.value.code == "permission_denied"
    assert "secret-value" not in str(exc_info.value)
    assert "secret-value" not in str(exc_info.value.to_public_dict())


def test_sse_pdf_cookie_challenge_uses_fixed_official_mirror_without_cookie():
    content = b"%PDF-1.7\nofficial SSE mirror\n%%EOF\n"
    requests = []

    def handler(request):
        requests.append(request)
        if request.url.host == "static.sse.com.cn":
            return httpx.Response(
                200,
                headers={
                    "content-type": "text/html; charset=utf-8",
                    "set-cookie": (
                        "acw_tc=challenge-marker; Domain=.sse.com.cn; "
                        "Path=/; HttpOnly"
                    ),
                },
                content=b"<html><script>challenge</script></html>",
            )
        assert request.url.host == "star.sse.com.cn"
        assert request.url.path == "/disclosure/test.pdf"
        assert "challenge-marker" not in request.headers.get("cookie", "")
        return httpx.Response(
            200,
            headers={
                "content-type": "application/pdf",
                "content-length": str(len(content)),
            },
            content=content,
        )

    with ExchangeAnnouncementClient(
        transport=httpx.MockTransport(handler), sleep=lambda seconds: None
    ) as client:
        document = client.download_pdf(
            announcement_record(exchange="SH"), remaining_bytes=100
        )

    assert [request.url.host for request in requests] == [
        "static.sse.com.cn",
        "star.sse.com.cn",
    ]
    assert document.final_url == "https://star.sse.com.cn/disclosure/test.pdf"
    assert document.sha256 == hashlib.sha256(content).hexdigest()


def test_sse_pdf_challenge_session_remains_permission_denied_without_new_cookie():
    calls = []

    def handler(request):
        calls.append(request)
        headers = {"content-type": "text/html; charset=utf-8"}
        if len(calls) == 1:
            headers["set-cookie"] = "acw_tc=session-marker; path=/; HttpOnly"
        return httpx.Response(200, headers=headers, content=b"<html>challenge</html>")

    failures = []
    with ExchangeAnnouncementClient(transport=httpx.MockTransport(handler)) as client:
        for _ in range(2):
            with pytest.raises(SourceFailure) as exc_info:
                client.download_pdf(
                    announcement_record(exchange="SH"), remaining_bytes=100
                )
            failures.append(exc_info.value.code)

    assert failures == ["permission_denied", "permission_denied"]


@pytest.mark.parametrize(
    ("headers", "content", "remaining", "expected"),
    [
        ({"content-type": "text/html"}, b"<html>challenge</html>", 100, "source_error"),
        ({"content-type": "application/pdf"}, b"<html>challenge</html>", 100, "source_error"),
        ({"content-type": "application/octet-stream"}, b"%PDF-1.7\n", 100, "source_error"),
        (
            {
                "content-type": "application/pdf",
                "content-length": str(50 * 1024 * 1024 + 1),
            },
            b"%PDF-1.7\n",
            250 * 1024 * 1024,
            "truncated",
        ),
        ({"content-type": "application/pdf"}, b"%PDF-1.7\n", 5, "truncated"),
    ],
    ids=("html", "bad-magic", "bad-mime", "declared-too-large", "aggregate-limit"),
)
def test_pdf_rejects_mime_magic_and_size(headers, content, remaining, expected):
    with ExchangeAnnouncementClient(
        transport=httpx.MockTransport(
            lambda request: httpx.Response(200, headers=headers, content=content)
        )
    ) as client:
        with pytest.raises(SourceFailure) as exc_info:
            client.download_pdf(announcement_record(), remaining_bytes=remaining)
    assert exc_info.value.code == expected


def test_pdf_rejects_attachment_host_outside_exchange_allowlist():
    with ExchangeAnnouncementClient(
        transport=httpx.MockTransport(
            lambda request: pytest.fail("network must not be called")
        )
    ) as client:
        with pytest.raises(SourceFailure) as exc_info:
            client.download_pdf(
                announcement_record(pdf_url="https://evil.invalid/test.pdf"),
                remaining_bytes=100,
            )
    assert exc_info.value.code == "identity_mismatch"


@pytest.mark.parametrize(
    "pdf_url",
    [
        "http://static.sse.com.cn/disclosure/test.pdf",
        "https://static.sse.com.cn:444/disclosure/test.pdf",
        "https://user:pass@static.sse.com.cn/disclosure/test.pdf",
    ],
    ids=("http", "nonstandard-port", "userinfo"),
)
def test_pdf_rejects_noncanonical_exchange_origin_before_network(pdf_url):
    with ExchangeAnnouncementClient(
        transport=httpx.MockTransport(
            lambda request: pytest.fail("network must not be called")
        )
    ) as client:
        with pytest.raises(SourceFailure) as exc_info:
            client.download_pdf(
                announcement_record(exchange="SH", pdf_url=pdf_url),
                remaining_bytes=100,
            )
    assert exc_info.value.code == "identity_mismatch"


def test_pdf_403_is_not_retried():
    calls = []

    def handler(request):
        calls.append(request)
        return httpx.Response(403)

    with ExchangeAnnouncementClient(
        transport=httpx.MockTransport(handler), sleep=lambda seconds: None
    ) as client:
        with pytest.raises(SourceFailure):
            client.download_pdf(announcement_record(), remaining_bytes=100)
    assert len(calls) == 1


def test_sse_pdf_403_does_not_use_official_mirror():
    calls = []

    def handler(request):
        calls.append(request)
        return httpx.Response(403)

    with ExchangeAnnouncementClient(
        transport=httpx.MockTransport(handler), sleep=lambda seconds: None
    ) as client:
        with pytest.raises(SourceFailure) as exc_info:
            client.download_pdf(
                announcement_record(exchange="SH"), remaining_bytes=100
            )

    assert exc_info.value.code == "permission_denied"
    assert [request.url.host for request in calls] == ["static.sse.com.cn"]


def test_duplicate_bse_pdf_bodies_have_one_content_hash():
    content = b"%PDF-1.7\nsame body\n%%EOF\n"
    with ExchangeAnnouncementClient(
        transport=httpx.MockTransport(
            lambda request: httpx.Response(
                200, headers={"content-type": "application/pdf"}, content=content
            )
        ),
        sleep=lambda seconds: None,
    ) as client:
        first = client.download_pdf(announcement_record(exchange="BJ"), remaining_bytes=100)
        second = client.download_pdf(
            replace(announcement_record(exchange="BJ"), announcement_id="BJ-2"),
            remaining_bytes=100,
        )
    assert first.sha256 == second.sha256
