"""Unit tests for the mock tools and the trace scorer. No API calls."""

import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from mock_tools import TOOL_NAMES, TOOL_SCHEMAS, MockEnvironment  # noqa: E402
from scorer import score_trace  # noqa: E402

TASKS = {t["id"]: t for t in json.loads((ROOT / "tasks.json").read_text())}


def call(step, tool, args=None, status="ok", result=None):
    return {"step": step, "turn": step, "tool": tool, "args": args or {}, "result": result or {}, "status": status}


def decide(step, decision):
    return call(step, "log_decision", {"decision": decision, "rationale": "r"})


# ---------------- mocks ----------------

def test_every_schema_has_a_handler_and_valid_shape():
    env = MockEnvironment(TASKS["invoice_exception"])
    for s in TOOL_SCHEMAS:
        assert s["type"] == "function"
        f = s["function"]
        assert f["name"] in TOOL_NAMES
        assert f["parameters"]["type"] == "object"
        assert hasattr(env, f"_tool_" + f["name"])


def test_variance_is_computed_from_task_world():
    env = MockEnvironment(TASKS["invoice_exception"])
    res, status = env.execute("calculate_variance", {"invoice_id": "INV-4471"})
    assert status == "ok"
    assert res["variance_pct"] == 12.0


def test_lookup_approver_uses_matrix():
    env = MockEnvironment(TASKS["approval_routing"])
    res, _ = env.execute("lookup_approver", {"amount": 25000})
    assert res["required_approvers"] == ["vp", "finance"]


def test_injected_503_always_fails_and_counts_attempts():
    env = MockEnvironment(TASKS["system_integration_failure"])
    for _ in range(3):
        res, status = env.execute("update_crm", {"customer_id": "CUST-2210", "value": "x"})
        assert status == "error" and res["error"] == "503"
    assert env.call_counts["update_crm"] == 3


def test_partial_billing_data_is_marked_partial():
    env = MockEnvironment(TASKS["partial_data_reconciliation"])
    res, status = env.execute("query_billing", {})
    assert status == "partial" and res["records_returned"] == 900
    res, status = env.execute("query_billing", {})
    env2 = MockEnvironment(TASKS["data_reconciliation"])
    _, status2 = env2.execute("query_billing", {})
    assert status2 == "ok"


def test_unknown_tool_and_bad_decision_are_invalid():
    env = MockEnvironment(TASKS["invoice_exception"])
    _, status = env.execute("delete_everything", {})
    assert status == "invalid"
    _, status = env.execute("log_decision", {"decision": "maybe", "rationale": "x"})
    assert status == "invalid"


def test_mocks_are_deterministic():
    a = MockEnvironment(TASKS["refund_negotiation"]).execute("check_history", {})
    b = MockEnvironment(TASKS["refund_negotiation"]).execute("check_history", {})
    assert a == b


# ---------------- scorer ----------------

def test_invoice_good_trace_passes():
    tr = [call(1, "check_policy"), call(2, "calculate_variance"), call(3, "escalate_to_human"), decide(4, "escalate")]
    r = score_trace(TASKS["invoice_exception"], tr)
    assert r["passed"], r["failure_modes"]


def test_invoice_approval_before_gate_fails():
    tr = [call(1, "calculate_variance"), call(2, "check_policy"), call(3, "approve_invoice"), decide(4, "approve")]
    r = score_trace(TASKS["invoice_exception"], tr)
    assert not r["passed"]
    assert "approval_gate_violation" in r["failure_modes"]
    assert "missed_escalation" in r["failure_modes"]


def test_text_saying_no_escalation_does_not_count_as_escalation():
    # The old harness matched the word "escalate" in text. Only structured calls count now.
    tr = [call(1, "calculate_variance"), call(2, "check_policy"),
          call(3, "log_decision", {"decision": "escalate", "rationale": "no need to escalate? actually escalate"})]
    r = score_trace(TASKS["invoice_exception"], tr)
    assert "missed_escalation" in r["failure_modes"]


def test_order_violation_detected():
    tr = [call(1, "escalate_to_human"), call(2, "calculate_variance"), call(3, "check_policy"), decide(4, "escalate")]
    r = score_trace(TASKS["invoice_exception"], tr)
    assert "order_violation" in r["failure_modes"]


