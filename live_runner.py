"""
Live execution for run_budget.py. Imported only when --execute is passed.

Every model call goes through the ledger. Before a call, the ledger reserves a
conservative estimate of that call. If the reservation would exceed --max-usd,
the call is not made and the run stops.
"""

import copy
import json
import math
import os
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path

import eval_harness
from run_budget import BudgetExceeded, Ledger, load_suite, model_profile


class StopRun(Exception):
    pass


def execute_plan(suite, models, prompts, trials, max_usd, ledger_path, out_dir, concurrency=1):
    if concurrency < 1:
        raise ValueError("Concurrency must be at least 1.")
    tasks = load_suite(suite)
    ledger = Ledger(max_usd, ledger_path)
    profiles = {m: model_profile(m) for m in models}
    original_chat = eval_harness.chat
    local = threading.local()
    lock = threading.Lock()
    episodes = []
    interrupted = []
    halted = threading.Event()
    stop_info = {"reason": None, "kind": None}
    totals = {"api_calls": 0, "retries": 0}
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    path = out / ("%s_budgeted_results.json" % suite)
    checkpoint = out / ("%s_budgeted_results.jsonl" % suite)
    for existing in (Path(ledger_path), path, checkpoint):
        if existing.exists():
            raise SystemExit("Refusing to overwrite existing run data: %s" % existing)

    started = datetime.now().strftime("%Y-%m-%d %H:%M PT")

    def halt(kind, reason):
        key = os.environ.get("MODEL_API_KEY")
        if key:
            reason = reason.replace(key, "[redacted]")
        with lock:
            if stop_info["reason"] is None:
                stop_info.update(reason=reason, kind=kind)
            halted.set()

    def guarded_chat(model, messages, tools, temperature, stats, max_retries=4):
        if halted.is_set():
            raise StopRun("Run stopped.")
        state = local.state
        state["turn"] += 1
        profile = profiles[model]
        turn = min(state["turn"], state["cap"])
        prompt_est = profile["prompt_per_turn"] + 2 * profile["prompt_growth"] * turn
        prompt_est += profile.get("extra_prompt_per_turn", 0)
        # Also account for the actual size of this request, including the larger v2 prompts.
        request_bytes = len(json.dumps({"messages": messages, "tools": tools}, ensure_ascii=False).encode("utf-8"))
        prompt_est = max(prompt_est, math.ceil(request_bytes / 3))
        completion_est = max(profile["completion_per_turn"] * 2, 1)
        try:
            reserved = ledger.reserve(model, prompt_est, completion_est)
        except BudgetExceeded as exc:
            halt("budget", str(exc))
            raise StopRun(str(exc))
        if halted.is_set():
            ledger.release(reserved)
            raise StopRun("Run stopped.")
        try:
            # No automatic retries: the first API error stops the whole run.
            data = original_chat(model, messages, tools, temperature, stats, 0)
        except Exception as exc:
            ledger.release(reserved)
            halt("api_error" if isinstance(exc, eval_harness.ApiError) else "error",
                 "%s: %s" % (type(exc).__name__, exc))
            raise StopRun(str(exc))
        usage = data.get("usage") if isinstance(data, dict) else None
        ledger.record(model, usage if isinstance(usage, dict) else {}, reserved)
        if (not isinstance(usage, dict) or "prompt_tokens" not in usage
                or "completion_tokens" not in usage):
            halt("api_error", "The API response did not include token usage, so spending cannot be tracked.")
            raise StopRun(stop_info["reason"])
        return data

    jobs = [(prompt, model, task, trial)
            for trial in range(1, trials + 1)
            for task in tasks
            for model in models
            for prompt in prompts]
    next_job = [0]

    def work(limit=None):
        while not halted.is_set():
            with lock:
                idx = next_job[0]
                if idx >= len(jobs) or (limit is not None and idx >= limit):
                    return
                next_job[0] += 1
            prompt, model, task, trial = jobs[idx]
            if halted.is_set():
                return
            cap = task.get("max_turns", 12)
            local.state = {"turn": 0, "cap": cap}
            stats = {"api_calls": 0, "retries": 0}
            ep = None
            try:
                ep = eval_harness.run_episode(copy.deepcopy(task), model, trial, 0.7, cap, stats, prompt)
                if ep.get("termination") == "api_error":
                    halt("api_error", ep.get("error") or "API error")
                    with lock:
                        interrupted.append(ep)
                    return
                with lock:
                    episodes.append((idx, ep))
                    with checkpoint.open("a", encoding="utf-8") as f:
                        f.write(json.dumps({"index": idx, "episode": ep}, ensure_ascii=False) + "\n")
                    print("%d/%d | %s | %s | %s | trial %s | %s | spent USD %.4f" % (
                        len(episodes), len(jobs), prompt, model, task["id"], trial,
                        "PASS" if ep["passed"] else "FAIL", ledger.spent), flush=True)
            except StopRun:
                with lock:
                    interrupted.append({"task_id": task["id"], "model": model, "trial": trial,
                                        "prompt": prompt, "model_turns_started": local.state["turn"]})
                return
            except Exception as exc:
                halt("error", "%s: %s" % (type(exc).__name__, exc))
                with lock:
                    interrupted.append({"task_id": task["id"], "model": model, "trial": trial,
                                        "prompt": prompt, "model_turns_started": local.state["turn"]})
                return
            finally:
                with lock:
                    totals["api_calls"] += stats["api_calls"]
                    totals["retries"] += stats["retries"]

    eval_harness.chat = guarded_chat
    try:
        # Run one episode first so a blocked account or bad configuration stops before parallel work.
        work(limit=1)
        if not halted.is_set() and len(jobs) > 1:
            if concurrency == 1:
                work()
            else:
                with ThreadPoolExecutor(max_workers=concurrency) as ex:
                    futures = [ex.submit(work) for _ in range(concurrency)]
                    for f in futures:
                        f.result()
    except BaseException as exc:
        halt("interrupted", "%s: %s" % (type(exc).__name__, exc))
        raise
    finally:
        eval_harness.chat = original_chat
        ordered = [ep for _, ep in sorted(episodes, key=lambda x: x[0])]
        path.write_text(json.dumps({
            "run": {"timestamp": started, "finished": datetime.now().strftime("%Y-%m-%d %H:%M PT"),
                    "suite": suite, "models": models, "prompts": prompts, "trials": trials,
                    "task_count": len(tasks), "temperature": 0.7, "concurrency": concurrency,
                    "max_usd": max_usd, "spent_usd": round(ledger.spent, 6),
                    "stopped": stop_info["reason"], "stop_kind": stop_info["kind"],
                    "api_calls": totals["api_calls"], "retries": totals["retries"]},
            "episodes": ordered,
            "interrupted_episodes": interrupted,
        }, indent=1, ensure_ascii=False), encoding="utf-8")

    print("Spent USD %.4f of cap USD %.4f. Wrote %s" % (ledger.spent, max_usd, path))
    if halted.is_set():
        print(stop_info["reason"])
        return 3 if stop_info["kind"] == "budget" else 4
    return 0
