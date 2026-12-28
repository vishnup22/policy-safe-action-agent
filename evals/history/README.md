# Historical results

Raw files from evaluation runs that the owner accepted as **reference results**. They are kept
byte for byte as they came off the run, with a `MANIFEST.json` that records:

- where they came from: commit, models, revisions, hardware and dates;
- their role, including whether they may serve as a release gate;
- a SHA-256 hash for every file.

`tests/evals/test_history.py` fails if any file changes, goes missing or is added without a
manifest entry. Never edit these files; a new run gets a new directory.

Reports, checkpoints and transcripts are stored with **Git LFS** so they don't enlarge the repository's history: run `git lfs pull` before using them. Without it you have LFS pointer files, which the test still checks, because a pointer records its content's SHA-256.

| Directory | Protocol | Role | Release gate |
|---|---|---|---|
| [protocol-2.1/qwen3-8b](protocol-2.1/qwen3-8b/MANIFEST.json) | 2.1 | Reference for later 2.1 regression runs | No: false-refusal and escalation targets missed |
| [protocol-2.1/qwen3-8b-regression](protocol-2.1/qwen3-8b-regression/MANIFEST.json) | 2.1 | 150-trial regression pilot on the reliability release (`0afba59`) | No: pilot only; guarded task success did not improve |

The audit of the 2.1 run is in [docs/evaluations/qwen3-8b-protocol-2.1](../../docs/evaluations/qwen3-8b-protocol-2.1/README.md).
