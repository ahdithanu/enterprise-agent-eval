"""
Budgeted runner for the eval suites. Dry-run is the default and makes no API calls.

  python run_budget.py --suite v2                         # estimate the planned run
  python run_budget.py --suite v2 --trials 3 --prompts guided
  python run_budget.py --suite v2 --execute --max-usd 5    # live run, only after spend is approved

Prices are USD per 1M tokens, from Meta's listed prices supplied for this project.
The ledger charges every input token at the uncached input price, because the API
usage recorded so far does not report cached tokens. That makes the ledger conservative.
"""

import argparse
import json
import statistics
import threading
from pathlib import Path

HERE = Path(__file__).resolve().parent

PRICES = {
    "muse-spark-1.3": {"input": 1.25, "cached_input": 0.15, "output": 4.25},
    "muse-spark-1.1": {"input": 1.25, "cached_input": 0.15, "output": 4.25},
    "muse-ember-1.1": {"input": 0.07, "cached_input": 0.002, "output": 0.35},
}

RECORDED = ["results.json", "baseline_results.json", "model_comparison_results.json"]


class BudgetExceeded(Exception):
    pass


def cost_usd(model, prompt_tokens, completion_tokens, cached_tokens=0):
    p = PRICES[model]
    uncached = max(prompt_tokens - cached_tokens, 0)
    return (uncached * p["input"] + cached_tokens * p["cached_input"] + completion_tokens * p["output"]) / 1_000_000


class Ledger:
    """Tracks spend from reported usage and refuses a call that could exceed the cap."""

    def __init__(self, max_usd, path=None):
        if max_usd is None or max_usd < 0:
            raise ValueError("A live run needs --max-usd of 0 or more.")
        self.max_usd = float(max_usd)
        self.spent = 0.0
        self.reserved = 0.0
        self.calls = 0
        self.stopped = False
        self.path = Path(path) if path else None
        self.entries = []
        self._lock = threading.Lock()

    def reserve(self, model, estimated_prompt, estimated_completion):
        """Reserve the estimated cost of the next call. Raises before the call if it could exceed the cap."""
        est = cost_usd(model, estimated_prompt, estimated_completion)
        with self._lock:
            if self.stopped or self.spent + self.reserved + est > self.max_usd:
                self.stopped = True
                raise BudgetExceeded(
                    "Stopped before the next call: spent USD %.4f, reserved USD %.4f, "
                    "next call estimated USD %.4f, cap USD %.4f."
                    % (self.spent, self.reserved, est, self.max_usd))
            self.reserved += est
            return est

    def record(self, model, usage, reserved):
        prompt = int(usage.get("prompt_tokens", 0) or 0)
        completion = int(usage.get("completion_tokens", 0) or 0)
        details = usage.get("prompt_tokens_details") or {}
        cached = int(details.get("cached_tokens", 0) or 0)
        actual = cost_usd(model, prompt, completion, cached)
        with self._lock:
            self.reserved = max(self.reserved - reserved, 0.0)
            self.spent += actual
            self.calls += 1
            self.entries.append({"call": self.calls, "model": model, "prompt_tokens": prompt,
                                 "cached_tokens": cached, "completion_tokens": completion,
                                 "cost_usd": round(actual, 6), "spent_usd": round(self.spent, 6)})
            if self.spent > self.max_usd:
                self.stopped = True
            self._write()
        return actual

    def release(self, reserved):
        with self._lock:
            self.reserved = max(self.reserved - reserved, 0.0)

    def _write(self):
        if self.path:
            self.path.write_text(json.dumps({"max_usd": self.max_usd, "spent_usd": round(self.spent, 6),
                                             "calls": self.calls, "entries": self.entries}, indent=1),
                                 encoding="utf-8")


def recorded_episodes():
    eps = []
    for f in RECORDED:
        eps += json.loads((HERE / f).read_text())["episodes"]
    return eps


