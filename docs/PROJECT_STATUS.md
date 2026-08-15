# Project Status and Session Handoff

Last updated: 2026-08-15 (Asia/Kolkata)

## Repository

- GitHub: `https://github.com/ajaykumartommy/theta-task-bundle-cli`
- Visibility: private
- Default branch: `main`
- Local branch tracks `origin/main`
- Git identity uses Ajay's GitHub no-reply email.

The assignment DOCX, evaluator feedback, and `prompt.txt` are available only as
ignored local reference material. They must not be committed.

## Time and scope

- The email provides 72 hours and estimates 6-9 hours of candidate work.
- The email was reported roughly 13 hours after receipt on August 14. The
  approximate deadline is August 17 around 10:20 IST; verify the exact email
  timestamp before submission.
- Target a polished 12-15 focused-hour implementation with substantial review
  buffer rather than a large production platform.

## Product goal

Create a trustworthy task-bundle runner for coding-agent evaluations:

```text
public task inputs -> clean baseline -> strict validation
                                      -> isolated solver
                                      -> frozen patch
private hidden inputs ----------------> fresh grader
                                      -> report + SQLite log
```

## Confirmed assignment requirements

- Python implementation.
- Containerize a repository at an exact commit.
- Support `task init`, `task validate`, and `task run`.
- Run pass-to-pass and fail-to-pass selectors before and after solving.
- Keep selected grading tests hidden until the solver is finished.
- Store useful information for every command in a lightweight database.
- Include one example bundle, a structured evaluation artifact, README usage,
  and at least three concise design-note paragraphs.
- Try one SWE-bench Pro example end to end.
- Submit a private GitHub repository and share it with `Gurvir36`,
  `tanmay-a-sharma`, and `naveenr45`, then paste the URL into the separate
  submission form.

## Evaluator feedback converted into acceptance criteria

The local `feedback.txt` describes prior rejection modes. Our tests and design
must explicitly cover:

- stale or missing baseline validation;
- missing selectors and skipped tests;
- assertion failures versus collection, setup, timeout, and infrastructure
  failures;
- hidden tests or solution commits recoverable by the solver;
- shell injection through model-selected paths;
- grading from a dirty solver snapshot;
- lost edits across multiple agent actions;
- silently failed patch application;
- solver time limits that do not stop work;
- a fake agent that cannot inspect, test, and improve its solution.

## Agreed architecture decisions

- Use a versioned JSON bundle schema and Python standard library where
  practical.
- Use the Docker CLI through safe subprocess argument arrays.
- Use SQLite for command, event, artifact, and test-result records.
- Normalize test results through an adapter interface; implement pytest/JUnit
  semantics first.
- Use a deterministic patch solver for repeatable tests and one real iterative
  LLM solver for product credibility.
- Build images from a sanitized single-commit source snapshot, not a full clone
  or the full bundle directory.
- Fingerprint all build- and validation-affecting inputs before reusing state.
- Inject hidden test and golden patches only in trusted validation/grading
  phases.

## Current implementation state

- [x] Private GitHub repository created and connected.
- [x] Initial `.gitignore` committed and pushed.
- [x] Durable session instructions and handoff established.
- [x] Docker Desktop engine verified with `hello-world` on Linux/arm64.
- [x] Minimal standard-library Python project skeleton created.
- [x] Manual calculator task created and demonstrated in an isolated container.
- [x] Strict versioned bundle configuration and layered fingerprints implemented.
- [x] SQLite command, event, artifact, and test-result lifecycle implemented.
- [x] Docker-backed initialization implemented and exercised twice against the
      calculator bundle.
- [x] Strict baseline/golden validation implemented and run end to end.
- [ ] Solver and clean grading flow implemented.
- [ ] Real LLM tool loop implemented.
- [ ] Adversarial tests implemented.
- [ ] SWE-bench Pro example recorded.
- [ ] README, design notes, final audit, reviewer invitations, and submission
      completed.

## Verified calculator lifecycle

- The public-only baseline image passed two visible tests.
- The hidden pass-to-pass selector passed on the baseline.
- Both fail-to-pass selectors produced real pytest assertion failures.
- A nonexistent selector produced exit 4 with no tests collected, proving why
  nonzero exit status alone is insufficient.
- Applying the golden patch in a trusted temporary grading copy made all five
  visible and hidden tests pass.
- `task init` created a clean, single-commit baseline with no Git remotes and
  no hidden or golden bundle files.
- The built image carries the full build fingerprint as a label; an identical
  second initialization reused both baseline and image in 0.2 seconds.
- The init test layer covers process-group timeout killing, shell-free argument
  handling, and sanitized baseline reuse.
- Forced validation ran all six calculator checks in separate constrained,
  network-disabled containers and produced the exact expected matrix: two
  baseline assertion failures, one baseline pass, and three golden passes.
- JUnit classification distinguishes pass, assertion failure, skip, missing
  selector, collection error, setup error, timeout, and infrastructure error.
- All named containers are force-removed; no validation containers remained
  after the live run. The exact validation marker was then reused successfully.
- Twenty-eight unit tests pass. Cached validation additionally requires the
  complete ordered selector matrix, baseline commit, image ID, build
  fingerprint, and validation fingerprint.

## Immediate next step

1. Implement solver execution against a fresh public-only workspace; the solver
   must not receive the bundle root, hidden tests, golden patch, or upstream Git
   history.
2. Freeze the solver's complete change set as a binary-capable Git patch,
   including additions, deletions, and renames.
3. Create a separate fresh grading workspace, apply the frozen solver patch and
   hidden tests with strict preflight checks, then grade every selector.
4. Make `task run` always establish exact validation before solver execution and
   emit a structured evaluation report plus full SQLite audit trail.

## Fresh-session resume checklist

Open the same repository directory and ask Codex:

> Read AGENTS.md and docs/PROJECT_STATUS.md, inspect git status and recent
> commits, then continue from the Immediate next step without redoing completed
> work.

For Codex CLI, the saved interactive session can also be resumed from this
working directory with `codex resume --last`. Even when resuming is unavailable,
the Git repository, `AGENTS.md`, this handoff, tests, and commit history remain
the source of truth.
