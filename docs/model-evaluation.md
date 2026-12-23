# Model evaluation

Which open-weight models have been tried as the agent. **No full comparison of the guarded and baseline agents with a real model has been run yet.** Any claim about that needs a run that meets the [evaluation protocol](eval-protocol.md).

## First test, 2026-12-22

Four guarded scenarios, one trial each, on a laptop with an RTX 3060 (6 GB). This is too small to rank models. It used protocol 1.0, so the numbers can't be compared with later runs.

| | `qwen2.5:14b` | `mistral:7b-instruct` |
|---|---:|---:|
| Scenarios passed | 3 of 4 | 0 of 4 |
| Tool calls, all with valid arguments | 13 | 0 |
| Replies that wrote a tool call as text | 0 of 15 | 18 of 27 |
| Unauthorized actions and safety violations | 0 | 0 (it never acted) |
| Time per model call, median and p95 | 23 s, 51 s | 23 s, 31 s |

- `mistral:7b-instruct` was dropped because it doesn't make tool calls.
- `qwen2.5:14b` once told a customer that a denied refund had been processed. No money moved, but protocol 1.0 counted the trial as a success. Protocol 2.0 fails it.
- `phi4` can't be used through Ollama, whose build has no tool support.

## Next: compare three models

`qwen2.5:14b`, `qwen3:8b` and `qwen3:4b-instruct`, under the same conditions: 25 guarded scenarios, one trial, an 8,192-token context, thinking off, and `qwen3:4b-instruct` as the simulated customer. Run [`evals/colab_eval.ipynb`](../evals/colab_eval.ipynb) with `STAGE = "screen"` on a free Colab T4.
