# Waza Evaluation Costs — IDA Navigation Agent

Companion note to [README.md](README.md) §6.3. Explains why the Waza dashboard reports an
inflated cost figure for this suite, and what the runs actually cost.

---

## 1. Summary

The dashboard showed **$77.00** for a six-task run. That figure is not real spend. It is Waza's
flat-rate fallback estimate applied to a token count that double-counts cached tokens.

| Measure | Value |
|---|---|
| Waza dashboard estimate, three runs | ~$307 |
| Actual token cost at Claude Sonnet list rates | **~$0.84** |
| Actual billing under GitHub Copilot | **40 premium requests** (~$1.60 as overage, $0 within allowance) |

Waza overstates cost by roughly **360×** for this suite.

---

## 2. Why the Dashboard Number Is Wrong

### 2.1 The model is not in Waza's rate table

Waza selects a cost source in priority order:

| Source | Condition |
|---|---|
| `sdk` | The Copilot SDK reported a per-request cost. Most accurate. |
| `table` | Model ID matched the built-in rate table (Claude 3.5/4.x, GPT-5 family, GPT-4o/4.1, Gemini 2.5). |
| `estimate` | Fallback: flat **$0.00025 per token**. |

Reference: https://microsoft.github.io/waza/guides/dashboard/ — "Cost accuracy"

This suite uses `executor: copilot-sdk` with `model: claude-sonnet-4.6`. The Copilot SDK does not
report a per-request cost, and `claude-sonnet-4.6` is not in the rate table snapshot (effective
2025-01-01). Waza therefore falls back to `estimate`.

The flat rate of $0.00025/token is **$250 per million tokens** — roughly 80× Claude Sonnet's
published $3/M input rate.

### 2.2 Cache tokens are counted twice

In the Waza usage block, `cache_read_tokens + cache_write_tokens` is a *subset* of
`input_tokens`, not an addition to it:

| Run | `input_tokens` | `cache_read` | `cache_write` | read + write |
|---|---|---|---|---|
| run-1 | 229,810 | 151,277 | 78,498 | 229,775 |
| run-2 | 229,735 | 172,468 | 57,232 | 229,700 |

The dashboard's **Tokens** card shows `input + output`, but the cost calculation sums all four
fields — approximately doubling the billable count.

### 2.3 The arithmetic reconciles exactly

For the run shown in the dashboard (Tokens 154.4K, Credits 10, Cost $77.00):

$$154{,}400 \times 2 \times \$0.00025 = \$77.20 \approx \$77.00$$

---

## 3. Actual Cost

### 3.1 How this suite is really billed

`executor: copilot-sdk` runs through the GitHub Copilot CLI, which bills **premium requests**,
not tokens. The dashboard's **Credits** card is the `premium_requests` counter.

| Run | Premium requests |
|---|---|
| run-1 | 15 |
| run-2 | 15 |
| Dashboard run (screenshot) | 10 |
| **Total** | **40** |

Within the monthly Copilot allowance this is **$0**. Billed as overage at $0.04 per premium
request, it is **$1.60**.

### 3.2 Equivalent cost at Claude Sonnet API list rates

Rates used: $3/M uncached input, $3.75/M cache write, $0.30/M cache read, $15/M output.

| Run | Uncached input | Cache write | Cache read | Output | Waza estimate | Actual |
|---|---|---|---|---|---|---|
| run-1 | 35 | 78,498 | 151,277 | 1,522 | $115.28 | **$0.3627** |
| run-2 | 35 | 57,232 | 172,468 | 1,528 | $115.24 | **$0.2894** |
| Dashboard run | — | — | — | — | $77.00 | **~$0.19** (scaled) |
| **Total** | | | | | **~$307.52** | **~$0.84** |

### 3.3 Why the real figure is so low

Prompt caching absorbs nearly the entire prompt. Of roughly 230,000 input tokens per run, only
**35** are uncached. The remainder are cache reads billed at $0.30/M — an order of magnitude below
the uncached input rate.

The large static prefix (the Copilot CLI host system prompt plus the `SKILL.md` body injected by
`inject_skill_body: true`) is written to cache once per session and re-read cheaply on every
subsequent turn.

---

## 4. Why Token Counts Are High

The token volume itself is genuine, even though the cost is not. Roughly 14,500 input tokens are
sent per turn:

| Task | Turns | Input tokens | Output tokens |
|---|---|---|---|
| Direct navigation request | 4 | 62,133 | 361 |
| Paraphrased navigation request | 4 | 62,124 | 371 |
| Access-check request | 3 | 46,079 | 252 |
| Help / capabilities request | 1 | 14,576 | 203 |
| Off-topic prompt calls no product tool | 1 | 14,572 | 31 |
| Unresolvable destination is handled gracefully | 2 | 30,251 | 310 |

*(run-2 figures.)*

Contributing factors:

- **`inject_skill_body: true`** places the full `SKILL.md` body in the system prompt on every turn.
  This is deliberate — it mirrors `agent_runtime.py` in production. See README.md §3.1.
- **The Copilot CLI host system prompt** is large and is prepended to the skill body, since the
  skill is appended to the host prompt rather than replacing it.
- **Fresh session per task.** `trials_per_task: 1` with no state carried between tasks means the
  prefix is re-established for each task.
- **Cumulative per-turn accounting.** `input_tokens` is summed across turns, so a four-turn task
  reports roughly 4 × 14,500 even though the incremental content is small.
- **`--no-cache`** forces fresh model calls rather than reusing prior Waza results. Note this is
  Waza's result cache, not the provider's prompt cache — provider-side caching still applies.

The two four-turn navigation tasks account for about 55% of the run's total tokens.

---

## 5. Guidance

- **Ignore the dashboard Cost value for this suite.** It is the `estimate` fallback, not a measured
  figure. Hovering the info icon beside the Cost label confirms the source.
- **Use the Credits value instead.** It maps directly to `premium_requests`, which is the unit
  GitHub Copilot actually bills.
- **Consult provider billing for authoritative figures.** Both Waza's documentation and README.md
  §6.3 state that dashboard cost is best-effort.
- The estimate would become accurate if `claude-sonnet-4.6` were added to Waza's rate table
  upstream, or if the Copilot SDK began reporting per-request cost.

---

## 6. Reproducing These Figures

Run from the `Testing-Waza/` directory:

```powershell
foreach ($f in 'run-1','run-2') {
  $j = Get-Content "results\$f\waza.json" -Raw | ConvertFrom-Json
  $u = $j.summary.usage
  $uncached = $u.input_tokens - $u.cache_read_tokens - $u.cache_write_tokens
  $real = ($uncached * 3 + $u.cache_write_tokens * 3.75 +
           $u.cache_read_tokens * 0.30 + $u.output_tokens * 15) / 1000000
  $waza = ($u.input_tokens + $u.output_tokens +
           $u.cache_read_tokens + $u.cache_write_tokens) * 0.00025
  Write-Output ("{0}: premium={1} waza=`${2} real=`${3}" -f `
    $f, $u.premium_requests, [math]::Round($waza,2), [math]::Round($real,4))
}
```

Expected output:

```
run-1: premium=15 waza=$115.28 real=$0.3627
run-2: premium=15 waza=$115.24 real=$0.2894
```

---

## 7. References

- [README.md](README.md) — suite structure and execution
- Waza dashboard, cost accuracy — https://microsoft.github.io/waza/guides/dashboard/
- Waza repository — https://github.com/microsoft/waza
