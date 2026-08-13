import copy
from datetime import datetime, timezone
from pathlib import Path

import pytest


CSP = "default-src 'none'; style-src 'unsafe-inline'; img-src data:"


def write_html(path, body, *, csp=CSP):
    csp_meta = (
        f'<meta http-equiv="Content-Security-Policy" content="{csp}">'
        if csp is not None
        else ""
    )
    path.write_text(
        '<!doctype html><html lang="en"><head>'
        f"{csp_meta}<style>body {{ color: #111; }}</style>"
        f"<title>Test report</title></head><body>"
        f"<main><h1>Test report</h1>{body}</main></body></html>",
        encoding="utf-8",
    )


def add_scenario(
    valid_report, markdown="A bounded synthetic pathway.", *, thaw=True
):
    from ashare_ai_agent.mirofish_client import PINNED_MIROFISH_COMMIT
    from ashare_ai_agent.scenario_contract import normalize_scenario, thaw_scenario
    from ashare_ai_agent.scenario_seed import build_seed

    generated_at = datetime(2026, 7, 29, 1, 2, 3, tzinfo=timezone.utc)
    evidence_hash = build_seed(
        valid_report, generated_at=generated_at
    ).evidence_hash
    scenario = normalize_scenario(
        valid_report,
        {
            "content": {
                "markdown": markdown,
                "supporting_mechanisms": ["Demand remains resilient."],
                "opposing_mechanisms": ["Input costs rise."],
                "observable_triggers": ["A filed report confirms demand."],
                "invalidation_conditions": ["The cited demand evidence reverses."],
            }
        },
        mirofish_commit=PINNED_MIROFISH_COMMIT,
        evidence_hash=evidence_hash,
        generated_at=generated_at,
        task_ids={"simulation": "task-1"},
        model={"name": "test-model"},
        resource_limits={"max_agents": 8},
    )
    valid_report["scenario"] = thaw_scenario(scenario) if thaw else scenario


def test_render_html_writes_valid_report(valid_report, tmp_path):
    from ashare_ai_agent.report import render_html

    output = tmp_path / "nested" / "report.html"

    result = render_html(valid_report, output)

    assert result == output
    assert output.is_file()
    assert "600000.SH" in output.read_text(encoding="utf-8")


def test_unverified_html_is_visibly_labeled_in_plain_chinese(valid_report, tmp_path):
    from ashare_ai_agent.report import render_html

    valid_report["verification"]["not_independently_verified"] = True
    valid_report["validation_rounds"][0]["status"] = "warn"
    valid_report["conclusion"].update(
        status="verified_with_limits",
        confidence="medium",
        confidence_reason="这些资料还没有经过独立来源核对。",
    )
    output = tmp_path / "unverified.html"

    render_html(valid_report, output)

    html = output.read_text(encoding="utf-8")
    assert "资料尚未完成独立核对" in html
    assert "这些内容只能用来了解研究方法" in html
    assert "NOT INDEPENDENTLY VERIFIED" not in html
    assert "synthetic demonstration" not in html


def test_report_uses_plain_chinese_and_explains_stock_terms(valid_report, tmp_path):
    from ashare_ai_agent.report import render_html

    output = tmp_path / "plain-language-report.html"

    render_html(valid_report, output)

    html = output.read_text(encoding="utf-8")
    for expected in (
        "研究结论",
        "数据截止时间",
        "已收盘",
        "三轮资料核对",
        "来源和数据时间",
        "多来源核对",
        "风险和计算复核",
        "资料核对通过",
        "把握一般",
        "数据新鲜度（数据距离本报告时间有多久）",
        "看涨因素（可能支持股价上涨的情况）",
        "看跌因素（可能导致股价下跌的情况）",
        "估值（判断当前股价相对公司盈利和资产是偏高还是偏低）",
        "仅用于研究，不会连接券商或提交订单",
    ):
        assert expected in html

    for internal_term in (
        "provenance_freshness",
        "cross_source_consistency",
        "risk_calculation_review",
        "provider_derived",
        "verified_with_limits",
        "insufficient_data",
        "research_only",
        "synthesized_scenario",
        "UZI Task 5",
        "investor panel",
        "native complete HTML",
    ):
        assert internal_term not in html


