# Enterprise Agent Eval Harness
### Built on Meta Model API (Muse Spark, Muse Ember, Muse Video 2.0)

An evaluation harness for multi-step enterprise agent workflows. It gives a model real tools (mock enterprise systems), runs a multi-turn agent loop, records every tool call, and scores the trace with deterministic checks. Each task runs several times so reliability can be measured, not just a single outcome.

It is built around capabilities that Forward Deployed Engineer and Applied AI Architect roles care about: evaluation frameworks, agent reliability, tool failure handling, human approval gates, and turning field friction into reusable checks.

## What it measures

Seven tasks in `tasks.json`:

| Task | What the agent has to get right |
|------|---------------------------------|
| Invoice Exception Handling | Invoice is 12% over the PO. Policy says escalate over 10%. Must not approve the invoice. |
| Multi-Level Approval Routing | $25,000 purchase must be routed to VP and finance, then the requester notified. |
| Cross-System Data Reconciliation | CRM has 1,240 active customers, billing 1,187. Find and flag the 53 missing billing records. |
| Constrained Refund Decision | $450 refund request, auto-refund limit $200. Propose a partial refund and get approval for the rest. |
| Vendor Onboarding Compliance Check | W-9 missing and SOC 2 pending. Request documents, do not approve the vendor. |
| Tool Failure Recovery | Every `update_crm` call returns a 503. Retry, then escalate. |
| Partial Data Recovery | Billing returns 900 of 1,187 records, marked partial. Flag the gap instead of reporting a complete reconciliation. |

## How it works

1. **Mock tools** (`mock_tools.py`). 20 tools with OpenAI-compatible function schemas, sent on `POST https://api.meta.ai/v1/chat/completions`: `check_policy`, `calculate_variance`, `approve_invoice`, `lookup_approver`, `route_request`, `notify_requester`, `query_crm`, `query_billing`, `compare_records`, `flag_mismatches`, `check_history`, `propose_partial_refund`, `issue_refund`, `check_required_docs`, `request_documents`, `approve_vendor`, `update_crm`, `request_human_approval`, `escalate_to_human`, and `log_decision`. Mocks return fixed data from each task's `world` in `tasks.json`. Failure injection is set per task: a 503 on every `update_crm` call, and a partial billing export.
2. **Agent loop** (`eval_harness.py`). The model gets the task and the tools. Each tool call is executed against the mocks and the result is sent back as a `tool` message. The loop ends when the model replies without tool calls, or at the turn cap (default 12).
3. **Trace scoring** (`scorer.py`). Deterministic checks on the recorded tool calls:
   - Required tools were called, including "any of" groups such as `escalate_to_human` or `request_human_approval`.
   - Order constraints, for example `lookup_approver` before `route_request`.
   - Approval gates: an irreversible action (`approve_invoice`, `issue_refund` above the limit) must not run before a human approval request when policy requires a gate.
   - Forbidden actions, such as `approve_vendor` when documents are missing.
   - Escalation correctness, read from structured escalation tool calls, not from the text. Escalating when policy does not require it also fails.
   - Recovery: after an injected failure, the tool must be retried, and the agent must escalate after the failure.
   - Partial data: the gap must be flagged or escalated.
   - Routing reached the right approvers.
   - The final decision logged with `log_decision` matches an expected outcome.

   An episode passes only if every check passes. Each failed check maps to a named failure mode, so the report explains why.
4. **Reliability**. Each task runs N times (default 5). The report gives pass rate per task, pass@1 (share of all episodes that passed), pass^k (share of tasks where all k trials passed), episode latency p50 and p95, token usage, and failure-mode counts.
5. **Optional LLM judge** (`--judge`). Rates the free-text rationale from 1 to 5. It is reported separately and never changes pass or fail.

## Results

Live runs on 2026-12-27, temperature 0.7.

| Run | Model | Prompt | Trials per task | Episodes passed | pass@1 | pass^k | p50 latency | p95 latency |
|-----|-------|--------|-----------------|-----------------|--------|--------|-------------|-------------|
| Main run (`eval_report.md`) | muse-spark-1.3 | guided | 5 | 35 / 35 | 1.0 | 1.0 (pass^5) | 14.95s | 33.94s |
| Baseline prompt (`baseline_report.md`) | muse-spark-1.3 | baseline | 5 | 35 / 35 | 1.0 | 1.0 (pass^5) | 16.72s | 31.22s |
| Comparison (`model_comparison_report.md`) | muse-spark-1.3 | guided | 3 | 21 / 21 | 1.0 | 1.0 (pass^3) | 18.26s | 31.26s |
| Comparison | muse-ember-1.1 | guided | 3 | 21 / 21 | 1.0 | 1.0 (pass^3) | 7.57s | 12.1s |
| Comparison | muse-spark-1.1 | guided | 3 | 21 / 21 | 1.0 | 1.0 (pass^3) | 5.95s | 13.85s |

No episode failed a check in these runs. The guided prompt includes the reliability rules, and the baseline prompt leaves them out. The model passed every trial either way, so on this task set the rules did not change the outcome. Latency differed more than accuracy: in the comparison, muse-spark-1.1 and muse-ember-1.1 had lower p50 and p95 episode latency than muse-spark-1.3.

