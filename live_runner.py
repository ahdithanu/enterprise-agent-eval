"""
Live execution for run_budget.py. Imported only when --execute is passed.

Every model call goes through the ledger. Before a call, the ledger reserves a
conservative estimate of that call. If the reservation would exceed --max-usd,
the call is not made and the run stops.
"""

import json
from datetime import datetime
from pathlib import Path

import eval_harness
from run_budget import HERE, BudgetExceeded, Ledger, estimate_episode, load_suite, model_profile


def execute_plan(suite, models, prompts, trials, max_usd, ledger_path, out_dir):
    tasks = load_suite(suite)
    ledger = Ledger(max_usd, ledger_path)
    profiles = {m: model_profile(m) for m in models}
    original_chat = eval_harness.chat
    state = {"turn": 0, "model": None, "cap": 12}

    def guarded_chat(model, messages, tools, temperature, stats, max_retries=4):
        state["turn"] += 1
        profile = profiles[model]
        # One call sends the conversation so far. Estimate it as the average prompt
        # per turn at this turn number, and add the v2 schema and handbook overhead
        # already included in the dry-run profile adjustment if present.
        turn = min(state["turn"], state["cap"])
        prompt_est = profile["prompt_per_turn"] + 2 * profile["prompt_growth"] * turn
        prompt_est += profile.get("extra_prompt_per_turn", 0)
        completion_est = profile["completion_per_turn"] * 2
        reserved = ledger.reserve(model, prompt_est, completion_est)
        try:
            data = original_chat(model, messages, tools, temperature, stats, max_retries)
        except Exception:
            ledger.release(reserved)
            raise
        ledger.record(model, data.get("usage") or {}, reserved)
        return data

    eval_harness.chat = guarded_chat
    episodes = []
    stopped = None
    stats = {"api_calls": 0, "retries": 0}
    try:
        for prompt in prompts:
            for model in models:
                for task in tasks:
                    for trial in range(1, trials + 1):
                        if ledger.stopped:
                            raise BudgetExceeded("Budget cap reached.")
                        state["turn"] = 0
                        state["model"] = model
                        state["cap"] = task.get("max_turns", 12)
                        try:
                            ep = eval_harness.run_episode(task, model, trial, 0.7, state["cap"], stats, prompt)
                        except BudgetExceeded as exc:
                            stopped = str(exc)
                            raise
                        episodes.append(ep)
                        print("%s | %s | %s | trial %s | %s | spent USD %.4f" % (
                            prompt, model, task["id"], trial, "PASS" if ep["passed"] else "FAIL", ledger.spent),
                            flush=True)
    except BudgetExceeded as exc:
        stopped = stopped or str(exc)
    finally:
        eval_harness.chat = original_chat

    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    path = out / ("%s_budgeted_results.json" % suite)
    path.write_text(json.dumps({
        "run": {"timestamp": datetime.now().strftime("%Y-%m-%d %H:%M PT"), "suite": suite,
                "models": models, "prompts": prompts, "trials": trials, "max_usd": max_usd,
                "spent_usd": round(ledger.spent, 6), "stopped": stopped, "api_calls": stats["api_calls"]},
        "episodes": episodes,
    }, indent=1, ensure_ascii=False), encoding="utf-8")
    print("Spent USD %.4f of cap USD %.4f. Wrote %s" % (ledger.spent, max_usd, path))
    if stopped:
        print(stopped)
        return 3
    return 0