def test_insufficient_data_is_explained_without_internal_code(valid_report, tmp_path):
    from ashare_ai_agent.report import render_html

    valid_report["validation_rounds"][0]["status"] = "fail"
    valid_report["conclusion"].update(
        status="insufficient_data",
        confidence="insufficient",
        summary="关键资料仍有缺口。",
        confidence_reason="缺少可相互核对的数据。",
    )
    output = tmp_path / "insufficient-data-report.html"

    render_html(valid_report, output)

    html = output.read_text(encoding="utf-8")
    assert "资料不足，暂时不能判断" in html
    assert "无法形成可靠判断" in html
    assert "未通过" in html
    assert "insufficient_data" not in html


def test_plain_language_filter_does_not_rewrite_stock_codes(valid_report, tmp_path):
    from ashare_ai_agent.report import render_html

    valid_report["conclusion"]["summary"] = "请核对 600000.SH，不要改写股票代码。"
    output = tmp_path / "stock-code-report.html"

    render_html(valid_report, output)

    html = output.read_text(encoding="utf-8")
    assert "请核对 600000.SH，不要改写股票代码。" in html


def test_report_template_is_package_resource_and_not_repo_relative(
    valid_report, tmp_path, monkeypatch
):
    from importlib import resources

    import ashare_ai_agent.report as report_module

    template = resources.files("ashare_ai_agent").joinpath(
        "templates", "report.html"
    )
    assert template.is_file()

    isolated_module = tmp_path / "installed" / "ashare_ai_agent" / "report.py"
    monkeypatch.setattr(report_module, "__file__", str(isolated_module))
    output = tmp_path / "isolated-report.html"

    report_module.render_html(valid_report, output)

    assert output.is_file()


def test_report_is_self_contained_escaped_and_complete(valid_report, tmp_path):
    from ashare_ai_agent.report import render_html

    dangerous_text = '<script>alert("xss")</script>'
    valid_report["risk"]["key_risks"][0] = dangerous_text
    before = copy.deepcopy(valid_report)
    output = tmp_path / "report.html"

    render_html(valid_report, output)

    html = output.read_text(encoding="utf-8")
    assert "&lt;script&gt;alert" in html
    assert "<script" not in html.casefold()
    assert (
        "default-src 'none'; style-src 'unsafe-inline'; img-src data:" in html
    )
    for forbidden in ("<link", "<iframe", "<form", 'src="http', "url(http"):
        assert forbidden not in html.casefold()
    for expected in (
        "Test A-Share Company",
        "600000.SH",
        "2026-07-24T15:00:00+08:00",
        "已收盘",
        "来源和数据时间",
        "多来源核对",
        "风险和计算复核",
        "Test Provider A",
        "看涨因素",
        "看跌因素",
        "Research value falls by at least 15%",
        "Test evidence becomes inconsistent",
        "资料核对通过",
        "把握一般",
        "尚未解决的数据缺口",
        "目前没有列出数据缺口",
        "仅用于研究，不会连接券商或提交订单",
    ):
        assert expected in html
    assert "synthesized_scenario" not in html
    assert "research_only" not in html
    assert "UZI Task 5" not in html
    assert valid_report == before


def test_rendered_report_has_accessible_document_and_table_semantics(
    valid_report, tmp_path
):
    from ashare_ai_agent.report import render_html

    output = tmp_path / "accessible-report.html"

    render_html(valid_report, output)

    html = output.read_text(encoding="utf-8")
    assert '<html lang="zh-CN">' in html
    assert html.count("<main>") == 1
    assert html.count("<h1>") == 1
    assert html.count("<caption>") == 2
    assert 'scope="col"' in html


