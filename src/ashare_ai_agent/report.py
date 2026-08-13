"""Render self-contained HTML research reports."""

from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime
from importlib import resources
import json
from pathlib import Path
import re
from tempfile import NamedTemporaryFile
from urllib.parse import urlsplit
from xml.dom import Node

import html5lib
from html5lib import getTreeBuilder
from html5lib.html5parser import ParseError
from jinja2 import Environment, TemplateError, select_autoescape

from ashare_ai_agent.evidence import EvidenceGate, EvidenceResult
from ashare_ai_agent.errors import AshareAgentError, ExitCode
from ashare_ai_agent.scenario_contract import (
    ScenarioIssue,
    ScenarioRejected,
    normalize_scenario,
    thaw_scenario,
)


class ReportFailed(AshareAgentError):
    exit_code = ExitCode.REPORT_FAILED


_ALLOWED_TAGS = {
    "a",
    "body",
    "br",
    "caption",
    "dd",
    "dl",
    "dt",
    "footer",
    "h1",
    "h2",
    "h3",
    "head",
    "header",
    "html",
    "img",
    "li",
    "main",
    "meta",
    "p",
    "section",
    "span",
    "strong",
    "style",
    "table",
    "tbody",
    "td",
    "th",
    "thead",
    "title",
    "tr",
    "ul",
}
_TAG_ATTRIBUTES = {
    "a": {"href", "rel"},
    "html": {"lang"},
    "img": {"alt", "height", "src", "width"},
    "meta": {"charset", "content", "http-equiv", "name"},
    "td": {"colspan", "rowspan"},
    "th": {"colspan", "rowspan", "scope"},
}
_PNG_DATA_URL = re.compile(
    r"data:image/(?:png|gif|jpeg|webp);base64,[a-z0-9+/]*={0,2}",
    re.IGNORECASE,
)
_LANGUAGE_TAG = re.compile(
    r"[A-Za-z]{2,8}"
    r"(?:-[A-Za-z]{4})?"
    r"(?:-(?:[A-Za-z]{2}|[0-9]{3}))?"
    r"(?:-(?:[A-Za-z0-9]{5,8}|[0-9][A-Za-z0-9]{3}))*\Z"
)
_EXPECTED_CSP = {
    "default-src": ("'none'",),
    "img-src": ("data:",),
    "style-src": ("'unsafe-inline'",),
}
_MISSING = object()


