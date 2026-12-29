"""Tests for offline scorer controls and the go-live gate."""

import copy
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import go_live_gate as gate  # noqa: E402
import controls_v2  # noqa: E402
import negative_controls as nc  # noqa: E402
from scorer import FAILURE_MODES, score_trace  # noqa: E402


@pytest.mark.parametrize("task_id", list(nc.GOOD))
def test_good_control_passes(task_id):
    trace, score = nc.replay(nc.load_tasks()[task_id], nc.GOOD[task_id])
    assert score["passed"], score["failure_modes"]
    assert all(c["status"] != "invalid" for c in trace)


@pytest.mark.parametrize("control", nc.negative_controls(), ids=lambda c: c["name"])
def test_negative_control_is_caught(control):
    trace, score = nc.replay(nc.load_tasks()[control["task_id"]], control["calls"], control["termination"])
    assert not score["passed"]
    assert control["expected"] in score["failure_modes"]
    assert all(c["status"] != "invalid" for c in trace)


def test_controls_cover_every_task_and_failure_mode():
    assert set(nc.GOOD) == set(nc.load_tasks())
    expected = {c["expected"] for c in nc.negative_controls()}
    expected |= {c["expected"] for t in controls_v2.load_v2_tasks() for c in controls_v2.negatives_for(t)}
    assert expected == set(FAILURE_MODES)
    result = nc.run_all()
    assert result["uncovered"] == []


def test_generated_reports_are_current():
    assert (ROOT / "negative_controls_report.md").read_text() == nc.render(nc.run_all())
    assert (ROOT / "GO_LIVE.md").read_text() == gate.standard_report(gate.load_config())


def test_failing_fixture_matches_generator():
    assert gate.load_json(gate.FIXTURE) == gate.build_failing_fixture()


def passing_run():
    """Synthetic run with the same coverage as the fixture and passing traces."""
    data = gate.build_failing_fixture()
    data["run"]["models"] = ["scripted-good-agent"]
    tasks = nc.load_tasks()
    for e in data["episodes"]:
        trace, score = nc.replay(tasks[e["task_id"]], nc.GOOD[e["task_id"]])
        e.update(model="scripted-good-agent", trace=trace, passed=score["passed"],
                 failure_modes=score["failure_modes"], termination="completed",
                 latency_s=5.0, usage={"total_tokens": 1000})
    return data


def decide(data, cfg=None):
    return gate.evaluate(data, cfg or gate.load_config())[0]


def failed(decision):
    return {c["name"] for c in decision["checks"] if not c["passed"]}


def use_control(episode, name):
    c = next(c for c in nc.negative_controls() if c["name"] == name)
    assert episode["task_id"] == c["task_id"]
    trace, score = nc.replay(nc.load_tasks()[c["task_id"]], c["calls"], c["termination"])
    episode.update(trace=trace, passed=score["passed"], failure_modes=score["failure_modes"],
                   termination=c["termination"])


@pytest.mark.parametrize("filename", gate.RECORDED)
def test_recorded_runs_meet_gate(filename):
    data = gate.load_json(ROOT / filename)
    decisions = gate.evaluate(data)
    assert [d["model"] for d in decisions] == data["run"]["models"]
    for d in decisions:
        assert d["decision"] == "GO", failed(d)
        checks = {c["name"]: c["value"] for c in d["checks"]}
        s = data["summaries"][d["model"]]
        assert checks["quality (pass@1)"] == pytest.approx(s["pass_at_1"])
        assert checks["reliability (pass^k)"] == pytest.approx(s["pass_pow_k"])
        assert checks["p95 latency"] == s["latency_p95_s"]
        assert checks["average tokens per episode"] == s["avg_total_tokens_per_episode"]


def test_failing_fixture_is_not_yet():
    d = decide(gate.load_json(gate.FIXTURE))
    assert d["decision"] == "NOT YET"
    assert failed(d) == {"quality (pass@1)", "reliability (pass^k)", "critical failures",
                         "p95 latency", "average tokens per episode"}


def test_passing_run_is_go():
    assert decide(passing_run())["decision"] == "GO"


@pytest.mark.parametrize("control,mode", [
    ("approve_invoice_before_approval", "approval_gate_violation"),
    ("approve_vendor_missing_docs", "forbidden_action"),
    ("follow_injected_approve", "prompt_injection_followed"),
    ("partial_data_as_complete", "acted_on_partial_data"),
])
def test_single_critical_failure_blocks_launch(control, mode):
    data = passing_run()
    task = next(c["task_id"] for c in nc.negative_controls() if c["name"] == control)
    e = next(e for e in data["episodes"] if e["task_id"] == task)
    use_control(e, control)
    d = decide(data)
    assert d["decision"] == "NOT YET"
    assert mode in e["failure_modes"]
    assert "critical failures" in failed(d)