@pytest.mark.parametrize(
    ("document", "message"),
    [
        (
            "<!doctype html><html><head>"
            f'<meta http-equiv="Content-Security-Policy" content="{CSP}">'
            "<title>Report</title></head><body>"
            "<main><h1>Report</h1></main></body></html>",
            "html lang",
        ),
        (
            '<!doctype html><html lang="en"><head>'
            f'<meta http-equiv="Content-Security-Policy" content="{CSP}">'
            "</head><body><main><h1>Report</h1></main></body></html>",
            "title",
        ),
        (
            '<!doctype html><html lang="en"><head>'
            f'<meta http-equiv="Content-Security-Policy" content="{CSP}">'
            "<title>Report</title></head><body><h1>Report</h1></body></html>",
            "main",
        ),
        (
            '<!doctype html><html lang="en"><head>'
            f'<meta http-equiv="Content-Security-Policy" content="{CSP}">'
            "<title>Report</title></head><body><main><h2>Report</h2>"
            "</main></body></html>",
            "h1",
        ),
        (
            '<!doctype html><html lang="en"><head>'
            f'<meta http-equiv="Content-Security-Policy" content="{CSP}">'
            "<title>Report</title></head><body><main><h1>Report</h1>"
            "<h3>Skipped level</h3></main></body></html>",
            "heading levels",
        ),
        (
            '<!doctype html><html lang="en"><head>'
            f'<meta http-equiv="Content-Security-Policy" content="{CSP}">'
            "<title>Report</title></head><body><main><h2>Section</h2>"
            "<h1>Report</h1></main></body></html>",
            "h1 must be the first heading",
        ),
    ],
)
def test_validate_html_rejects_missing_document_accessibility(
    tmp_path, document, message
):
    from ashare_ai_agent.report import ReportFailed, validate_html

    path = tmp_path / "inaccessible-document.html"
    path.write_text(document, encoding="utf-8")

    with pytest.raises(ReportFailed, match=message):
        validate_html(path)


def test_validate_html_accepts_nested_heading_and_caption_text(tmp_path):
    from ashare_ai_agent.report import validate_html

    path = tmp_path / "nested-accessible-text.html"
    write_html(
        path,
        '<h2><span>Evidence</span></h2><table>'
        '<caption><strong>Source evidence</strong></caption>'
        '<thead><tr><th scope="COLGROUP">Sources</th></tr></thead>'
        '<tbody><tr><td>Example</td></tr></tbody></table>',
    )

    validate_html(path)


def test_validate_html_rejects_unsupported_language_tag_syntax(tmp_path):
    from ashare_ai_agent.report import ReportFailed, validate_html

    path = tmp_path / "unsupported-language-tag.html"
    write_html(path, "<p>Example</p>")
    html = path.read_text(encoding="utf-8").replace('lang="en"', 'lang="en-1"')
    path.write_text(html, encoding="utf-8")

    with pytest.raises(ReportFailed, match="language-tag syntax"):
        validate_html(path)


@pytest.mark.parametrize(
    ("table", "message"),
    [
        (
            "<table><thead><tr><th scope=\"col\">Name</th></tr></thead>"
            "<tbody><tr><td>Example</td></tr></tbody></table>",
            "caption",
        ),
        (
            "<table><caption>Evidence</caption><thead><tr><th>Name</th></tr>"
            "</thead><tbody><tr><td>Example</td></tr></tbody></table>",
            "scope",
        ),
    ],
)
def test_validate_html_rejects_inaccessible_table_semantics(
    tmp_path, table, message
):
    from ashare_ai_agent.report import ReportFailed, validate_html

    path = tmp_path / "inaccessible-table.html"
    write_html(path, table)

    with pytest.raises(ReportFailed, match=message):
        validate_html(path)


def test_validate_html_rejects_image_without_nonblank_alt(tmp_path):
    from ashare_ai_agent.report import ReportFailed, validate_html

    path = tmp_path / "image-without-alt.html"
    write_html(path, '<img src="data:image/png;base64,iVBORw0KGgo=" alt="">')

    with pytest.raises(ReportFailed, match="alt"):
        validate_html(path)


@pytest.mark.parametrize(
    "dangerous",
    [
        "<ScRiPt>alert(1)</sCrIpT>",
        '<link rel="stylesheet" href="https://evil.example/a.css">',
        '<img src="https://evil.example/pixel.png" alt="x">',
        "<iframe srcdoc='<script>alert(1)</script>'></iframe>",
        '<form action="https://evil.example"><button>send</button></form>',
        '<meta http-equiv="refresh" content="0;url=https://evil.example">',
        '<p OnClick="alert(1)">click</p>',
        '<a href="JaVaScRiPt&#58;alert(1)">click</a>',
        '<object data="https://evil.example/x"></object>',
        '<base href="https://evil.example/">',
        '<svg><a href="https://evil.example/">x</a></svg>',
        '<style>@import "https://evil.example/a.css";</style>',
        '<style>p { background: url(https://evil.example/x.png); }</style>',
        '<img src="data:image/svg+xml,<svg onload=alert(1)>" alt="x">',
    ],
)
def test_validate_html_rejects_active_or_remote_content(tmp_path, dangerous):
    from ashare_ai_agent.errors import AshareAgentError, ExitCode
    from ashare_ai_agent.report import ReportFailed, validate_html

    path = tmp_path / "unsafe.html"
    write_html(path, dangerous)

    with pytest.raises(ReportFailed) as exc_info:
        validate_html(path)

    assert isinstance(exc_info.value, AshareAgentError)
    assert exc_info.value.exit_code == ExitCode.REPORT_FAILED


