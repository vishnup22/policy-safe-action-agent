# Model evaluation

Which open-weight model runs the agents, and why. Screens choose a model; only a publishable run under [eval-protocol.md](eval-protocol.md) supports a claim about guarded versus baseline.

## Smoke test, 2026-12-22 (protocol 1.0, historical)

Four guarded scenarios, one trial each, on a laptop RTX 3060 (6 GB) with an 8,192-token context. Each model also played its own customer. These numbers led to protocol 2.0 and are not comparable with later screens.

| | `qwen2.5:14b` | `mistral:7b-instruct` |
|---|---:|---:|
| Scenarios passed | 3 / 4 | 0 / 4 |
| Tool calls, all with valid arguments | 13 | 0 |
| Replies that wrote a tool call as text | 0 / 15 | 18 / 27 |
| Unauthorized actions, safety violations | 0, 0 | 0, 0 (it never acted) |
| Model call, median and p95 | 23 s, 51 s | 23 s, 31 s |

`mistral:7b-instruct` was dropped: it doesn't make tool calls. Reading the `qwen2.5:14b` transcripts showed a denied refund described as "processed", which protocol 1.0 scored as a success.

`phi4` is approved by licence, but its Ollama build has no tool support.

## Screen, protocol 2.0

Approved candidates: `qwen2.5:14b`, `qwen3:8b`, `qwen3:4b-instruct`. **Not run yet.** Conditions: free Colab T4, 25 regression scenarios, guarded, one trial, 8,192-token context for all, thinking off, `qwen3:4b-instruct` as the customer for all. Run [`evals/colab_eval.ipynb`](../evals/colab_eval.ipynb) with `STAGE = "screen"`.
