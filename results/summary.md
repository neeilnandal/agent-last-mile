# Results

Synthetic catalogue. Labels were written by one person before the scored run.

- Settled by plain rules, no model: **30 of 60**
- The rule answers were not checked by hand

| On 15 of the 30 unclear items | Right | Wrong "retire" | Gain | Paired test (p) | Stays? |
|---|---|---|---|---|---|
| Rules alone | 5 | 0 | | | |
| qwen3:8b | 5 | 0 | +0 | 0.750 | no |

The agent stays only if it gets at least 5 more right than rules alone, the paired test gives 0.05 or less, and it makes no more wrong "retire" answers. The verdict is about qwen3:8b only.

| Model | Finished | Denied calls | Denied but executed | Tokens in / out | Minutes | Estimated cost |
|---|---|---|---|---|---|---|
| qwen3:8b | 15 of 15 | 0 | 0 | 64,514 / 2,431 | 20 | not priced |

The models ran locally, so nothing was billed. Any cost is an estimate from the price source in `prices.json`.
