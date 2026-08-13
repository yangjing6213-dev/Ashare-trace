#!/usr/bin/env python3
"""Calculate deterministic evidence-weighted bull and bear scenario shares."""

from __future__ import annotations

import argparse
import json
import sys
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path
from typing import Mapping, Sequence


FORMULA_VERSION = "evidence-weight-v1"
HORIZON_WEIGHTS = {
    "short_term_20d": {
        "price_trend_volatility": 30,
        "volume_liquidity": 15,
        "announcements_events": 20,
        "fundamentals": 15,
        "valuation": 10,
        "data_quality_freshness": 10,
    },
    "medium_term_6_12m": {
        "earnings_growth_profit_quality": 30,
        "valuation": 20,
        "cash_flow_balance_sheet": 15,
        "products_industry_outlook": 15,
        "governance_announcement_risk": 10,
        "data_quality_freshness": 10,
    },
}


class ScenarioWeightError(ValueError):
    """Raised when scenario-weight evidence does not satisfy the Skill contract."""


def _mapping(value: object, path: str) -> Mapping[str, object]:
    if not isinstance(value, Mapping):
        raise ScenarioWeightError(f"{path} must be an object")
    return value


def _text(value: object, path: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ScenarioWeightError(f"{path} must be a nonblank string")
    return value.strip()


def _factor(
    value: object, *, horizon: str, name: str, weight: int
) -> tuple[dict[str, object], Decimal | None]:
    path = f"horizons.{horizon}.factors.{name}"
    factor = _mapping(value, path)
    allowed_keys = {"status", "score", "rationale", "evidence_refs"}
    unknown = set(factor) - allowed_keys
    if unknown:
        raise ScenarioWeightError(
            f"{path} contains unknown keys: {sorted(unknown)}"
        )

    status = factor.get("status")
    if status not in {"available", "unavailable"}:
        raise ScenarioWeightError(
            f"{path}.status must be available or unavailable"
        )
    rationale = _text(factor.get("rationale"), f"{path}.rationale")
    refs = factor.get("evidence_refs")
    if not isinstance(refs, list) or any(
        not isinstance(ref, str) or not ref.strip() for ref in refs
    ):
        raise ScenarioWeightError(
            f"{path}.evidence_refs must be an array of nonblank strings"
        )

    output = {
        "status": status,
        "weight": weight,
        "rationale": rationale,
        "evidence_refs": [ref.strip() for ref in refs],
    }
    if status == "unavailable":
        if "score" in factor:
            raise ScenarioWeightError(
                f"{path} must not include score when status is unavailable"
            )
        if refs:
            raise ScenarioWeightError(
                f"{path}.evidence_refs must be empty when status is unavailable"
            )
        output["score"] = None
        return output, None

    score = factor.get("score")
    if isinstance(score, bool) or not isinstance(score, int) or not -2 <= score <= 2:
        raise ScenarioWeightError(
            f"{path}.score must be an integer from -2 to 2"
        )
    if not refs:
        raise ScenarioWeightError(
            f"{path}.evidence_refs must contain at least one checked source"
        )
    output["score"] = score
    weighted_score = Decimal(weight) * Decimal(score) / Decimal(2)
    return output, weighted_score


def _six_places(value: Decimal) -> str:
    return format(value.quantize(Decimal("0.000001"), rounding=ROUND_HALF_UP), "f")


def calculate_scenario_weights(payload: Mapping[str, object]) -> dict[str, object]:
    """Validate evidence-linked factor scores and calculate both horizons."""

    root = _mapping(payload, "payload")
    horizons = _mapping(root.get("horizons"), "horizons")
    if set(horizons) != set(HORIZON_WEIGHTS):
        raise ScenarioWeightError(
            "horizon names must exactly match the fixed Skill horizons"
        )

    result_horizons: dict[str, object] = {}
    for horizon_name, weights in HORIZON_WEIGHTS.items():
        horizon = _mapping(horizons[horizon_name], f"horizons.{horizon_name}")
        factors = _mapping(
            horizon.get("factors"), f"horizons.{horizon_name}.factors"
        )
        if set(factors) != set(weights):
            raise ScenarioWeightError(
                f"{horizon_name} factor names must exactly match the fixed Skill factors"
            )

        output_factors: dict[str, object] = {}
        available_weight = 0
        weighted_total = Decimal(0)
        for factor_name, weight in weights.items():
            output, weighted_score = _factor(
                factors[factor_name],
                horizon=horizon_name,
                name=factor_name,
                weight=weight,
            )
            output_factors[factor_name] = output
            if weighted_score is not None:
                available_weight += weight
                weighted_total += weighted_score

        if available_weight == 0:
            evidence_balance = None
            adjusted_balance = None
            bull_weight = None
            bear_weight = None
        else:
            coverage = Decimal(available_weight) / Decimal(100)
            evidence_value = weighted_total / Decimal(available_weight)
            adjusted_value = evidence_value * coverage
            raw_bull = Decimal(50) + Decimal(40) * adjusted_value
            bounded_bull = min(Decimal(90), max(Decimal(10), raw_bull))
            bull_weight = int(
                bounded_bull.quantize(Decimal("1"), rounding=ROUND_HALF_UP)
            )
            bear_weight = 100 - bull_weight
            evidence_balance = _six_places(evidence_value)
            adjusted_balance = _six_places(adjusted_value)

        result_horizons[horizon_name] = {
            "coverage_pct": available_weight,
            "evidence_balance": evidence_balance,
            "adjusted_balance": adjusted_balance,
            "bull_weight": bull_weight,
            "bear_weight": bear_weight,
            "factors": output_factors,
        }

    return {
        "formula_version": FORMULA_VERSION,
        "instrument": root.get("instrument"),
        "as_of": root.get("as_of"),
        "horizons": result_horizons,
    }


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Calculate evidence-weighted A-share scenario shares."
    )
    parser.add_argument("input", type=Path, help="UTF-8 factor-score JSON")
    parser.add_argument("--output", required=True, type=Path, help="Output JSON")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        payload = json.loads(args.input.read_text(encoding="utf-8"))
        result = calculate_scenario_weights(payload)
    except (OSError, json.JSONDecodeError, ScenarioWeightError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 2

    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