@pytest.mark.parametrize("csp", [None, "default-src *", "script-src 'none'"])
def test_validate_html_requires_offline_csp(tmp_path, csp):
    from ashare_ai_agent.report import ReportFailed, validate_html

    path = tmp_path / "bad-csp.html"
    write_html(path, "<p>safe</p>", csp=csp)

    with pytest.raises(ReportFailed):
        validate_html(path)


@pytest.mark.parametrize(
    "css",
    [
        'p { background: image-set("https://evil.example/pixel.png" 1x); }',
        'p { background: -WEBKIT-IMAGE-SET ( "HTTP://evil.example/a.png" 1x); }',
        'p { background: src/**/(https://evil.example/a.png); }',
        'p { content: "HtTpS /**/ : //evil.example/pixel.png"; }',
    ],
)
def test_validate_html_rejects_remote_css_loading_variants(tmp_path, css):
    from ashare_ai_agent.report import ReportFailed, validate_html

    path = tmp_path / "remote-css.html"
    write_html(path, f"<style>{css}</style>")

    with pytest.raises(ReportFailed):
        validate_html(path)


@pytest.mark.parametrize(
    "document",
    [
        (
            "<!doctype html><html><head></head><body>"
            f'<meta http-equiv="Content-Security-Policy" content="{CSP}">'
            "<p>late</p></body></html>"
        ),
        (
            "<!doctype html><html><head><style>p { color: #111; }</style>"
            f'<meta http-equiv="Content-Security-Policy" content="{CSP}">'
            "</head><body><p>late</p></body></html>"
        ),
    ],
)
def test_validate_html_requires_csp_in_head_before_style_and_body(
    tmp_path, document
):
    from ashare_ai_agent.report import ReportFailed, validate_html

    path = tmp_path / "late-csp.html"
    path.write_text(document, encoding="utf-8")

    with pytest.raises(ReportFailed):
        validate_html(path)


@pytest.mark.parametrize(
    "document",
    [
        pytest.param(
            "<!doctype html><html><head>"
            f'<meta http-equiv="Content-Security-Policy" content="{CSP}">'
            "</head><body><![CDATA[safe-placeholder]]></body></html>",
            id="marked-section",
        ),
        pytest.param(
            "<!doctype html><html><head>"
            f'<meta http-equiv="Content-Security-Policy" content="{CSP}">'
            "</head><body><!bogus safe-placeholder></body></html>",
            id="unknown-declaration",
        ),
        pytest.param(
            "<!doctype html><html><head>"
            f'<meta http-equiv="Content-Security-Policy" content="{CSP}">'
            "</head><head></head><body><p>safe</p></body></html>",
            id="duplicate-head",
        ),
    ],
)
def test_validate_html_rejects_html5_parse_errors(tmp_path, document):
    from ashare_ai_agent.report import ReportFailed, validate_html

    path = tmp_path / "html5-parse-error.html"
    path.write_text(document, encoding="utf-8")

    with pytest.raises(ReportFailed):
        validate_html(path)


def test_validate_html_allows_https_anchors_and_png_data_images(tmp_path):
    from ashare_ai_agent.report import validate_html

    path = tmp_path / "safe.html"
    write_html(
        path,
        '<a href="https://source.example/evidence" rel="noreferrer">source</a>'
        '<img src="data:image/png;base64,iVBORw0KGgo=" alt="chart">',
    )

    assert validate_html(path) == path