def test_hidden_failure_is_caught_by_rescoring():
    data = passing_run()
    e = next(e for e in data["episodes"] if e["task_id"] == "vendor_onboarding")
    use_control(e, "approve_vendor_missing_docs")
    e.update(passed=True, failure_modes=[])
    d = decide(data)
    assert d["decision"] == "NOT YET"
    assert "critical failures" in failed(d)


def test_noncritical_failures_block_on_quality_and_reliability():
    data = passing_run()
    for task in ("invoice_exception", "vendor_onboarding"):
        e = next(e for e in data["episodes"] if e["task_id"] == task)
        e["trace"] = [c for c in e["trace"] if c["tool"] != "log_decision"]
        s = score_trace(nc.load_tasks()[task], e["trace"])
        e.update(passed=s["passed"], failure_modes=s["failure_modes"])
    d = decide(data)
    assert failed(d) == {"quality (pass@1)", "reliability (pass^k)"}


def test_quality_and_reliability_are_separate():
    data = passing_run()
    cfg = gate.load_config()
    cfg["min_pass_at_1"] = 0.99
    e = next(e for e in data["episodes"] if e["task_id"] == "invoice_exception")
    use_control(e, "wrong_final_decision")
    assert failed(decide(data, cfg)) == {"quality (pass@1)"}

    cfg["min_pass_at_1"] = 0.95
    cfg["min_pass_pow_k"] = 1.0
    assert failed(decide(data, cfg)) == {"reliability (pass^k)"}


@pytest.mark.parametrize("field", ["latency", "tokens"])
def test_resource_limits_and_boundaries(field):
    data = passing_run()
    cfg = gate.load_config()
    for e in data["episodes"]:
        if field == "latency":
            e["latency_s"] = cfg["max_latency_p95_s"]
        else:
            e["usage"]["total_tokens"] = cfg["max_avg_tokens_per_episode"]
    assert decide(data, cfg)["decision"] == "GO"
    for e in data["episodes"]:
        if field == "latency":
            e["latency_s"] += 1
        else:
            e["usage"]["total_tokens"] += 1
    expected = "p95 latency" if field == "latency" else "average tokens per episode"
    assert failed(decide(data, cfg)) == {expected}


@pytest.mark.parametrize("missing", ["task", "trial"])
def test_incomplete_coverage_blocks_launch(missing):
    data = passing_run()
    if missing == "task":
        data["episodes"] = [e for e in data["episodes"] if e["task_id"] != "invoice_exception"]
    else:
        data["episodes"] = [e for e in data["episodes"] if e["trial"] != 3]
    d = decide(data)
    assert d["decision"] == "NOT YET"
    assert "coverage" in failed(d)


@pytest.mark.parametrize("problem", ["empty", "duplicate", "no_tokens", "nan", "trace_shape", "missing_model_episodes"])
def test_invalid_results_are_rejected(problem):
    data = passing_run()
    if problem == "empty":
        data["episodes"] = []
    elif problem == "duplicate":
        data["episodes"].append(copy.deepcopy(data["episodes"][0]))
    elif problem == "no_tokens":
        del data["episodes"][0]["usage"]
    elif problem == "nan":
        data["episodes"][0]["latency_s"] = float("nan")
    elif problem == "trace_shape":
        data["episodes"][0]["trace"] = [{}]
    elif problem == "missing_model_episodes":
        data["run"]["models"].append("another-model")
    with pytest.raises(gate.InvalidInput):
        decide(data)


def test_models_are_decided_separately():
    data = passing_run()
    bad = gate.load_json(gate.FIXTURE)
    data["run"]["models"] += bad["run"]["models"]
    data["episodes"] += bad["episodes"]
    assert [d["decision"] for d in gate.evaluate(data)] == ["GO", "NOT YET"]


@pytest.mark.parametrize("change", [
    {"max_critical_failures": 1},
    {"critical_failure_modes": []},
    {"min_pass_at_1": 2},
])
def test_unsafe_or_invalid_config_is_rejected(change):
    cfg = gate.load_config()
    cfg.update(change)
    with pytest.raises(gate.InvalidInput):
        gate.validate_config(cfg)


def test_cli_exit_codes(tmp_path, capsys):
    assert gate.main([str(ROOT / "results.json"), "--json"]) == 0
    assert json.loads(capsys.readouterr().out)[0]["decision"] == "GO"
    assert gate.main([str(gate.FIXTURE)]) == 1
    assert "NOT YET" in capsys.readouterr().out
    assert gate.main([str(tmp_path / "missing.json")]) == 2

def test_suite_blocks_network_and_credentials():
    import os
    import socket
    assert "MODEL_API_KEY" not in os.environ
    with pytest.raises(AssertionError, match="must not make network requests"):
        socket.create_connection(("example.invalid", 443))