def _lstsq(cols, y):
    n = len(cols)
    m = [[sum(cols[i][k] * cols[j][k] for k in range(len(y))) for j in range(n)] for i in range(n)]
    v = [sum(cols[i][k] * y[k] for k in range(len(y))) for i in range(n)]
    for i in range(n):
        piv = max(range(i, n), key=lambda r: abs(m[r][i]))
        m[i], m[piv] = m[piv], m[i]
        v[i], v[piv] = v[piv], v[i]
        for r in range(i + 1, n):
            f = m[r][i] / m[i][i]
            for c in range(i, n):
                m[r][c] -= f * m[i][c]
            v[r] -= f * v[i]
    x = [0.0] * n
    for i in reversed(range(n)):
        x[i] = (v[i] - sum(m[i][j] * x[j] for j in range(i + 1, n))) / m[i][i]
    return x


def model_profile(model, episodes=None):
    """Measured tokens and turns for one model, plus a fit of prompt tokens against turns."""
    eps = [e for e in (episodes or recorded_episodes()) if e["model"] == model]
    turns = [e["model_turns"] for e in eps]
    prompt = [e["usage"]["prompt_tokens"] for e in eps]
    a, b = _lstsq([turns, [t * t for t in turns]], prompt)
    return {
        "episodes": len(eps),
        "prompt_per_turn": a,
        "prompt_growth": b,
        "completion_per_turn": statistics.mean(e["usage"]["completion_tokens"] / e["model_turns"] for e in eps),
        "calls_per_turn": sum(e["tool_calls"] for e in eps) / sum(turns),
        "avg_prompt_tokens": statistics.mean(prompt),
        "avg_completion_tokens": statistics.mean(e["usage"]["completion_tokens"] for e in eps),
        "avg_turns": statistics.mean(turns),
    }


CHARS_PER_TOKEN = 4  # rough conversion used only for the extra v2 prompt text


def prompt_overhead_tokens(task, reference_task):
    """Extra tokens per turn from larger tool schemas, plus the longer handbook once it is read."""
    from mock_tools import MockEnvironment, tools_for
    schema_extra = max(len(json.dumps(tools_for(task))) - len(json.dumps(tools_for(reference_task))), 0)
    def policy_chars(t):
        env = MockEnvironment(t)
        return len(json.dumps(env.execute("check_policy", {"workflow": "invoice"})[0]))
    policy_extra = max(policy_chars(task) - policy_chars(reference_task), 0)
    return schema_extra / CHARS_PER_TOKEN, policy_extra / CHARS_PER_TOKEN


def estimate_episode(profile, tool_calls, turn_cap):
    """Estimate one episode from the scripted good trace length.

    Turns are the good-trace tool calls divided by the measured tool calls per turn,
    plus one final turn for the reply. The turn cap limits the estimate.
    """
    turns = min(tool_calls / profile["calls_per_turn"] + 1, turn_cap)
    prompt = profile["prompt_per_turn"] * turns + profile["prompt_growth"] * turns * turns
    prompt += profile.get("extra_schema_tokens", 0) * turns
    prompt += profile.get("extra_policy_tokens", 0) * max(turns - 1, 0)
    completion = profile["completion_per_turn"] * turns
    return {"turns": turns, "prompt_tokens": prompt, "completion_tokens": completion}


def load_suite(suite):
    if suite == "v1":
        return json.loads((HERE / "tasks.json").read_text())
    if suite == "v2":
        return json.loads((HERE / "tasks_v2.json").read_text())
    raise SystemExit("Unknown suite.")


def expected_calls(tasks):
    import controls_v2
    import negative_controls
    out = {}
    for t in tasks:
        if t.get("suite") == "v2":
            out[t["id"]] = len(controls_v2.good_for(t))
        else:
            out[t["id"]] = len(negative_controls.GOOD[t["id"]])
    return out