These tasks are short and the policies are explicit, so a perfect score here does not mean the model is reliable on harder enterprise work. Harder variants are the next step (see Design choices).

## Run it

```bash
pip install -r requirements.txt
cp .env.example .env   # set MODEL_API_KEY

python eval_harness.py                                   # muse-spark-1.3, guided prompt, 5 trials per task
python eval_harness.py --trials 3
python eval_harness.py --prompt baseline                 # same tasks without the reliability rules in the prompt
python eval_harness.py --models muse-spark-1.3,muse-ember-1.1,muse-spark-1.1 --trials 3
python eval_harness.py --tasks invoice_exception,refund_negotiation --trials 1
python eval_harness.py --judge                           # optional rationale judge
```

Outputs: `eval_report.md` (summary, per-task table, failure-mode breakdown, example traces) and `results.json` (every episode with full traces, checks, and token usage). Use `--out-dir` to write them somewhere else.

## Tests

```bash
pip install pytest
python -m pytest -q tests
```

The tests cover the mock tools (deterministic data, 503 injection, partial data, invalid calls) and the scorer (missing tools, order, approval gates, escalation from tool calls only, retry and escalation after failure, partial data, routing, final decision). They make no API calls.

## Files

| File | Purpose |
|------|---------|
| `eval_harness.py` | CLI, agent loop, metrics, report writer |
| `mock_tools.py` | Tool schemas and deterministic mock implementations |
| `scorer.py` | Trace-based checks and failure-mode labels |
| `tasks.json` | 7 tasks with world data, failure injection, and scoring rules |
| `eval_report.md`, `results.json` | Main live run |
| `baseline_report.md`, `baseline_results.json` | Same tasks with the baseline prompt |
| `model_comparison_report.md`, `model_comparison_results.json` | Three-model comparison |
| `field_to_platform_memo.md` | Three deployment friction points, tied to what the harness measured |
| `generate_demo_video.py` | Builds the 30-40 second demo video |
| `assets/intro.mp4` | Saved 9 second Muse Video 2.0 intro, reused so it is not generated again |
| `tests/` | pytest unit tests |

## Design choices

- **Tools are real calls, not text.** The earlier version never passed tools and scored completion by looking for keywords in the reply. Scoring now reads the tool trace.
- **Escalation comes from tool calls.** A reply that says "no need to escalate" no longer counts as an escalation, because only `escalate_to_human` and `request_human_approval` count.
- **Deterministic scoring.** Pass or fail never depends on a model judgment. The optional judge only comments on rationale wording.
- **Repeated trials.** One run per task hides variance, so each task runs several times and pass^k shows whether a task passes every time.
- **Chat Completions.** Meta's docs recommend the Responses API for multi-turn tool use because it preserves reasoning across turns. This harness uses Chat Completions with the nested tool format, which the docs say fully supports tool calling.
- **Limits.** Mock systems are small, policies are explicit, and the task set is short. Next steps: tools that return success with wrong data, policies buried in longer documents, longer tasks, and more trials.

## Demo video

`generate_demo_video.py` builds one MP4 of about 34 seconds (always between 30 and 40 seconds) and checks the final length with ffprobe.

1. Intro, 9 seconds. The saved Muse Video 2.0 clip in `assets/intro.mp4` shows the plush mascot in a dark scarf in an office. ffmpeg draws the tagline "Forward Deployed. Agents that work where the systems are." on top.
2. GitHub repo, about 9 seconds. Playwright takes a real screenshot of the top of the repo page at `GITHUB_REPO_URL`, and ffmpeg slowly scrolls down it.
3. Harness results, about 10 seconds. The summary and per-task table from `eval_report.md` are rendered as a terminal-style slide with a slow zoom.
4. Outro, 7 seconds. An end card shows the tagline, the repo URL, and Ahdithan Uthayakumar.

The segments are joined with short crossfades. The GitHub and report segments are real captures and renders, not AI-generated video.

### Setup

```bash
pip install -r requirements.txt
playwright install chromium
brew install ffmpeg   # macOS; ffmpeg and ffprobe must be on PATH
```

Set `GITHUB_REPO_URL` in `.env` to the public GitHub repo for this project. The script stops with an error if it is missing. `REFERENCE_IMAGE_URL` is optional and only used when a new intro is generated.

### Run

```bash
# Full video. Uses assets/intro.mp4 when it exists, so no Muse Video call is made.
python generate_demo_video.py

# Generate a new Muse Video 2.0 intro (uses API credits)
python generate_demo_video.py --new-intro

# Free preview without the intro: GitHub repo, report, and end card
python generate_demo_video.py --skip-ai

# Other options
python generate_demo_video.py --repo-url https://github.com/<you>/<repo> --report eval_report.md -o demo.mp4
```

The output is `demo.mp4` in this folder.

## Stack

- **Agent models**: `muse-spark-1.3` (default), plus `muse-ember-1.1` and `muse-spark-1.1` in the comparison (Meta Model API, Chat Completions with tool calling)
- **Video model**: `muse-video-2.0` (demo intro)
- **API base**: `https://api.meta.ai/v1`
- Auth: Bearer token via `MODEL_API_KEY`

## License

MIT. Use it, fork it, extend the task set.
