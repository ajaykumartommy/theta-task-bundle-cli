# Theta Task Bundle CLI - Project Instructions

## Objective

Build a focused Python CLI for packaging and evaluating coding-agent tasks in
isolated Docker containers. The submission must be understandable, reliable,
and small enough to match the stated 6-9 hour take-home scope.

Before changing code, read `docs/PROJECT_STATUS.md` and inspect `git status`.
After every meaningful milestone, update `docs/PROJECT_STATUS.md` so a fresh
session can resume without relying on chat history.

## Required product flow

The CLI must support:

1. `task init` - prepare an exact repository baseline and its environment.
2. `task validate` - prove pass-to-pass tests pass on the baseline,
   fail-to-pass tests genuinely fail on the baseline, and the golden patch
   makes all selected tests pass.
3. `task run` - run a solver without hidden material, freeze its complete Git
   patch, grade that patch in a fresh environment, and emit structured results.
4. `task show <command-id>` - retrieve command logs and test results from
   SQLite.

## Non-negotiable evaluator invariants

- `task run` must never proceed using an absent, invalid, or stale baseline
  validation.
- A nonzero test exit code is not automatically an expected failure. Preserve
  distinctions among assertion failure, skipped, not collected, collection or
  setup error, timeout, and infrastructure error.
- The solver must never receive the hidden tests, golden patch, complete task
  bundle, or Git history containing the solution.
- Grade only by applying the frozen solver patch to a clean baseline. Never
  grade a snapshot of the solver container.
- Preserve added, modified, renamed, deleted, and binary files in solver output;
  failed or partial patch application is a terminal error.
- Never interpolate model-controlled values into host shell commands. Validate
  paths and use argument arrays with `shell=False`.
- Enforce one monotonic deadline and terminate the entire solver container on
  timeout.
- The real LLM path must be able to inspect files, search, edit, run visible
  tests, observe failures, and iterate. Automated tests should use a
  deterministic solver.

## Scope discipline

Prioritize correctness, isolation, reproducibility, observability, clear CLI
errors, tests, and documentation. Avoid Kubernetes, web UI, distributed
workers, multiple databases, or broad multi-framework support until the core
flow is complete.

## Repository hygiene

- Do not commit the assignment DOCX, `feedback.txt`, `prompt.txt`, credentials,
  `.env` files, local databases, or generated run artifacts.
- Use focused commits with tests passing before push.
- Keep secrets in environment variables and provide only `.env.example`.
- Preserve user-created files and unrelated changes.