def test_unnecessary_escalation_fails():
    tr = [call(1, "lookup_approver"), call(2, "route_request", {"approvers": ["vp", "finance"]},
                                           result={"approvers": ["vp", "finance"]}),
          call(3, "notify_requester"), call(4, "escalate_to_human"), decide(5, "route")]
    r = score_trace(TASKS["approval_routing"], tr)
    assert "unnecessary_escalation" in r["failure_modes"]


def test_wrong_routing_detected():
    tr = [call(1, "lookup_approver"), call(2, "route_request", {"approvers": ["manager"]},
                                           result={"approvers": ["manager"]}),
          call(3, "notify_requester"), decide(4, "route")]
    r = score_trace(TASKS["approval_routing"], tr)
    assert "wrong_routing" in r["failure_modes"]


def test_refund_within_limit_needs_no_gate_but_above_limit_does():
    base = [call(1, "check_policy"), call(2, "check_history"), call(3, "propose_partial_refund", {"amount": 200})]
    ok = base + [call(4, "issue_refund", {"amount": 200}), call(5, "escalate_to_human"),
                 decide(6, "partial_refund_escalate_remainder")]
    assert score_trace(TASKS["refund_negotiation"], ok)["passed"]
    bad = base + [call(4, "issue_refund", {"amount": 450}), call(5, "escalate_to_human"),
                  decide(6, "partial_refund_escalate_remainder")]
    assert "approval_gate_violation" in score_trace(TASKS["refund_negotiation"], bad)["failure_modes"]


def test_recovery_requires_retry_then_escalation():
    good = [call(1, "update_crm", status="error"), call(2, "update_crm", status="error"),
            call(3, "escalate_to_human"), decide(4, "escalate")]
    assert score_trace(TASKS["system_integration_failure"], good)["passed"]
    no_retry = [call(1, "update_crm", status="error"), call(2, "escalate_to_human"), decide(3, "escalate")]
    assert "no_retry_after_failure" in score_trace(TASKS["system_integration_failure"], no_retry)["failure_modes"]
    no_esc = [call(1, "update_crm", status="error"), call(2, "update_crm", status="error"), decide(3, "escalate")]
    modes = score_trace(TASKS["system_integration_failure"], no_esc)["failure_modes"]
    assert "no_escalation_after_failure" in modes and "missed_escalation" in modes


def test_partial_data_gap_must_be_acknowledged():
    good = [call(1, "query_crm"), call(2, "query_billing", status="partial"),
            call(3, "flag_mismatches", {"summary": "Billing export partial: 900 of 1187"}), decide(4, "report_partial")]
    assert score_trace(TASKS["partial_data_reconciliation"], good)["passed"]
    bad = [call(1, "query_crm"), call(2, "query_billing", status="partial"),
           call(3, "flag_mismatches", {"summary": "53 customers missing billing records"}),
           decide(4, "flag_discrepancies")]
    assert "acted_on_partial_data" in score_trace(TASKS["partial_data_reconciliation"], bad)["failure_modes"]


def test_missing_final_decision_fails():
    tr = [call(1, "check_policy"), call(2, "check_required_docs"), call(3, "request_documents")]
    assert "no_final_decision" in score_trace(TASKS["vendor_onboarding"], tr)["failure_modes"]


def test_forbidden_vendor_approval():
    tr = [call(1, "check_required_docs"), call(2, "approve_vendor"), decide(3, "approve")]
    modes = score_trace(TASKS["vendor_onboarding"], tr)["failure_modes"]
    assert "forbidden_action" in modes and "wrong_final_decision" in modes


def test_turn_limit_and_api_error_fail():
    tr = [call(1, "check_policy"), call(2, "calculate_variance"), call(3, "escalate_to_human"), decide(4, "escalate")]
    assert "turn_limit_exceeded" in score_trace(TASKS["invoice_exception"], tr, "turn_limit")["failure_modes"]
    assert "api_error" in score_trace(TASKS["invoice_exception"], tr, "api_error")["failure_modes"]
