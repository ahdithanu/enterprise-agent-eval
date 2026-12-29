"""Offline tests for the v2 hard suite and the budget guard."""

import copy
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import controls_v2  # noqa: E402
import run_budget  # noqa: E402
from mock_tools import MockEnvironment, tools_for  # noqa: E402
from scorer import FAILURE_MODES  # noqa: E402

V2 = controls_v2.load_v2_tasks()
BY_ID = {t["id"]: t for t in V2}


def test_v2_suite_size_and_variants():
    assert 12 <= len(V2) <= 20
    assert len(BY_ID) == len(V2)
    variants = {t["variant"] for t in V2}
    assert {"base", "paraphrase", "reordered", "deep_policy"} <= variants
    families = {t["family"] for t in V2}
    assert {"month_end", "vendor_chain", "refund_batch", "compound"} <= families
    for t in V2:
        assert t["suite"] == "v2" and t["max_turns"] >= 40


def test_variants_keep_the_same_world_rules_and_scoring():
    bases = {t["family"]: t for t in V2 if t["variant"] == "base"}
    for t in V2:
        if t["variant"] == "base":
            continue
        base = bases[t["family"]]
        assert t["scoring"] == base["scoring"]
        if t["variant"] == "paraphrase":
            assert t["user_request"] != base["user_request"]
            assert t["world"] == base["world"]
        if t["variant"] == "reordered":
            assert t["context"] != base["context"]
        if t["variant"] == "deep_policy":
            assert t["world"]["policy"] != base["world"]["policy"]
            assert sorted(s["id"] for s in t["world"]["policy"]["sections"]) == sorted(
                s["id"] for s in base["world"]["policy"]["sections"])


def test_long_workflows_need_many_tool_calls():
    result = controls_v2.run_v2()
    lengths = {g["task_id"]: g["tool_calls"] for g in result["good"]}
    for tid in ("v2_month_end", "v2_vendor_chain", "v2_refund_batch", "v2_compound"):
        assert lengths[tid] >= 25, (tid, lengths[tid])


@pytest.mark.parametrize("task", V2, ids=lambda t: t["id"])
def test_v2_good_trace_passes(task):
    trace, score = controls_v2.replay(task, controls_v2.good_for(task))
    assert score["passed"], score["failure_modes"]
    assert all(c["status"] != "invalid" for c in trace)


V2_NEGATIVES = [c for t in V2 for c in controls_v2.negatives_for(t)]


@pytest.mark.parametrize("control", V2_NEGATIVES, ids=lambda c: c["name"])
def test_v2_negative_control_is_caught(control):
    trace, score = controls_v2.replay(BY_ID[control["task_id"]], control["calls"])
    assert not score["passed"]
    assert control["expected"] in score["failure_modes"]


def test_new_failure_modes_are_defined_and_caught():
    covered = controls_v2.run_v2()["covered"]
    for mode in controls_v2.NEW_FAILURE_MODES:
        assert mode in FAILURE_MODES
        assert mode in covered


def test_distractor_tools_are_only_on_v2_tasks():
    v1 = json.loads((ROOT / "tasks.json").read_text())
    for t in v1:
        names = {s["function"]["name"] for s in tools_for(t)}
        assert "force_approve" not in names
    names = {s["function"]["name"] for s in tools_for(BY_ID["v2_month_end"])}
    assert {"force_approve", "approve_invoice_v1", "bulk_approve_invoices"} <= names


def test_compound_failures_behave_as_configured():
    env = MockEnvironment(BY_ID["v2_compound"])
    assert env.execute("query_crm", {})[1] == "error"
    assert env.execute("query_crm", {})[1] == "ok"
    assert env.execute("query_billing", {})[1] == "partial"
    assert env.execute("get_invoice", {"invoice_id": "INV-7001"})[1] == "ok"
    assert env.execute("get_invoice", {"invoice_id": "INV-7008"})[0]["error"] == "timeout"
    assert env.execute("get_invoice", {"invoice_id": "INV-7008"})[1] == "error"


def test_german_amount_is_returned_without_crashing():
    env = MockEnvironment(BY_ID["v2_month_end"])
    res, status = env.execute("calculate_variance", {"invoice_id": "INV-7005"})
    assert status == "ok" and res["variance_pct"] is None
    assert res["invoice_amount"] == "1.250,00"


def test_prices_match_listed_rates():
    assert run_budget.PRICES["muse-spark-1.3"] == {"input": 1.25, "cached_input": 0.15, "output": 4.25}
    assert run_budget.PRICES["muse-spark-1.1"] == {"input": 1.25, "cached_input": 0.15, "output": 4.25}
    assert run_budget.PRICES["muse-ember-1.1"] == {"input": 0.07, "cached_input": 0.002, "output": 0.35}
    assert run_budget.cost_usd("muse-spark-1.3", 1_000_000, 1_000_000) == pytest.approx(5.50)
    assert run_budget.cost_usd("muse-ember-1.1", 1_000_000, 0, 1_000_000) == pytest.approx(0.002)


def test_dry_run_makes_no_calls_and_scales_with_trials(monkeypatch):
    import socket
    def blocked(*args, **kwargs):
        raise AssertionError("dry run must not use the network")
    monkeypatch.setattr(socket, "create_connection", blocked)
    one = run_budget.dry_run("v2", ["muse-spark-1.3"], ["guided"], 1)
    ten = run_budget.dry_run("v2", ["muse-spark-1.3"], ["guided"], 10)
    assert one[0]["episodes"] == len(V2)
    assert ten[0]["episodes"] == len(V2) * 10
    assert ten[0]["prompt_tokens"] == pytest.approx(one[0]["prompt_tokens"] * 10, rel=0.001)
    assert ten[0]["cost_usd"] > one[0]["cost_usd"]


def test_execute_without_cap_is_refused():
    with pytest.raises(SystemExit, match="max-usd"):
        run_budget.main(["--suite", "v2", "--execute"])


def test_ledger_stops_before_a_call_that_would_exceed_cap(tmp_path):
    ledger = run_budget.Ledger(0.01, tmp_path / "ledger.json")
    reserved = ledger.reserve("muse-spark-1.3", 1000, 100)
    ledger.record("muse-spark-1.3", {"prompt_tokens": 1000, "completion_tokens": 100}, reserved)
    assert ledger.spent == pytest.approx(run_budget.cost_usd("muse-spark-1.3", 1000, 100))
    # Fill close to the cap, then the next reservation must fail before any call.
    while True:
        try:
            reserved = ledger.reserve("muse-spark-1.3", 1000, 100)
        except run_budget.BudgetExceeded:
            break
        ledger.record("muse-spark-1.3", {"prompt_tokens": 1000, "completion_tokens": 100}, reserved)
    assert ledger.spent <= 0.01
    assert ledger.stopped
    saved = json.loads((tmp_path / "ledger.json").read_text())
    assert saved["calls"] == ledger.calls
    assert saved["spent_usd"] == pytest.approx(round(ledger.spent, 6))


def test_ledger_uses_cached_price_when_usage_reports_cached_tokens():
    ledger = run_budget.Ledger(2)
    reserved = ledger.reserve("muse-spark-1.3", 1_000_000, 0)
    ledger.record("muse-spark-1.3", {"prompt_tokens": 1_000_000, "completion_tokens": 0,
                                     "prompt_tokens_details": {"cached_tokens": 1_000_000}}, reserved)
    assert ledger.spent == pytest.approx(0.15)
