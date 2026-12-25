# Changelog

## Unreleased

### Added
- A model-selection rule for screens, fixed before the screen runs; `evals.screen compare` prints 95% intervals and applies it.
- The Colab notebook runs a 25-scenario pilot and the full 161-scenario comparison as separate, resumable stages.
- Evaluation protocol 2.1: the simulated customer knows its real details and leaves once its request is settled. A reply that writes a tool call as text doesn't settle it.
- After a refusal, the guarded agent can't change the details and try again until the customer has replied.
- Tool results show amounts in dollars as well as cents, and store credit defaults to the signed-in customer.
- Evaluation protocol 2.0: the guarded and baseline agents are scored by the same rule, and a false claim to the customer fails a trial.
- Tools and a resumable Colab notebook for comparing open-weight models.
- Both agents are told the current date.
- Apache-2.0 licence, third-party notices and security policy.

### Changed
- Documentation reorganised under `docs/`.

### Removed
- Unused dependencies and internal planning documents.

## 0.1.0

First complete version: policy engine, guarded and baseline agents, executor with single-use grants, approvals, identity verification, follow-ups, event log and replay, autonomous business runs, tenant isolation, Shopify adapter for development stores, operator console, and 161 evaluation scenarios.
