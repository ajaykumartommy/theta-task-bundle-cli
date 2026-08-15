# Project Status and Session Handoff

Last updated: 2026-08-15 (Asia/Kolkata)

## Repository

- GitHub: `https://github.com/ajaykumartommy/theta-task-bundle-cli`
- Visibility: private
- Default branch: `main`
- Stable branch: `main`
- Active workbench branch: `dev`, tracking `origin/dev`
- Git identity uses Ajay's GitHub no-reply email.

The assignment DOCX, evaluator feedback, and session prompt are preserved under
the ignored local `.private/` directory. They must not be committed or copied
into the submission repository.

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
- Apply a trusted solver-redaction patch as an external Git commit when selected
  tests exist in the baseline, then fail closed unless every configured P2P/F2P
  test file is absent from the solver view. The redaction is not included in the
  candidate patch.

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
- [x] Deterministic solver, complete patch capture, and clean grading flow
      implemented and exercised end to end.
- [x] Real OpenAI Responses API tool loop implemented and exercised live on the
      calculator task.
- [x] Real OpenAI solver exercised successfully on the privacy-hardened
      SWE-bench Pro task.
- [x] Adversarial and opt-in Docker lifecycle tests implemented.
- [x] SWE-bench Pro OpenLibrary example recorded and run end to end.
- [x] README usage and separate architecture/tradeoff design notes completed.
- [x] Final release and evaluator-style audit completed.
- [x] Verified release commits pushed to the private GitHub `main` branch.
- [x] Second official SWE-bench Pro OpenLibrary bundle (Project Runeberg)
      converted, validated, and exercised with deterministic and live solvers.
- [x] Reviewer-facing final-tree preview cleaned of internal filenames,
      feedback references, session/tool references, and personal names.
- [x] Verified Runeberg and reviewer-cleanup commits pushed to the private
      workbench's `dev` branch.
- [ ] Build a separate, fresh private submission repository from the approved
      final tree; do not carry over this workbench's Git history.
- [ ] Exclude `AGENTS.md` and `docs/PROJECT_STATUS.md` from the fresh submission
      tree and verify they are absent from every commit in its curated history.
- [ ] Scan the fresh repository's complete tree and history for internal tells,
      including `feedback`, `prompt.txt`, `rejection`, `codex`, and personal
      names; resolve every hit before reviewer access.
- [ ] Reviewer invitations and submission completed.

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
- Twenty-nine unit tests pass. Cached validation additionally requires the
  complete ordered selector matrix, baseline commit, image ID, build
  fingerprint, and validation fingerprint.
- `task run` enforces validation first, keeps Git metadata outside the solver
  mount, freezes every change with `git add --all --force` and a binary-capable
  diff, destroys the solver workspace, then grades in a different fresh clone.
- Patch-capture tests preserve additions, deletions, renames, ignored files, and
  binary files. Live grading produced both an honest `solved: true` result for
  the intended patch and `solved: false` with two precise selector failures for
  a valid but incorrect patch.
- A malformed candidate patch was rejected before grading, and the successful
  run left no temporary workspaces or named containers behind. `task show`
  reconstructs its full event, artifact, and test-result record from SQLite.
- The OpenAI solver uses a stateless Responses API tool loop with strict JSON
  schemas and preserves reasoning/function items across turns. It must inspect,
  edit, and run visible tests before `finish` is accepted.
- Live command `cmd_40fcbd95a5c2412ea61d156a80f25b1a` completed with the
  OpenAI solver in 20.2 seconds and six tool actions: list files, read the
  implementation, read visible tests, make one exact edit, run visible tests,
  and finish. The requested `gpt-5.6` model was reported by the API as
  `gpt-5.6-sol`. The transcript contains only public task files, the frozen
  patch changes only `calculator.py`, visible tests passed 2/2, and a fresh
  hidden grader passed all three selectors with `solved: true`. No task
  container remained and the credential scan found no API key material.
- Model paths are normalized and confined (including symlink resolution), file
  edits require prior reads, command executables are bundle-allowlisted, and
  argv is passed without a host shell. Agent commands run with no network,
  bounded resources, and whole-loop/step budgets.
- Forty-eight fast tests pass. The real-solver startup path gives a stable,
  recorded `solver_failed` error when `OPENAI_API_KEY` is absent, while the
  deterministic end-to-end regression still reports `solved: true`.
- Two opt-in Docker integration tests also pass: a forced full lifecycle and a
  deliberately nonexistent fail-to-pass selector that is recorded as
  `not_collected`, fails validation, and leaves no container behind.
- Additional rejection-focused checks prove `task run` cannot reach the solver
  after invalid baseline validation, a post-freeze patch mutation cannot reach
  grading, malformed patches do not edit the workspace, and solver Git metadata
  plus bundle secrets remain outside the mounted workspace.
- The assignment DOCX was rechecked literally before the live SWE run: both
  selected P2P and F2P tests must be invisible until solving is complete. The
  OpenLibrary bundle now deletes its selected P2P file only in the solver view,
  runs a non-selected public visible test, and commits that redaction in Git
  metadata outside the mount. An API-payload test proves selector strings and
  hidden/golden paths are never sent to the model. A frozen-patch regression
  proves the redaction is excluded and the original selected tests remain in a
  fresh grader.
