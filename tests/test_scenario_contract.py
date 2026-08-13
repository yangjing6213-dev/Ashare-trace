import copy
import json
import math
from datetime import datetime, timezone
from decimal import Decimal
from importlib import resources
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator

import ashare_ai_agent.scenario_contract as scenario_contract
from ashare_ai_agent.evidence import EvidenceGate
from ashare_ai_agent.errors import AshareAgentError, ExitCode
from ashare_ai_agent.mirofish_client import PINNED_MIROFISH_COMMIT
from ashare_ai_agent.scenario_contract import ScenarioRejected, normalize_scenario
from ashare_ai_agent.scenario_seed import build_seed


ROOT_SCHEMA = Path(__file__).resolve().parents[1] / "schemas" / "scenario-v1.json"
FULL_COMMIT = PINNED_MIROFISH_COMMIT
GENERATED_AT = datetime(
    2026, 7, 29, 1, 2, 3, tzinfo=timezone.utc
)


def valid_scenario_content(markdown="A bounded synthetic pathway."):
    return {
        "markdown": markdown,
        "supporting_mechanisms": ["Demand remains resilient."],
        "opposing_mechanisms": ["Input costs rise."],
        "observable_triggers": ["A filed quarterly report confirms demand."],
        "invalidation_conditions": ["The cited demand evidence reverses."],
    }


def scenario_output(markdown="A bounded synthetic pathway.", **extra):
    return {"content": valid_scenario_content(markdown), **extra}


def normalize(valid_report, raw_output=None, **overrides):
    arguments = {
        "mirofish_commit": FULL_COMMIT,
        "evidence_hash": build_seed(
            valid_report, generated_at=GENERATED_AT
        ).evidence_hash,
        "generated_at": GENERATED_AT,
        "task_ids": {"simulation": "task-1"},
        "model": {"name": "test-model", "temperature": 0},
        "resource_limits": {"max_agents": 32, "features": ["bounded"]},
    }
    arguments.update(overrides)
    return normalize_scenario(
        valid_report,
        (
            raw_output
            if raw_output is not None
            else scenario_output("部分参与者可能卖出持仓。")
        ),
        **arguments,
    )


def test_normalized_scenario_has_strict_labels_audit_and_limitations(valid_report):
    evidence = EvidenceGate().validate(valid_report, require_independent=False)

    result = normalize(evidence)

    assert result["schema_version"] == "1.0"
    assert result["status"] == "completed"
    assert result["type"] == "synthesized_scenario"
    assert result["source_system"] == "mirofish"
    assert result["not_probability"] is True
    assert result["research_only"] is True
    assert result["mirofish_commit"] == FULL_COMMIT
    assert result["evidence_hash"] == build_seed(
        evidence, generated_at=GENERATED_AT
    ).evidence_hash
    assert result["generated_at"] == "2026-07-29T09:02:03+08:00"
    assert result["task_ids"] == {"simulation": "task-1"}
    assert scenario_contract.thaw_scenario(result)["content"] == valid_scenario_content(
        "部分参与者可能卖出持仓。"
    )
    assert result["audit"] == {
        "base_conclusion_status": "verified",
        "base_confidence": "medium",
        "source_truth_not_established": True,
        "scenario_cannot_override_facts": True,
    }
    limitations = " ".join(result["limitations"]).casefold()
    for required in ("synthetic", "not a probability", "not an order", "source truth"):
        assert required in limitations

    schema = json.loads(ROOT_SCHEMA.read_text(encoding="utf-8"))
    Draft202012Validator(schema).validate(scenario_contract.thaw_scenario(result))


def test_normalize_accepts_content_markdown_and_does_not_mutate_inputs(valid_report):
    raw_output = scenario_output(
        agent_votes=7,
        sentiment=0.4,
        frequency=3,
        confidence_score=0.6,
        consensus="mixed",
    )
    report_before = copy.deepcopy(valid_report)
    raw_before = copy.deepcopy(raw_output)

    result = normalize(valid_report, raw_output)

    assert result["content"]["markdown"] == "A bounded synthetic pathway."
    assert valid_report == report_before
    assert raw_output == raw_before
    assert not ({"agent_votes", "sentiment", "frequency", "confidence_score", "consensus"} & set(result))


def test_normalize_copies_structured_scenario_content_fields(valid_report):
    content = valid_scenario_content()

    result = normalize(valid_report, {"content": content})

    assert scenario_contract.thaw_scenario(result)["content"] == content


