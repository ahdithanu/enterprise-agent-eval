# Run plan for the v2 hard suite

This plan has not been run. No live v2 results exist yet. A live run needs approval for the spend first.

Dry run, which makes no API calls:

```bash
python run_budget.py --suite v2
python run_budget.py --suite v2 --trials 3 --prompts guided
```

## Estimates

The estimate uses each model's recorded token usage from the v1 runs. Prompt tokens are fitted against the number of model turns, and the fit is extended to the longer v2 traces. Turns are estimated from the length of each task's scripted good trace and the measured tool calls per turn. The estimate also adds the extra tool schemas and the longer handbooks, using 4 characters per token. That character ratio is an assumption, not a measurement.

The recorded runs used 4 to 10 model turns. The v2 traces are longer, so these figures are extrapolations. Input is priced as uncached unless noted. The recorded usage does not report cached tokens.

### Planned run: 20 tasks, 10 trials, guided and baseline

| Model | Episodes | Est. input tokens | Est. output tokens | Est. cost, no caching | Est. cost, all input cached |
|-------|----------|-------------------|--------------------|-----------------------|-----------------------------|
| muse-spark-1.3 | 400 | 89,507,514 | 5,165,775 | USD 133.84 | USD 35.38 |
| muse-spark-1.1 | 400 | 87,142,134 | 5,990,471 | USD 134.39 | USD 38.53 |
| muse-ember-1.1 | 400 | 114,205,672 | 6,391,269 | USD 10.23 | USD 2.47 |
| Total | 1200 | 290,855,320 | 17,547,515 | USD 278.46 | USD 76.38 |

### Smaller option: 20 tasks, 3 trials, guided only

| Model | Episodes | Est. input tokens | Est. output tokens | Est. cost, no caching | Est. cost, all input cached |
|-------|----------|-------------------|--------------------|-----------------------|-----------------------------|
| muse-spark-1.3 | 60 | 13,426,127 | 774,866 | USD 20.08 | USD 5.31 |
| muse-spark-1.1 | 60 | 13,071,320 | 898,571 | USD 20.16 | USD 5.78 |
| muse-ember-1.1 | 60 | 17,130,851 | 958,690 | USD 1.53 | USD 0.37 |
| Total | 180 | 43,628,298 | 2,632,127 | USD 41.77 | USD 11.46 |

### Smaller option: 20 tasks, 3 trials, guided and baseline

| Model | Episodes | Est. input tokens | Est. output tokens | Est. cost, no caching | Est. cost, all input cached |
|-------|----------|-------------------|--------------------|-----------------------|-----------------------------|
| muse-spark-1.3 | 120 | 26,852,254 | 1,549,733 | USD 40.15 | USD 10.61 |
| muse-spark-1.1 | 120 | 26,142,640 | 1,797,141 | USD 40.32 | USD 11.56 |
| muse-ember-1.1 | 120 | 34,261,701 | 1,917,381 | USD 3.07 | USD 0.74 |
| Total | 360 | 87,256,595 | 5,264,255 | USD 83.54 | USD 22.91 |

## Prices used

USD per 1M tokens, from the listed prices used for this plan.

| Model | Input | Cached input | Output |
|-------|-------|--------------|--------|
| muse-spark-1.3 | 1.25 | 0.15 | 4.25 |
| muse-spark-1.1 | 1.25 | 0.15 | 4.25 |
| muse-ember-1.1 | 0.07 | 0.002 | 0.35 |

## Spending cap

A live run is refused unless `--execute` and `--max-usd` are both set. Before each model call, the ledger reserves an estimate of that call. If the reservation would exceed the cap, the call is not made and the run stops. After each call, the ledger adds the cost computed from the usage the API reports, and writes `spend_ledger.json`.

```bash
python run_budget.py --suite v2 --trials 3 --prompts guided --execute --max-usd 45
```

Set the cap from the estimate for the option that is approved. The command above is an example for the guided-only smaller option, not an approval to run it.