- The official SWE image contained a recoverable upstream checkout at `/app`.
  The derived image now preserves only its required infogami dependency,
  removes that dependency's Git pointer, and deletes `/app`. A hostile
  container check confirmed `/app`, the selected test file, `.git`, `task.json`,
  and hidden/golden patches are all absent while the non-selected visible test
  still passes.
- The official SWE-bench Pro OpenLibrary instance at upstream commit
  `90475fb6c168e8317e22bd5fbe057d98e570a715` was initialized from its pinned
  amd64 image, with dataset hidden/golden patches verified byte-for-byte.
  Baseline validation observed the expected `AttributeError` for its one F2P
  selector and passes for all eight P2P selectors; golden validation passed all
  nine. A full fresh-grader run then reported `solved: true`. The portable
  evidence is committed as `examples/swebench-pro-openlibrary/evaluation.json`.
- After enforcing literal P2P privacy, forced validation again passed the same
  18-check matrix and deterministic command
  `cmd_0b086a1b46cb4bc8bfe313320bfbeb65` still produced the exact official
  candidate patch (`sha256:4c6d940a...`) and passed all nine fresh-grader
  selectors. Both opt-in Docker integration tests also pass.
- The post-audit solver boundary no longer trusts redaction configuration: every
  selected selector must begin with a normalized repository-relative path, and
  `task run` stops with `solver_failed` before either solver if that file is
  still present. Focused tests cover visible files, missing files, traversal,
  absolute paths, command failure recording, and solver non-invocation.
- Deterministic command `cmd_7554f43c62aa432391d874149c85ffe6`
  exercised the new mandatory privacy gate on the OpenLibrary bundle, preserved
  the official frozen patch hash, passed all nine fresh-grader selectors, and
  was retrieved successfully through `task show`.
- Missing host executables now surface as stable `process_failed` domain errors
  instead of raw Python exceptions.
- Live SWE command `cmd_b9a96fc9b05d4a7c8d8d59a8cdaa6635` completed with
  the OpenAI solver in 70.9 seconds and nine tool actions. The requested
  `gpt-5.6` model was reported by the API as `gpt-5.6-sol`. The agent read and
  searched public code, made two source edits, passed the non-selected visible
  test, compiled its edited module, and finished without seeing selected test
  paths, hidden/golden material, task metadata, `/app`, Git history, or
  credential material.
- The live agent independently implemented `get_statement_values`; a fresh
  grader passed the one F2P and all eight P2P selectors with `solved: true`.
  Its complete patch hash is `sha256:5e8e620f...`. Because the model explicitly
  ran `py_compile`, the frozen patch also contains the generated ignored `.pyc`
  file. Preserving that binary side effect is intentional and demonstrates the
  lossless patch invariant rather than silently cleaning model output.
- The live command report, transcript, and patch hashes match their SQLite
  artifact records. No solver/grader container or temporary workspace remains,
  and the repository worktree remained untouched by the isolated run.
- Release verification repeated all 48 fast tests and both opt-in Docker
  lifecycle tests successfully. Source/tests also compile under Python 3.9,
  both bundle configs and the portable evaluation artifact parse as valid JSON,
  and `git diff --check` is clean.
- A fresh Python 3.9 virtual environment was upgraded to a current
  pip/setuptools, installed the project as an editable package, and exposed
  `task 0.1.0`. That installed entry point completed calculator `init`, forced
  validation, deterministic `run` with `solved: true`, and `show` against an
  independent temporary state directory. `pip check` found no broken
  requirements.
- Repository-hygiene scans found no credential/private-key patterns, tracked
  ignored files, assignment/feedback material, local databases, transcripts,
  logs, or bytecode. No named task container or task-runner temporary workspace
  remains.
- Final code polish commit `af1db62` normalizes unsafe state-directory errors;
  final documentation commit `7ba0b97` provides the submission README, design
  notes, environment example, and updated walkthrough. GitHub was rechecked as
  private, and local `HEAD` matched `origin/main` after the release push.
- The README installation path now presents a normal `pip install .` as the
  reviewer-facing default and documents editable installation separately for
  contributors; both expose the same `task` entry point. A fresh disposable
  Python 3.9 environment completed the normal install, built the wheel, exposed
  `task 0.1.0` and all five commands, and passed `pip check`.
- A second official SWE-bench Pro row was converted into the Project Runeberg
  OpenLibrary bundle at base commit `b70f9abab445676042e5c300dcf5dd8eac4afd18`.
  Its dataset test/golden patches match the official SHA-256 values, and init
  command `cmd_523688dec40247d58161f9fc348f89fd` produced a clean one-commit
  baseline plus pinned amd64 image `sha256:4e209b450289...`. The derived image
  contains no `/app`, Git history, task metadata, hidden patch, or golden patch.
  Forced validation `cmd_0645a9093b3940099eed1807761619de` observed the
  required baseline assertion failure, preserved its P2P test, and passed both
  selectors after applying the official golden patch. Deterministic command
  `cmd_b7334ba494454e359899f9f971a24c23` passed both fresh-grader selectors with
  `solved: true`.