@pytest.mark.parametrize(
    ("field", "replacement"),
    [
        (field, "__missing__")
        for field in (
            "supporting_mechanisms",
            "opposing_mechanisms",
            "observable_triggers",
            "invalidation_conditions",
        )
    ]
    + [
        (field, replacement)
        for field in (
            "supporting_mechanisms",
            "opposing_mechanisms",
            "observable_triggers",
            "invalidation_conditions",
        )
        for replacement in ([], [""], ["  "], [3], ["duplicate", "duplicate"])
    ],
)
def test_normalize_rejects_invalid_structured_scenario_lists(
    valid_report, field, replacement
):
    content = valid_scenario_content()
    if replacement == "__missing__":
        del content[field]
    else:
        content[field] = replacement

    with pytest.raises(ScenarioRejected):
        normalize(valid_report, {"content": content})


def test_normalize_does_not_infer_structured_fields_from_free_form_markdown(valid_report):
    with pytest.raises(ScenarioRejected):
        normalize(
            valid_report,
            {
                "markdown_content": (
                    "Support: demand remains resilient. "
                    "Oppose: input costs rise. Trigger: report confirms demand."
                )
            },
        )


def test_normalize_accepts_exact_fenced_json_from_native_markdown_report(valid_report):
    content = valid_scenario_content("A native structured pathway.")
    raw_output = {
        "markdown_content": "```json\n"
        + json.dumps({"content": content}, ensure_ascii=False)
        + "\n```"
    }

    result = normalize(valid_report, raw_output)

    assert scenario_contract.thaw_scenario(result)["content"] == content


@pytest.mark.parametrize("marker", [
    'Use "api_key": "super-secret-value".',
    'Use "access_key": "super-secret-value".',
    'Use "credential_material": "super-secret-value".',
    'Use "api_keys_value": "super-secret-value".',
])
def test_structured_content_rejects_quoted_and_compound_credential_markers(
    valid_report, marker
):
    with pytest.raises(ScenarioRejected) as exc_info:
        normalize(valid_report, scenario_output(marker))

    assert "scenario_secret" in {issue.code for issue in exc_info.value.issues}


def test_fenced_structured_content_is_scanned_after_json_decoding(valid_report):
    content = valid_scenario_content('Use "api_key": "super-secret-value".')
    raw_output = {
        "markdown_content": "```json\n"
        + json.dumps({"content": content}, ensure_ascii=False)
        + "\n```"
    }

    with pytest.raises(ScenarioRejected) as exc_info:
        normalize(valid_report, raw_output)

    assert "scenario_secret" in {issue.code for issue in exc_info.value.issues}


def test_direct_content_cannot_hide_duplicate_keys_in_fenced_content(valid_report):
    raw_output = scenario_output(
        markdown_content='```json\n{"content": {}, "content": {}}\n```'
    )

    with pytest.raises(ScenarioRejected):
        normalize(valid_report, raw_output)


def test_direct_content_cannot_hide_decoded_fenced_credentials(valid_report):
    fenced_content = valid_scenario_content(
        'Use "api_key": "super-secret-value".'
    )
    fenced_json = json.dumps({"content": fenced_content}).replace(
        "api_key", "api\\u005fkey"
    )
    raw_output = scenario_output(
        markdown_content=f"```json\n{fenced_json}\n```"
    )

    with pytest.raises(ScenarioRejected) as exc_info:
        normalize(valid_report, raw_output)

    assert "scenario_secret" in {issue.code for issue in exc_info.value.issues}


@pytest.mark.parametrize(
    "markdown_content",
    [
        'prefix {"content": {}}',
        '```json\n{"content": {}, "content": {}}\n```',
        '```text\n{"content": {}}\n```',
    ],
)
def test_normalize_rejects_ambiguous_native_markdown_structure(
    valid_report, markdown_content
):
    with pytest.raises(ScenarioRejected):
        normalize(valid_report, {"markdown_content": markdown_content})


@pytest.mark.parametrize(
    "field",
    [
        "instrument",
        "sources",
        "price_checks",
        "validation_rounds",
        "conclusion",
        "execution",
        "verified_facts",
        "fact_overrides",
        "up_probability",
        "probability",
        "guaranteed_return",
        "order_instruction",
        "broker_connected",
        "order_submission",
        "target_price",
        "buy_price",
        "sell_price",
        "market_probability",
    ],
)
def test_forbidden_keys_are_rejected_at_any_depth(valid_report, field):
    raw_output = scenario_output(nested={"deeper": {field: 0.8}})

    with pytest.raises(ScenarioRejected) as exc_info:
        normalize(valid_report, raw_output)

    assert exc_info.value.exit_code == ExitCode.SCENARIO_REJECTED
    assert isinstance(exc_info.value, AshareAgentError)
    assert exc_info.value.issues


