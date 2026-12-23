# Security policy

## Reporting a vulnerability

Please don't open a public issue. Use **Report a vulnerability** on the repository's [Security tab](https://github.com/vishnup22/policy-safe-action-agent/security) to send a private report. Include the version or commit, the steps to reproduce it, and what an attacker could do.

Only the latest release on `main` receives fixes.

## What matters most

- An action that changes money, orders or messages without passing the policy engine and the executor
- The same action carried out twice
- Reading or changing another tenant's data
- Changing or removing event-log entries
- Getting past sign-in or an operator's role

The [threat model](docs/security/threat-model.md) lists each control, the test that proves it, and the known open risks. No outside security review has been done yet.