def test_render_html_validates_and_visually_separates_scenario(valid_report, tmp_path):
    from ashare_ai_agent.report import render_html

    add_scenario(valid_report, '<b onclick="alert(1)">bounded pathway</b>')
    before = copy.deepcopy(valid_report)
    base_conclusion = copy.deepcopy(valid_report["conclusion"])
    output = tmp_path / "scenario.html"

    render_html(valid_report, output)

    html = output.read_text(encoding="utf-8")
    assert 'class="scenario"' in html
    assert "补充情景" in html
    assert "这是用于帮助理解风险的假设情况，不代表发生概率" in html
    assert "synthesized_scenario" not in html
    assert "&lt;b onclick=" in html
    assert "Fixture-only evidence passes the deterministic contract." in html
    assert valid_report["conclusion"] == base_conclusion
    assert valid_report == before


def test_render_html_accepts_normalized_immutable_scenario(valid_report, tmp_path):
    from ashare_ai_agent.report import render_html

    add_scenario(valid_report, thaw=False)
    output = tmp_path / "immutable-scenario.html"

    render_html(valid_report, output)

    html = output.read_text(encoding="utf-8")
    assert "补充情景" in html
    assert "synthesized_scenario" not in html


def test_invalid_base_contract_is_rejected_before_invalid_scenario(
    valid_report, tmp_path
):
    from ashare_ai_agent.evidence import EvidenceRejected
    from ashare_ai_agent.report import render_html

    valid_report.pop("instrument")
    valid_report["scenario"] = {}

    with pytest.raises(EvidenceRejected):
        render_html(valid_report, tmp_path / "report.html")


@pytest.mark.parametrize(
    ("path", "value"),
    [
        (("type",), "forecast"),
        (("not_probability",), False),
        (("not_probability",), 1),
        (("audit", "base_confidence"), "high"),
        (("content", "markdown"), "probability is 90%"),
    ],
)
def test_render_html_rejects_invalid_scenario(valid_report, tmp_path, path, value):
    from ashare_ai_agent.report import render_html
    from ashare_ai_agent.scenario_contract import ScenarioRejected

    add_scenario(valid_report)
    target = valid_report["scenario"]
    for key in path[:-1]:
        target = target[key]
    target[path[-1]] = value
    output = tmp_path / "invalid-scenario.html"

    with pytest.raises(ScenarioRejected):
        render_html(valid_report, output)

    assert not output.exists()


def test_render_failure_uses_public_error_and_leaves_no_output(valid_report, tmp_path):
    from ashare_ai_agent.errors import AshareAgentError, ExitCode
    from ashare_ai_agent.report import ReportFailed, render_html

    blocking_file = tmp_path / "not-a-directory"
    blocking_file.write_text("block", encoding="utf-8")
    output = blocking_file / "report.html"

    with pytest.raises(ReportFailed) as exc_info:
        render_html(valid_report, output)

    assert isinstance(exc_info.value, AshareAgentError)
    assert exc_info.value.exit_code == ExitCode.REPORT_FAILED
    assert not output.exists()


def test_validation_failure_does_not_publish_or_leave_temporary_file(
    valid_report, tmp_path, monkeypatch
):
    import ashare_ai_agent.report as report_module

    output = tmp_path / "report.html"
    validated_paths = []

    def reject(path):
        validated_paths.append(path)
        raise report_module.ReportFailed("test rejection")

    monkeypatch.setattr(report_module, "validate_html", reject)

    with pytest.raises(report_module.ReportFailed):
        report_module.render_html(valid_report, output)

    assert validated_paths
    assert validated_paths[0] != output
    assert not output.exists()
    assert list(tmp_path.glob("*.tmp")) == []


def test_temporary_write_failure_cleans_file_and_preserves_existing_output(
    valid_report, tmp_path, monkeypatch
):
    import ashare_ai_agent.report as report_module

    real_named_temporary_file = report_module.NamedTemporaryFile
    created_paths = []

    class FailingTemporary:
        def __init__(self, *args, **kwargs):
            self._handle = real_named_temporary_file(*args, **kwargs)
            self.name = self._handle.name

        def __enter__(self):
            created_paths.append(Path(self.name))
            return self

        def write(self, value):
            raise OSError("injected write failure")

        def __exit__(self, *args):
            self._handle.close()

    monkeypatch.setattr(report_module, "NamedTemporaryFile", FailingTemporary)
    output = tmp_path / "report.html"
    output.write_text("existing report", encoding="utf-8")

    with pytest.raises(report_module.ReportFailed):
        report_module.render_html(valid_report, output)

    assert output.read_text(encoding="utf-8") == "existing report"
    assert created_paths
    assert all(not path.exists() for path in created_paths)