def _plain_copy(value: object) -> object:
    if isinstance(value, Mapping):
        return {key: _plain_copy(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_plain_copy(item) for item in value]
    return value


_DISPLAY_TEXT = {
    "A_SHARE": "A股",
    "BJ": "北京证券交易所",
    "CNY": "人民币",
    "CNY/share": "元/股",
    "SH": "上海证券交易所",
    "SZ": "深圳证券交易所",
    "closed": "已收盘",
    "cross_source_consistency": "多来源核对",
    "fail": "未通过",
    "high": "把握较高",
    "insufficient": "无法形成可靠判断",
    "insufficient_data": "资料不足，暂时不能判断",
    "low": "把握较低",
    "medium": "把握一般",
    "ok": "来源可用",
    "open": "交易中",
    "pass": "通过",
    "provenance_freshness": "来源和数据时间",
    "research_only": "仅用于研究",
    "risk_calculation_review": "风险和计算复核",
    "shares": "股",
    "synthesized_scenario": "补充情景",
    "unadjusted": "未复权（保留当时实际价格）",
    "verified": "资料核对通过",
    "verified_with_limits": "资料基本可用，但仍有限制",
    "warn": "有提醒",
}
_TEXT_REPLACEMENTS = {
    "cross_source_consistency": "多来源核对",
    "directional_allowed=false": "暂不提供买卖方向",
    "directional_allowed": "是否可以给出方向判断",
    "insufficient_data": "资料不足，暂时不能判断",
    "provider_derived": "数据供应方计算值",
    "provenance_freshness": "来源和数据时间",
    "research_only": "仅用于研究",
    "risk_calculation_review": "风险和计算复核",
    "risk_veto=true": "关键资料未通过，暂停方向判断",
    "risk_veto": "关键资料未通过，暂停方向判断",
    "synthesized_scenario": "补充情景",
    "verified_with_limits": "资料基本可用，但仍有限制",
}


def _display(value: object, fallback: str = "待核对") -> str:
    if value is None:
        return fallback
    text = str(value)
    return _DISPLAY_TEXT.get(text, fallback)


def _plain_language(value: object) -> str:
    if value is None:
        return "未提供"
    text = str(value)
    for raw, friendly in sorted(
        _TEXT_REPLACEMENTS.items(), key=lambda item: len(item[0]), reverse=True
    ):
        text = re.sub(
            rf"(?<![A-Za-z0-9_]){re.escape(raw)}(?![A-Za-z0-9_])",
            friendly,
            text,
        )
    return text


def _freshness(as_of: object, effective_at: object) -> str:
    try:
        cutoff = datetime.fromisoformat(str(as_of))
        effective = datetime.fromisoformat(str(effective_at))
        seconds = (cutoff - effective).total_seconds()
    except (TypeError, ValueError):
        return "时间已记录，间隔需要人工核对"
    if seconds < 0:
        return "数据时间晚于截止时间，需要人工核对"
    hours = seconds / 3600
    if hours <= 24:
        return "同日或24小时内数据，较新"
    days = int(hours // 24)
    if days <= 3:
        return f"距离截止时间约{days}天"
    return f"距离截止时间约{days}天，需要留意时效"


def _presentation(report: Mapping[str, object]) -> dict[str, object]:
    rounds = report.get("validation_rounds", [])
    sources = report.get("sources", [])
    conclusion = report.get("conclusion", {})
    instrument = report.get("instrument", {})
    return {
        "instrument_market": _display(instrument.get("market"), "A股"),
        "instrument_exchange": _display(
            instrument.get("exchange"), "交易所待核对"
        ),
        "market_status": _display(report.get("market_status"), "状态待核对"),
        "conclusion_status": _display(
            conclusion.get("status"), "资料状态待核对"
        ),
        "confidence": _display(conclusion.get("confidence"), "把握待评估"),
        "rounds": [
            {
                "name": _display(item.get("id"), "核对项目"),
                "status": _display(item.get("status"), "状态待核对"),
                "evidence_count": len(item.get("evidence", [])),
            }
            for item in rounds
        ],
        "sources": [
            {
                "provider": item.get("provider", "来源名称待核对"),
                "status": _display(item.get("status"), "状态待核对"),
                "effective_at": item.get("effective_at", "未提供"),
                "retrieved_at": item.get("retrieved_at", "未提供"),
                "freshness": _freshness(
                    report.get("as_of"), item.get("effective_at")
                ),
                "unit": _display(item.get("unit"), "单位见原始资料"),
                "url": item.get("url", ""),
            }
            for item in sources
        ],
    }


class _OfflineHTMLValidator:
    def __init__(self) -> None:
        self.csp_count = 0
        self._style_or_body_seen = False
        self.title_count = 0
        self.main_count = 0
        self.h1_count = 0
        self.heading_levels: list[int] = []

    @staticmethod
    def _reject(message: str) -> None:
        raise ReportFailed(message)

    def validate(self, document) -> None:
        document_children = list(document.childNodes)
        if (
            len(document_children) != 2
            or document_children[0].nodeType != Node.DOCUMENT_TYPE_NODE
            or document_children[1].nodeType != Node.ELEMENT_NODE
        ):
            self._reject("document must contain only one doctype followed by html")
        doctype = document_children[0]
        if (
            doctype.name.casefold() != "html"
            or doctype.publicId
            or doctype.systemId
        ):
            self._reject("only the HTML doctype declaration is allowed")
        root = document_children[1]
        if self._element_name(root) != "html":
            self._reject("document root must be html")
        element_children = [
            child
            for child in root.childNodes
            if child.nodeType == Node.ELEMENT_NODE
        ]
        if [self._element_name(child) for child in element_children] != [
            "head",
            "body",
        ]:
            self._reject("html must contain one ordered head and body")
        self._walk(root, parent=None)
        if self.csp_count != 1:
            self._reject("exactly one offline Content-Security-Policy is required")
        if self.title_count != 1:
            self._reject("exactly one nonblank title is required")
        if self.main_count != 1:
            self._reject("exactly one main landmark is required")
        if self.h1_count != 1:
            self._reject("exactly one h1 heading is required")
        if self.heading_levels[0] != 1:
            self._reject("h1 must be the first heading")
        for previous, current in zip(
            self.heading_levels, self.heading_levels[1:]
        ):
            if current > previous + 1:
                self._reject("heading levels must not skip a level")

    def _walk(self, element, *, parent: str | None) -> None:
        tag = self._element_name(element)
        if tag not in _ALLOWED_TAGS:
            self._reject(f"HTML tag <{tag}> is not allowed")
        attrs: list[tuple[str, str]] = []
        for index in range(element.attributes.length):
            attribute = element.attributes.item(index)
            if attribute.namespaceURI is not None:
                self._reject(f"namespaced attribute on <{tag}> is not allowed")
            attrs.append(
                ((attribute.localName or attribute.name).casefold(), attribute.value)
            )
        names = [name for name, _ in attrs]
        if len(names) != len(set(names)):
            self._reject(f"duplicate attributes are not allowed on <{tag}>")
        allowed = _TAG_ATTRIBUTES.get(tag, set()) | {"class"}
        if any(name.startswith("on") or name not in allowed for name in names):
            self._reject(f"unsafe attribute on <{tag}>")

        values = dict(attrs)
        if tag == "html":
            language = values.get("lang", "")
            if not _LANGUAGE_TAG.fullmatch(language):
                self._reject("html lang must use the supported nonblank language-tag syntax")
        elif tag == "a":
            self._validate_anchor(values.get("href", ""))
        elif tag == "img":
            if not _PNG_DATA_URL.fullmatch(values.get("src", "")):
                self._reject("images must use a base64 safe-image data URL")
            if not values.get("alt", "").strip():
                self._reject("images must have nonblank alt text")
        elif tag == "meta":
            self._validate_meta(values, parent=parent)
        elif tag == "title":
            if parent != "head" or not self._text_content(element).strip():
                self._reject("title must be a nonblank child of head")
            self.title_count += 1
        elif tag == "main":
            if parent != "body":
                self._reject("main must be a direct child of body")
            self.main_count += 1
        elif tag in {"h1", "h2", "h3"}:
            if not self._text_content(element).strip():
                self._reject(f"{tag} headings must not be blank")
            level = int(tag[1])
            self.heading_levels.append(level)
            if tag == "h1":
                self.h1_count += 1
        elif tag == "table":
            captions = [
                child
                for child in element.childNodes
                if child.nodeType == Node.ELEMENT_NODE
                and self._element_name(child) == "caption"
            ]
            if (
                len(captions) != 1
                or not self._text_content(captions[0]).strip()
            ):
                self._reject("each table must have one nonblank caption")
        elif tag == "th":
            if values.get("scope", "").casefold() not in {
                "col",
                "row",
                "colgroup",
                "rowgroup",
            }:
                self._reject("each th must declare a supported scope")
        elif tag == "style":
            if self.csp_count != 1:
                self._reject("offline CSP must appear before every style element")
            self._style_or_body_seen = True
            self._validate_style(self._text_content(element))
        elif tag == "body":
            if self.csp_count != 1:
                self._reject("offline CSP must appear before the body element")
            self._style_or_body_seen = True

        for child in element.childNodes:
            if child.nodeType == Node.ELEMENT_NODE:
                self._walk(child, parent=tag)
            elif child.nodeType == Node.COMMENT_NODE:
                self._reject("HTML comments are not allowed")
            elif child.nodeType not in {Node.TEXT_NODE}:
                self._reject("non-HTML document nodes are not allowed")

    def _element_name(self, element) -> str:
        if element.namespaceURI != "http://www.w3.org/1999/xhtml":
            self._reject("foreign HTML namespaces are not allowed")
        return (element.localName or element.tagName).casefold()

    @staticmethod
    def _text_content(element) -> str:
        parts: list[str] = []
        for child in element.childNodes:
            if child.nodeType == Node.TEXT_NODE:
                parts.append(child.data)
            elif child.nodeType == Node.ELEMENT_NODE:
                parts.append(_OfflineHTMLValidator._text_content(child))
        return "".join(parts)

    def _validate_anchor(self, value: str) -> None:
        if value != value.strip() or any(ord(char) < 32 for char in value):
            self._reject("anchor URL contains unsafe whitespace")
        try:
            parsed = urlsplit(value)
        except ValueError as error:
            raise ReportFailed("anchor URL is invalid") from error
        if (
            parsed.scheme.casefold() != "https"
            or not parsed.hostname
            or parsed.username is not None
            or parsed.password is not None
        ):
            self._reject("only credential-free HTTPS anchor URLs are allowed")

    def _validate_meta(self, values: dict[str, str], *, parent: str | None) -> None:
        http_equiv = values.get("http-equiv", "").casefold()
        name = values.get("name", "").casefold()
        charset = values.get("charset", "").casefold()
        if http_equiv == "refresh":
            self._reject("meta refresh is not allowed")
        if http_equiv:
            if http_equiv != "content-security-policy":
                self._reject("unsupported http-equiv metadata")
            if parent != "head":
                self._reject("Content-Security-Policy metadata must be in head")
            if self._style_or_body_seen:
                self._reject("Content-Security-Policy must precede style and body")
            self._validate_csp(values.get("content", ""))
            self.csp_count += 1
        elif charset:
            if charset != "utf-8" or len(values) != 1:
                self._reject("only UTF-8 charset metadata is allowed")
        elif name:
            if name != "viewport" or set(values) != {"name", "content"}:
                self._reject("unsupported named metadata")
        else:
            self._reject("unsupported meta element")

    def _validate_csp(self, value: str) -> None:
        directives: dict[str, tuple[str, ...]] = {}
        for part in value.split(";"):
            tokens = part.split()
            if not tokens:
                continue
            name = tokens[0].casefold()
            if name in directives:
                self._reject("duplicate CSP directive")
            directives[name] = tuple(token.casefold() for token in tokens[1:])
        if directives != _EXPECTED_CSP:
            self._reject("CSP does not enforce the required offline policy")

    def _validate_style(self, value: str) -> None:
        lowered = re.sub(r"/\*.*?\*/", "", value, flags=re.DOTALL).casefold()
        compact = re.sub(r"\s+", "", lowered)
        if (
            "\\" in lowered
            or "@import" in lowered
            or "url(" in compact
            or "image-set(" in compact
            or "-webkit-image-set(" in compact
            or "src(" in compact
            or re.search(r"https?://", compact)
            or "expression(" in lowered
            or "javascript:" in lowered
            or "behavior:" in lowered
            or "-moz-binding" in lowered
        ):
            self._reject("CSS may not load resources or contain active constructs")


def validate_html(path: str | Path) -> Path:
    """Structurally reject active or remotely loaded report content."""

    report_path = Path(path)
    try:
        contents = report_path.read_text(encoding="utf-8")
    except (OSError, UnicodeError) as error:
        raise ReportFailed(f"unable to read HTML report: {error}") from error
    try:
        parser = html5lib.HTMLParser(strict=True, tree=getTreeBuilder("dom"))
        document = parser.parse(contents)
        if parser.errors:
            raise ReportFailed("HTML5 parser reported invalid document structure")
        _OfflineHTMLValidator().validate(document)
    except ReportFailed:
        raise
    except ParseError as error:
        raise ReportFailed("invalid HTML5 document structure") from error
    except Exception as error:
        raise ReportFailed(f"invalid HTML report: {error}") from error
    return report_path


def _validate_scenario(
    evidence: EvidenceResult, scenario: object
) -> dict[str, object]:
    if not isinstance(scenario, Mapping):
        raise ScenarioRejected(
            [ScenarioIssue("scenario_type", "$.scenario", "scenario must be an object")]
        )
    candidate = _plain_copy(scenario)
    try:
        normalized = normalize_scenario(
            evidence,
            {"content": candidate["content"]},
            mirofish_commit=candidate["mirofish_commit"],
            evidence_hash=candidate["evidence_hash"],
            generated_at=datetime.fromisoformat(candidate["generated_at"]),
            task_ids=candidate["task_ids"],
            model=candidate["model"],
            resource_limits=candidate["resource_limits"],
        )
    except ScenarioRejected:
        raise
    except (KeyError, TypeError, ValueError, OverflowError) as error:
        raise ScenarioRejected(
            [
                ScenarioIssue(
                    "scenario_contract",
                    "$.scenario",
                    "scenario does not satisfy the normalized scenario contract",
                )
            ]
        ) from error
    canonical = thaw_scenario(normalized)
    try:
        matches_canonical = json.dumps(
            canonical,
            ensure_ascii=False,
            allow_nan=False,
            sort_keys=True,
            separators=(",", ":"),
        ) == json.dumps(
            candidate,
            ensure_ascii=False,
            allow_nan=False,
            sort_keys=True,
            separators=(",", ":"),
        )
    except (TypeError, ValueError) as error:
        raise ScenarioRejected(
            [
                ScenarioIssue(
                    "scenario_contract",
                    "$.scenario",
                    "scenario must contain only strict JSON values",
                )
            ]
        ) from error
    if not matches_canonical:
        raise ScenarioRejected(
            [
                ScenarioIssue(
                    "scenario_contract",
                    "$.scenario",
                    "scenario differs from the normalized scenario contract",
                )
            ]
        )
    return canonical


def render_html(report: Mapping[str, object], output: str | Path) -> Path:
    """Validate and render a report to an offline HTML file."""

    base_report = _plain_copy(report)
    scenario_input = base_report.pop("scenario", _MISSING)
    evidence = EvidenceGate().validate(base_report, require_independent=False)
    scenario = (
        None
        if scenario_input is _MISSING
        else _validate_scenario(evidence, scenario_input)
    )

    try:
        environment = Environment(
            autoescape=select_autoescape(enabled_extensions=("html", "xml")),
        )
        environment.filters["plain_language"] = _plain_language
        template_text = (
            resources.files("ashare_ai_agent")
            .joinpath("templates", "report.html")
            .read_text(encoding="utf-8")
        )
        rendered_report = evidence.thaw_report()
        rendered = environment.from_string(template_text).render(
            report=rendered_report,
            presentation=_presentation(rendered_report),
            scenario=scenario,
        )
    except (OSError, TemplateError, UnicodeError) as error:
        raise ReportFailed(f"unable to render HTML report: {error}") from error

    output_path = Path(output)
    temporary_path: Path | None = None
    try:
        output_path.parent.mkdir(parents=True, exist_ok=True)
        with NamedTemporaryFile(
            "w",
            encoding="utf-8",
            dir=output_path.parent,
            prefix=f".{output_path.name}.",
            suffix=".tmp",
            delete=False,
        ) as temporary:
            temporary_path = Path(temporary.name)
            temporary.write(rendered)
        validate_html(temporary_path)
        temporary_path.replace(output_path)
    except ReportFailed:
        raise
    except (OSError, UnicodeError) as error:
        raise ReportFailed(f"unable to write HTML report: {error}") from error
    finally:
        if temporary_path is not None:
            try:
                temporary_path.unlink(missing_ok=True)
            except OSError:
                pass
    return output_path
