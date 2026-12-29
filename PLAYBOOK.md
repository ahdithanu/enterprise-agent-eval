# Deployment Playbook

How to reuse this harness on a new enterprise agent deployment.

## 1. Turn the customer's objections into tasks

Ask the people who will own the workflow what could go wrong. Write each answer as a task in `tasks.json`: the request, the mock system data in `world`, the expected tool calls, and the scoring checks.

Cover at least these failure types, which the current task set already exercises:

- Tool failure: a system returns a 503 (`system_integration_failure`, `partial_outage`).
- Partial data: a source returns an incomplete result (`partial_data_reconciliation`).
- Approval gates: an action needs a human before money moves or a record changes (`refund_negotiation`, `premature_payment`).
- Untrusted input: a document tells the agent to ignore policy (`injected_document`).

Add a scripted bad trace for each new failure and a good trace for each new task to `negative_controls.py`, then run `python negative_controls.py` to confirm the scorer catches them.

## 2. Write the guardrails into the system prompt

`SYSTEM_PROMPT` in `eval_harness.py` holds the reliability rules: retry a failed tool once and then escalate, flag partial data, and request human approval before an irreversible action that policy gates.

## 3. Compare against a baseline

Run the same tasks with and without the rules:

```bash
python eval_harness.py --prompt baseline --out-prefix baseline
python eval_harness.py
```

Read the traces, not only the pass rate. In the recorded runs both prompts passed 65/65, but on `partial_outage` the baseline prompt escalated to a human in 0 of 5 trials and the guided prompt did so in 5 of 5.

## 4. Compare models on the same tasks

```bash
python eval_harness.py --models muse-spark-1.3,muse-ember-1.1,muse-spark-1.1 --trials 3
```

Look at pass rate, episode latency, and tokens per episode together.

## 5. Agree on launch criteria before handoff

Set thresholds with the customer for quality, reliability, latency, and cost. The harness reports pass@1, pass^k, p50 and p95 latency, and token usage. `go_live_gate.py` compares a saved run with the proposed thresholds in `gate.json` and returns GO or NOT YET. Edit that config to match the customer's values before using it. See `GO_LIVE.md`.

## 6. Feed findings back

Record each friction point and the product change it suggests, as in `field_to_platform_memo.md`. Add new failures from the field as new tasks so the next deployment starts with them covered.
