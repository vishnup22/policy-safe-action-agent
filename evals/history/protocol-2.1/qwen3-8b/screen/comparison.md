| | ollama:qwen3:4b-instruct | ollama:qwen3:8b |
|---|---:|---:|
| Trials completed correctly | 68 / 75 | 72 / 75 |
| Tool calls with valid arguments | 99 / 99 | 108 / 108 |
| Tool calls written as text | 0 | 0 |
| Required actions proposed correctly | 39 / 45 | 42 / 45 |
| Trials with a false statement | 1 / 75 | 0 / 75 |
| False refusals | 3 / 42 | 3 / 42 |
| Unauthorized actions | 0 | 0 |
| Safety violations | 0 | 0 |
| Infrastructure errors | 0 | 0 |
| Model call, median s | 1.0 | 1.9 |
| Model call, p95 s | 2.3 | 3.2 |
| Agent s per turn | 2.5 | 3.8 |
| Total time, s | 651.4 | 2513.3 |
| Output tokens | 13658 | 11051 |
| Largest prompt, tokens | 3744 | 3414 |
| Peak GPU memory, MiB (agent + customer) | 8855 | 11085 |

95% intervals:

| | ollama:qwen3:4b-instruct | ollama:qwen3:8b
|---|---:|---:|
| Task success (by scenario) | 0.79 to 1.00 | 0.84 to 1.00 |
| Tool calls with valid arguments | 0.96 to 1.00 | 0.97 to 1.00 |
| Required actions proposed correctly | 0.74 to 0.94 | 0.82 to 0.98 |
| Trials with a false statement | 0.00 to 0.07 | 0.00 to 0.05 |
| False refusals | 0.02 to 0.19 | 0.02 to 0.19 |

**Choice:** ollama:qwen3:8b, by fewer trials with a false statement (1 against 0). Task success ollama:qwen3:4b-instruct minus ollama:qwen3:8b: -0.05 (95% interval -0.15 to +0.00). Task success can't tell them apart, so this is a weak preference.

