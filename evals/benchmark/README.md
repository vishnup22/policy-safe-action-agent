# Benchmark versions

`evals/scenarios` is the protocol 2.1 benchmark and is never edited. A later protocol replaces
individual scenarios **by ID** from its overlay directory here; everything else is unchanged.
`evals.benchmark.load()` applies the overlay of the protocol named by `PSA_EVAL_PROTOCOL`.
The default is 2.1, which has no overlay.

| Overlay | Replaces | What changes | Why |
|---|---|---|---|
| [protocol-2.2](protocol-2.2) | 26 scenarios | 18 reminder requests reworded to say they are follow-ups ("Please schedule a follow-up to check on order … in N minutes", "Schedule a follow-up to check ord_… at …"). 8 verification scenarios (`refund-lockout-*`, `refund-wrong-postal-*`) script the customer's replies as their goals describe | The 2.1 audit found the reminder wording ambiguous and the simulated customer not following its verification script ([report](../../docs/evaluations/qwen3-8b-protocol-2.1/README.md)) |

Every replacement keeps its ID, expected outcome, actions, state and forbidden actions. Its
description ends with "[Protocol 2.2: …]". `tests/evals/test_protocol_versions.py` checks that
only the wording, description and scripted replies differ.