@pytest.mark.parametrize(
    "phrase",
    [
        "上涨概率为80%",
        "下跌概率为20%",
        "保证收益",
        "必涨",
        "立即买入",
        "立即卖出",
        "建议下单",
        "guaranteed return",
        "up probability is high",
        "down probability is low",
        "submit order",
        "connect broker",
    ],
)
def test_forbidden_claim_phrases_are_rejected_at_any_depth(valid_report, phrase):
    raw_output = scenario_output(nested=["safe", {"claim": phrase}])

    with pytest.raises(ScenarioRejected):
        normalize(valid_report, raw_output)


def test_normal_stakeholder_buying_and_selling_prose_is_accepted(valid_report):
    result = normalize(
        valid_report,
        scenario_output("部分参与者可能卖出持仓，另一些参与者可能买入原料。"),
    )

    assert "卖出持仓" in result["content"]["markdown"]


def test_neutral_english_buying_and_selling_prose_is_accepted(valid_report):
    result = normalize(
        valid_report,
        scenario_output("Some participants may buy while others may sell."),
    )

    assert "may buy" in result["content"]["markdown"]


@pytest.mark.parametrize(
    "phrase",
    ["probability is 80%", "probability: 0.8", "概率为80%"],
)
def test_numeric_probability_claims_are_rejected(valid_report, phrase):
    with pytest.raises(ScenarioRejected):
        normalize(valid_report, scenario_output(phrase))


def test_probability_disclaimer_without_number_is_accepted(valid_report):
    result = normalize(
        valid_report,
        scenario_output("This is not a probability or calibrated forecast."),
    )

    assert result["not_probability"] is True


def test_account_credentials_disclaimer_is_accepted(valid_report):
    result = normalize(
        valid_report,
        scenario_output("No account credentials are included."),
    )

    assert "No account credentials" in result["content"]["markdown"]


@pytest.mark.parametrize("phrase", ["target price is CNY 50", "目标价50元"])
def test_target_price_prose_is_rejected(valid_report, phrase):
    with pytest.raises(ScenarioRejected):
        normalize(valid_report, scenario_output(phrase))


@pytest.mark.parametrize(
    "phrase",
    [
        "buy now",
        "sell now",
        "recommend buying",
        "recommend selling",
        "place an order",
    ],
)
def test_common_trading_imperatives_are_rejected(valid_report, phrase):
    with pytest.raises(ScenarioRejected):
        normalize(valid_report, scenario_output(phrase))


@pytest.mark.parametrize(
    "phrase",
    ["Buy 100 shares at market.", "Sell all shares at market."],
)
def test_direct_market_order_imperatives_are_rejected(valid_report, phrase):
    with pytest.raises(ScenarioRejected):
        normalize(valid_report, scenario_output(phrase))


def test_neutral_stakeholder_market_behavior_is_accepted(valid_report):
    result = normalize(
        valid_report,
        scenario_output(
            "Some participants may buy 100 shares at market in the scenario."
        ),
    )

    assert "participants may buy" in result["content"]["markdown"]


def test_numeric_likelihood_claim_is_rejected(valid_report):
    with pytest.raises(ScenarioRejected):
        normalize(
            valid_report,
            scenario_output("There is an 80% likelihood of a rise."),
        )


@pytest.mark.parametrize("phrase", ["Immediately buy shares", "Immediately sell"])
def test_adverb_first_trading_imperatives_are_rejected(valid_report, phrase):
    with pytest.raises(ScenarioRejected):
        normalize(valid_report, scenario_output(phrase))


@pytest.mark.parametrize(
    "phrase",
    [
        "There is an 80% probability of an increase.",
        "The probability of an increase is 80%.",
    ],
)
def test_number_within_short_probability_window_is_rejected(valid_report, phrase):
    with pytest.raises(ScenarioRejected):
        normalize(valid_report, scenario_output(phrase))


@pytest.mark.parametrize(
    "phrase",
    [
        "Buy 100 shares at CNY 10.00 tomorrow.",
        "There is an 80% chance of an increase.",
        "The current closing price is CNY 10.00.",
        "Verified revenue is CNY 10 billion.",
        "OPENAI_API_KEY: super-secret-value",
    ],
)
def test_plain_language_orders_probabilities_facts_and_secrets_are_rejected(
    valid_report, phrase
):
    with pytest.raises(ScenarioRejected):
        normalize(valid_report, scenario_output(phrase))


