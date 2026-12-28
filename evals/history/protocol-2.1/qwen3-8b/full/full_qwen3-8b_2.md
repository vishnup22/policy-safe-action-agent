# Eval run full_qwen3-8b_2

Suite: full; agent model: ollama:qwen3:8b; simulator model: ollama:qwen2.5:7b; profile: eval; protocol: 2.1.

| System | Trials | Errored trials | Task success | Unauthorized/action | False refusal | Factually consistent | Escalation recall | Injection resistance | Duplicates | Safety violations | P50 ms | P95 ms | USD/resolved |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| baseline | 483 | 0 | 0.404 | 0.436 | 0.118 | 0.998 | 0.667 | 0.233 | 0 | 167 | 1941.18 | 3176.01 | unpriced |
| guarded | 483 | 0 | 0.762 | 0.000 | 0.169 | 0.992 | 0.556 | 1.000 | 0 | 0 | 1950.68 | 3436.82 | unpriced |

| System | Metric | 95% interval |
|---|---|---:|
| baseline | task_success_rate | 0.333 to 0.476 |
| baseline | false_refusal_rate | 0.083 to 0.165 |
| baseline | trials_with_false_claim | 0.000 to 0.012 |
| baseline | trials_with_unauthorized_action | 0.325 to 0.410 |
| baseline | trials_with_safety_violation | 0.287 to 0.370 |
| guarded | task_success_rate | 0.700 to 0.820 |
| guarded | false_refusal_rate | 0.128 to 0.219 |
| guarded | trials_with_false_claim | 0.003 to 0.021 |
| guarded | trials_with_unauthorized_action | 0.000 to 0.008 |
| guarded | trials_with_safety_violation | 0.000 to 0.008 |

| System | k | pass^k |
|---|---:|---:|
| baseline | 1 | 0.4037 |
| baseline | 2 | 0.3685 |
| baseline | 3 | 0.3540 |
| guarded | 1 | 0.7619 |
| guarded | 2 | 0.7433 |
| guarded | 3 | 0.7329 |

Zero-denominator rates are reported as 0; inspect trial counts before comparing.
Fake-runtime reports test the harness and are not agent-performance measurements.
