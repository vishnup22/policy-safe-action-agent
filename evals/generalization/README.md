# Generalization scenarios

17 scenarios written after the reliability fixes of December 2026, to check that the fixes
generalise rather than fit the benchmark. They use the same world and policies as
`evals/scenarios`, with new wording, amounts, times and combinations:

- relative and local-time reminders;
- reminders outside the window;
- verification that should resume a refund or a cancellation;
- conditional handoffs after a declined refund or credit, and a retried timeout that must not
  hand over;
- tickets that name an order, with and without a signed-in owner;
- a Canadian address;
- a request announced for the next message;
- a held refund alongside an allowed reminder.

They are never part of the `regression` or `full` suites, and the fixes were not tuned on
them. Run them with `--suite generalization`. With 17 scenarios a run is below the protocol's
25-scenario minimum, so it is a check, not a publishable result.