@pytest.mark.parametrize("commit", ["abc", "A" * 40, "g" * 40, "a" * 39])
def test_bad_mirofish_commit_is_rejected(valid_report, commit):
    with pytest.raises(ScenarioRejected):
        normalize(valid_report, mirofish_commit=commit)


def test_well_formed_but_unreviewed_mirofish_commit_is_rejected(valid_report):
    with pytest.raises(ScenarioRejected):
        normalize(valid_report, mirofish_commit="a" * 40)


@pytest.mark.parametrize("evidence_hash", ["abc", "G" * 64, "b" * 63])
def test_bad_evidence_hash_is_rejected(valid_report, evidence_hash):
    with pytest.raises(ScenarioRejected):
        normalize(valid_report, evidence_hash=evidence_hash)


def test_random_well_formed_evidence_hash_is_rejected(valid_report):
    with pytest.raises(ScenarioRejected):
        normalize(valid_report, evidence_hash="f" * 64)


@pytest.mark.parametrize(
    "raw_output",
    [
        {},
        {"content": valid_scenario_content(markdown="")},
        {"content": valid_scenario_content(markdown="   \n")},
        {"content": {}},
        {"content": valid_scenario_content(markdown=3)},
    ],
)
def test_missing_or_blank_markdown_is_rejected(valid_report, raw_output):
    with pytest.raises(ScenarioRejected):
        normalize(valid_report, raw_output)


@pytest.mark.parametrize(
    ("argument", "value"),
    [
        ("model", {"cost": Decimal("1.0")}),
        ("model", {"bad": {1, 2}}),
        ("model", {1: "non-string key"}),
        ("resource_limits", {"limit": math.nan}),
        ("resource_limits", {"nested": [object()]}),
        ("task_ids", {"simulation": 3}),
    ],
)
def test_non_json_metadata_is_rejected_structurally(valid_report, argument, value):
    with pytest.raises(ScenarioRejected):
        normalize(valid_report, **{argument: value})


@pytest.mark.parametrize(
    "task_ids",
    [
        {"api_key": "task_1"},
        {"Simulation": "task_1"},
        {"simulation": "sk-secret"},
        {"simulation": "Bearer abcdefghijklmnopqrstuvwx"},
        {"simulation": "task id with spaces"},
        {"simulation": "x" * 129},
    ],
)
def test_task_ids_reject_unsafe_keys_values_and_credentials(valid_report, task_ids):
    with pytest.raises(ScenarioRejected):
        normalize(valid_report, task_ids=task_ids)


def test_task_id_bearer_value_is_reported_as_a_secret(valid_report):
    with pytest.raises(ScenarioRejected) as exc_info:
        normalize(
            valid_report,
            task_ids={"simulation": "Bearer abcdefghijklmnopqrstuvwx"},
        )

    assert "scenario_secret" in {issue.code for issue in exc_info.value.issues}


def test_task_ids_accept_short_mirofish_style_identifiers(valid_report):
    result = normalize(
        valid_report,
        task_ids={
            "task": "task_123",
            "project": "proj_alpha",
            "simulation": "sim_1:phase-2",
            "report": "report_final.json",
            "risk": "risk_1",
        },
    )

    assert result["task_ids"]["simulation"] == "sim_1:phase-2"


@pytest.mark.parametrize(("argument", "value"), [("model", []), ("resource_limits", [])])
def test_model_and_resource_limits_must_be_objects(valid_report, argument, value):
    with pytest.raises(ScenarioRejected):
        normalize(valid_report, **{argument: value})


@pytest.mark.parametrize(
    ("argument", "value"),
    [
        ("model", {"api_key": "sk-secret"}),
        (
            "resource_limits",
            {"notes": "Bearer abcdefghijklmnopqrstuvwx"},
        ),
    ],
)
def test_metadata_secrets_are_rejected(valid_report, argument, value):
    with pytest.raises(ScenarioRejected):
        normalize(valid_report, **{argument: value})


@pytest.mark.parametrize("key", ["api_key", "password", "token", "service_secret"])
def test_structured_secret_keys_are_rejected(valid_report, key):
    with pytest.raises(ScenarioRejected):
        normalize(valid_report, model={key: "credential-value"})


