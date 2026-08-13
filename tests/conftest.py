import copy
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest


FIXED_TEST_NOW = datetime(2026, 7, 31, 23, 59, tzinfo=timezone(timedelta(hours=8)))


@pytest.fixture(autouse=True)
def _fix_default_evidence_clock(monkeypatch):
    from ashare_ai_agent.evidence import EvidenceGate

    original_init = EvidenceGate.__init__

    def fixed_init(self, *, now=None):
        original_init(self, now=now or (lambda: FIXED_TEST_NOW))

    monkeypatch.setattr(EvidenceGate, "__init__", fixed_init)


@pytest.fixture
def valid_report() -> dict:
    fixture_path = Path(__file__).parent / "fixtures" / "analysis_valid.json"
    return copy.deepcopy(json.loads(fixture_path.read_text(encoding="utf-8")))