- Live Runeberg command `cmd_c97c46b638cc4e5d80f28a4dd6e108e0` completed in
  88.5 seconds with 21 tool actions and `solved: true`. The model changed only
  `worksearch/code.py` and `worksearch/schemes/works.py`, passed the configured
  visible test plus 30 additional public tests, and then passed the hidden F2P
  and P2P selectors in a fresh grader. Its attempted `git diff` was rejected by
  the `python`-only command allowlist. Transcript scanning found no selected
  test path, bundle secret, `/app`, Git-history, or credential exposure; no
  solver workspace was used for grading. Portable evidence is stored in
  `examples/swebench-pro-openlibrary-runeberg/evaluation.json`.
- Post-run repository verification passed all 50 fast tests with only the two
  intentionally opt-in Docker tests skipped. Both bundle JSON files parse,
  recomputed build/validation/run fingerprints match the recorded evaluation,
  `git diff --check` is clean, credential and tracked-artifact scans are clean,
  `.task-runner/tmp` is empty, and Docker reports no remaining containers.
- Reviewer-facing cleanup removed the candidate name from package metadata,
  replaced a feedback-named dummy path in a configuration test, and replaced
  explicit private-material filenames in `.gitignore` with one generic
  `.private/` rule. The original three reference files were moved there without
  changing their contents. A disposable submission preview excluding `.git`,
  `.private`, `AGENTS.md`, `docs/PROJECT_STATUS.md`, local runner state, virtual
  environments, and build output passed all 50 fast tests (two opt-in Docker
  tests skipped). Content and filename scans found no `feedback`, `prompt.txt`,
  `rejection`, `codex`, internal handoff filename, reviewer name, candidate
  name, generated artifact, DOCX, or real-secret match. The only secret-pattern
  hits were the intentional empty/example `OPENAI_API_KEY` documentation.
- Workbench `dev` commits `1b72b57` (verified Runeberg benchmark) and `4f0bb58`
  (reviewer-facing metadata cleanup) were pushed to `origin/dev`. The private
  handoff remains workbench-only and will not be copied into the fresh
  submission repository.

## Audit findings and deliberate limits

- No remaining implementation deviation was found in the required
  init/validate/run/show lifecycle or in the rejection-focused evaluator
  invariants.
- Submission documentation now includes runnable CLI usage, bundle authoring,
  failure semantics, trust boundaries, limitations, SWE evidence, and a
  separate multi-section design document.
- The portable evaluation artifact records both the deterministic official
  patch run and the successful real OpenAI solver run. Generated transcripts,
  patches, and SQLite state remain ignored local artifacts by design.
- Version 1 intentionally supports pytest/JUnit semantics only. Container build
  and command execution are language-neutral; another framework needs a result
  adapter and schema entry rather than changes to the isolation lifecycle.
- Selected grading tests must live in dedicated files if all non-selected tests
  are to remain visible. File-level redaction is deliberately simple and
  auditable; both included bundles meet this authoring constraint.
- Task authors control Dockerfiles and base images. The runner prevents host
  access and excludes bundle secrets from its build context, but it does not
  prove an arbitrary third-party image contains no duplicate source checkout.
  The pinned OpenLibrary image is explicitly scrubbed because it did contain
  one.

## Submission repository policy

- This repository is the private workbench and must not be shared with the
  reviewers. Keep `AGENTS.md`, `docs/PROJECT_STATUS.md`, local reference files,
  and its existing history here so work can continue safely across sessions.
- At final release, copy only the approved submission files into a new temporary
  working tree, initialize an unrelated Git history, and create a small curated
  commit sequence. Do not rewrite or repurpose this workbench repository.
- Before pushing or inviting anyone, scan every commit, path, blob, commit
  message, author/committer field, and the final working tree for internal
  material. The scan must explicitly cover `AGENTS.md`, `PROJECT_STATUS.md`,
  `feedback`, `prompt.txt`, `rejection`, `codex`, assignment files, credentials,
  generated artifacts, and personal names. Review any intentional identity in
  Git metadata separately rather than silently accepting a match.
- Create the destination as a fresh private GitHub repository, confirm its
  visibility and default branch, push the curated history, repeat the full
  remote-history scan, and only then invite the three reviewers.

## Immediate next step

1. Let Ajay review the pushed `dev` branch and remaining product work.
2. When the implementation is finally approved, Ajay will create the separate
   private submission repository; audit it according to the policy above.
3. Invite the three reviewers only to that clean repository, then complete the
   separate submission form.

## Fresh-session resume checklist

Open the same repository directory and ask Codex:

> Read AGENTS.md and docs/PROJECT_STATUS.md, inspect git status and recent
> commits, then continue from the Immediate next step without redoing completed
> work.

For Codex CLI, the saved interactive session can also be resumed from this
working directory with `codex resume --last`. Even when resuming is unavailable,
the Git repository, `AGENTS.md`, this handoff, tests, and commit history remain
the source of truth.