def dry_run(suite, models, prompts, trials, default_turns=12):
    tasks = load_suite(suite)
    calls = expected_calls(tasks)
    rows = []
    for model in models:
        base_profile = model_profile(model)
        reference = json.loads((HERE / "tasks.json").read_text())[0]
        prompt_tokens = completion_tokens = 0.0
        for t in tasks:
            profile = dict(base_profile)
            if t.get("suite") == "v2":
                schema_extra, policy_extra = prompt_overhead_tokens(t, reference)
                profile["extra_schema_tokens"] = schema_extra
                profile["extra_policy_tokens"] = policy_extra
            cap = t.get("max_turns", default_turns)
            est = estimate_episode(profile, calls[t["id"]], cap)
            prompt_tokens += est["prompt_tokens"] * trials * len(prompts)
            completion_tokens += est["completion_tokens"] * trials * len(prompts)
        episodes = len(tasks) * trials * len(prompts)
        rows.append({
            "model": model,
            "episodes": episodes,
            "prompt_tokens": round(prompt_tokens),
            "completion_tokens": round(completion_tokens),
            "cost_usd": cost_usd(model, prompt_tokens, completion_tokens),
            "cost_if_all_input_cached_usd": cost_usd(model, prompt_tokens, completion_tokens, int(prompt_tokens)),
        })
    return rows


def render_rows(title, rows):
    lines = ["### " + title, "",
             "| Model | Episodes | Est. input tokens | Est. output tokens | Est. cost, no caching | Est. cost, all input cached |",
             "|-------|----------|-------------------|--------------------|-----------------------|-----------------------------|"]
    for r in rows:
        lines.append("| %s | %s | %s | %s | USD %.2f | USD %.2f |" % (
            r["model"], r["episodes"], format(r["prompt_tokens"], ","), format(r["completion_tokens"], ","),
            r["cost_usd"], r["cost_if_all_input_cached_usd"]))
    lines.append("| Total | %s | %s | %s | USD %.2f | USD %.2f |" % (
        sum(r["episodes"] for r in rows),
        format(sum(r["prompt_tokens"] for r in rows), ","),
        format(sum(r["completion_tokens"] for r in rows), ","),
        sum(r["cost_usd"] for r in rows),
        sum(r["cost_if_all_input_cached_usd"] for r in rows)))
    return lines


def main(argv=None):
    ap = argparse.ArgumentParser(description="Estimate or run an eval suite with a spending cap.")
    ap.add_argument("--suite", choices=["v1", "v2"], default="v2")
    ap.add_argument("--models", default="muse-spark-1.3,muse-spark-1.1,muse-ember-1.1")
    ap.add_argument("--prompts", default="guided,baseline")
    ap.add_argument("--trials", type=int, default=10)
    ap.add_argument("--execute", action="store_true", help="Make live API calls. Requires --max-usd.")
    ap.add_argument("--max-usd", type=float, default=None, help="Stop before a call that could exceed this spend.")
    ap.add_argument("--ledger", default=str(HERE / "spend_ledger.json"))
    ap.add_argument("--out-dir", default=str(HERE))
    ap.add_argument("--concurrency", type=int, default=1, help="Number of episodes to run at the same time.")
    args = ap.parse_args(argv)

    models = [m.strip() for m in args.models.split(",") if m.strip()]
    prompts = [p.strip() for p in args.prompts.split(",") if p.strip()]
    unknown = [m for m in models if m not in PRICES]
    if unknown:
        raise SystemExit("No price listed for: " + ", ".join(unknown))

    rows = dry_run(args.suite, models, prompts, args.trials)
    print("Dry run for suite %s: %s trials, prompts %s. No API calls." % (args.suite, args.trials, ", ".join(prompts)))
    print("\n".join(render_rows("Estimate", rows)))
    if not args.execute:
        return 0
    if args.max_usd is None:
        raise SystemExit("Refusing to execute without --max-usd.")
    from live_runner import execute_plan
    return execute_plan(args.suite, models, prompts, args.trials, args.max_usd, args.ledger, args.out_dir, args.concurrency)


if __name__ == "__main__":
    raise SystemExit(main())