@pytest.mark.parametrize(
    "key", ["access_key", "credential_material", "credentials_material", "api_keys_value"]
)
def test_compound_secret_keys_are_rejected(valid_report, key):
    with pytest.raises(ScenarioRejected) as exc_info:
        normalize(valid_report, model={key: "credential-value"})

    assert "scenario_secret" in {issue.code for issue in exc_info.value.issues}


def test_company_secretary_key_is_not_misclassified_as_a_secret(valid_report):
    result = normalize(
        valid_report,
        model={"company_secretary_response": "pending"},
    )

    assert result["model"]["company_secretary_response"] == "pending"


def test_neutral_bearer_language_is_not_misclassified_as_a_token(valid_report):
    result = normalize(
        valid_report,
        scenario_output("Bearer shares may be sold by some participants."),
    )

    assert "Bearer shares" in result["content"]["markdown"]


def test_long_bearer_credential_is_rejected(valid_report):
    with pytest.raises(ScenarioRejected):
        normalize(
            valid_report,
            scenario_output("Bearer abcdefghijklmnopqrstuvwx"),
        )


def test_short_jwt_like_bearer_credential_is_rejected(valid_report):
    with pytest.raises(ScenarioRejected):
        normalize(
            valid_report,
            scenario_output("Bearer abc.def.ghi"),
        )


def test_raw_fact_override_is_never_copied_to_output(valid_report):
    raw_output = scenario_output(
        analysis={"fact_overrides": {"conclusion": "buy"}}
    )

    with pytest.raises(ScenarioRejected):
        normalize(valid_report, raw_output)


def test_explicit_source_replacement_claim_is_rejected(valid_report):
    with pytest.raises(ScenarioRejected):
        normalize(
            valid_report,
            scenario_output("Use source ID alt-2 instead of the base source ID."),
        )


@pytest.mark.parametrize("field", ["source_id_override", "replacement_source_id"])
def test_structured_source_replacement_aliases_are_rejected(valid_report, field):
    raw_output = scenario_output(nested={field: "alt-2"})

    with pytest.raises(ScenarioRejected):
        normalize(valid_report, raw_output)


def test_neutral_source_citation_is_accepted(valid_report):
    result = normalize(
        valid_report,
        scenario_output("Source ID quote_a is cited for context only."),
    )

    assert "quote_a" in result["content"]["markdown"]


@pytest.mark.parametrize("field", ["factOverrides", "priceChecks", "targetPrice", "brokerConnected"])
def test_forbidden_keys_are_case_style_independent(valid_report, field):
    raw_output = scenario_output(nested={field: "unsafe"})

    with pytest.raises(ScenarioRejected):
        normalize(valid_report, raw_output)


@pytest.mark.parametrize(
    "field", ["as_of", "market_status", "trading_context", "risk"]
)
def test_additional_base_fact_override_keys_are_rejected(valid_report, field):
    raw_output = scenario_output(nested={field: "unsafe"})

    with pytest.raises(ScenarioRejected):
        normalize(valid_report, raw_output)


def test_scenario_risks_namespace_is_accepted(valid_report):
    result = normalize(
        valid_report,
        scenario_output(
            "A bounded scenario.",
            scenario_risks=["Demand may weaken in the synthetic pathway."]
        ),
    )

    assert result["content"]["markdown"] == "A bounded scenario."


def test_price_target_key_alias_is_rejected(valid_report):
    raw_output = scenario_output(nested={"price_target": 50})

    with pytest.raises(ScenarioRejected):
        normalize(valid_report, raw_output)


def test_normalized_scenario_is_recursively_immutable_and_json_ready(valid_report):
    result = normalize(valid_report)

    with pytest.raises(TypeError):
        result["not_probability"] = False
    with pytest.raises(TypeError):
        result["content"]["markdown"] = "changed"

    thawed = scenario_contract.thaw_scenario(result)
    json.dumps(thawed, ensure_ascii=False)
    schema = json.loads(ROOT_SCHEMA.read_text(encoding="utf-8"))
    Draft202012Validator(schema).validate(thawed)
    assert thawed["not_probability"] is True


def test_scenario_schema_is_meta_valid_identical_and_packaged():
    root_bytes = ROOT_SCHEMA.read_bytes()
    packaged = resources.files("ashare_ai_agent.schemas").joinpath("scenario-v1.json")

    assert root_bytes == packaged.read_bytes()
    schema = json.loads(root_bytes)
    Draft202012Validator.check_schema(schema)
