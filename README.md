# Theta Task Runner

A focused Python CLI for packaging coding-agent tasks, proving their baseline
test contract, running a solver without selected grading tests, and evaluating
the solver's frozen patch in a fresh Docker environment.

The runner is intentionally small: one process, Docker, SQLite, Git patches,
and a strict pytest/JUnit adapter. Its main concern is that a passing report
actually means what it claims.

## What it guarantees

- `task init` creates a sanitized, single-commit baseline and a
  content-addressed Docker image.
- `task validate` accepts a bundle only when every P2P selector passes on the
  baseline, every F2P selector is collected and fails during test execution,
  and the golden patch makes every selector pass.
- `task run` refuses to start a solver without an exact valid baseline marker.
- Selected P2P/F2P test files, hidden patches, the golden patch, bundle
  metadata, and solution-bearing Git history are outside the solver boundary.
- The solver's complete Git change set is frozen, including additions,
  deletions, renames, ignored files, and binary files.
- Grading applies only that frozen patch to a fresh baseline, introduces hidden
  tests afterward, and treats partial patch application as a terminal error.
- Every lifecycle command records structured events, artifacts, and test
  results in SQLite and can be inspected with `task show`.

```mermaid
flowchart LR
    source[Public source] --> baseline[Sanitized single-commit baseline]
    selected[Selected P2P/F2P tests] --> validation[Trusted baseline and golden validation]
    golden[Golden patch] --> validation
    baseline --> validation
    validation -->|valid marker required| solver["Isolated solver workspace<br/>(no selected tests or solution history)"]
    baseline --> solver
    solver --> patch[Frozen complete Git patch]
    baseline --> grader[Fresh grading workspace]
    patch --> grader
    selected -->|introduced after solver destruction| grader
    grader --> report[Structured report and SQLite log]
```

## Requirements

- Python 3.9 or newer
- Git
- A running Docker-compatible daemon such as Docker Desktop or Colima
- An OpenAI API key only when using the optional real-agent solver

The OpenLibrary SWE-bench Pro example uses a pinned `linux/amd64` image. On an
Apple Silicon host, Docker Desktop can run it through emulation, so it is slower
than the calculator example.

## Installation

From the repository root:

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip setuptools
python -m pip install .
docker info
task --version
task --help
```

For development, install with `python -m pip install --editable .` instead so
source edits are reflected without reinstalling. Both installation modes expose
the same `task` command.

For development without installing the package, prefix commands with
`PYTHONPATH=src python3 -m task_runner` instead of `task`.

## Five-minute walkthrough

The calculator bundle is deliberately tiny and requires no API access.

```bash
task init examples/calculator-task
task validate examples/calculator-task
task run examples/calculator-task \
  --solver patch \
  --solver-patch examples/calculator-task/golden/solution.patch
```

Each command prints JSON containing a `command_id`. Query any completed or
failed command with:

```bash
task show <command-id>
```

Add `--with-logs` to inline verified, size-bounded stdout and stderr artifacts:

```bash
task show <command-id> --with-logs
```

By default, runtime state is written under `.task-runner/`:

- `state.db` contains commands, lifecycle events, artifacts, and normalized
  test results.
- `commands/<command-id>/report.json` is the structured report when execution
  reaches its reporting phase; SQLite still records earlier failures.
- `commands/<command-id>/solver.patch` is the immutable candidate change set.
- Test stdout, stderr, and JUnit reports are retained for debugging.
- Real-agent runs also retain a bounded JSON tool transcript.

The state directory and generated artifacts are ignored by Git.

## Two-minute lifecycle trace

To inspect a completed agent run without installing Docker, start with the
[sanitized sample-output guide](docs/sample-output/README.md). It links a run
report, the corresponding `task show --with-logs` record, and a short tool
transcript showing the agent list files, read code and tests, edit, run visible
tests, and finish. These are curated documentation samples; ordinary runtime
artifacts remain ignored.

## CLI reference

### Initialize a task

```bash
task init <bundle> [--state-dir .task-runner]
```

Initialization acquires the configured local tree or exact remote commit,
removes upstream Git history and remotes, creates one synthetic baseline
commit, and builds an image from a sanitized context. Every resolved image,
including a cached one, must then pass an in-container smoke check using the
configured test-runner invocation with its dynamic selector/report arguments
removed. A Dockerfile that builds but cannot load the test runner therefore
fails at `init` with a clear diagnostic instead of during validation. Build
reuse requires the same source identity, Dockerfile, work directory, bundle
schema, task ID, and runner version.

### Validate the test contract

```bash
task validate <bundle> [--force] [--state-dir .task-runner]
```

Validation runs every selector independently and consumes JUnit XML instead of
guessing from an exit code. An exact validation marker may be reused; `--force`
reruns the complete matrix. Cached markers are rejected unless their ordered
selector results, fingerprints, baseline commit, build fingerprint, and image
ID still match.

### Run a deterministic patch solver

```bash
task run <bundle> \
  --solver patch \
  --solver-patch path/to/candidate.patch
```

This backend is useful for repeatable integration tests and offline evaluator
checks. The candidate patch is still applied inside the public solver
workspace, frozen, destroyed with that workspace, and graded from scratch.

### Run the real OpenAI coding agent

Keep the credential in the environment; never add it to a bundle or commit it.

```bash
export OPENAI_API_KEY="..."

task run <bundle> \
  --solver openai \
  --model gpt-5.6 \
  --agent-max-steps 30 \
  --agent-timeout-seconds 900
```

The agent is a bounded Responses API tool loop. It can list and search public
files, read bounded ranges, make exact edits, create or delete files, run
allowlisted argv commands inside the network-disabled task container, observe
their output, and iterate. It cannot call `finish` until it has inspected the
repository, made an edit, and run the configured visible tests.

`--agent-timeout-seconds` is one monotonic whole-run deadline. Each model
request and container command receives only the remaining budget, and a timed
out command is followed by forced removal of its entire named container.

### Inspect fingerprints and command records

```bash
task fingerprint <bundle>
task list [--database .task-runner/state.db] [--limit 20]
task show <command-id> \
  [--database .task-runner/state.db] \
  [--with-logs]
```

Fingerprints are layered: public build inputs determine the image/baseline key;
test commands, selectors, and trusted patches determine validation identity;
the task description and solver settings additionally determine run identity.
`task list` prints the most recent commands, newest first, with their status,
error code, and result summary, so a collaborator can find the command ID they
need without opening the database. `task show` then reconstructs that
command's full record; `--with-logs` verifies each stdout/stderr artifact
against its recorded SHA-256 before including up to 64 KiB of text. Missing,
changed, and truncated artifacts are identified explicitly.

## Bundle format

A bundle owns the task definition and trusted evaluation inputs. The included
calculator example has this shape:

```text
calculator-task/
├── task.json
├── description.md
├── repository/
├── environment/Dockerfile
├── hidden/tests.patch
└── golden/solution.patch
```

The required `task.json` fields are:

| Field | Purpose |
|---|---|
| `schema_version` | Currently `1`; unknown schemas fail closed. |
| `task_id` | Stable lowercase identifier used for state and image names. |
| `repository` | A local directory or HTTPS Git URL plus a full 40-character commit SHA. |
| `description` | Public problem statement provided to the solver. |
| `environment` | Bundle-relative Dockerfile and absolute container work directory. |
| `tests` | Adapter, argv template, timeout, F2P selectors, and P2P selectors. |
| `patches` | Hidden-test patch, golden patch, and optional solver-redaction patch. |
| `solver` | Visible-test argv and executable-name allowlist. |

Test command entries are argv elements, not shell text. The command must contain
`{selector}` and `{report}` placeholders. Version 1 supports pytest selectors
and requires every selector to start with a normalized repository-relative
path, for example `tests/test_feature.py::test_regression`.

### Selected-test privacy

Every configured F2P and P2P file must be absent before either solver receives
control. Tests introduced only by `hidden/tests.patch` are naturally absent. If
a selected P2P file already exists in the upstream commit, provide
`patches.solver_redaction`; the runner applies and commits that deletion using
Git metadata kept outside the mounted workspace. It then verifies the selected
paths are absent and fails with `solver_failed` if redaction was incomplete.

For version 1, selected tests should live in dedicated files. This keeps every
non-selected test visible while allowing simple, auditable file-level
redaction. The redaction commit never appears in the candidate patch, and the
original selected tests return in the fresh grading baseline.

## Failure semantics

A nonzero test exit is not automatically a valid F2P failure. The pytest/JUnit
adapter distinguishes:

- `pass`
- `assertion_failure` (a selected test ran and failed)
- `skipped`
- `not_collected`
- `collection_error`
- `setup_error`
- `timeout`
- `infrastructure_error`

Only `assertion_failure` is valid for an F2P selector on the baseline. Every
golden and grading selector must be `pass`. Missing reports, malformed XML,
nonzero exits paired with passing XML, missing selectors, skips, setup errors,
and timeouts remain distinct failures in the JSON report and database.

Expected CLI failures use stable codes such as `invalid_bundle`,
`validation_failed`, `solver_failed`, and `solver_patch_rejected`.

## Isolation and trust boundary

Solver/test containers run with no network, a read-only root filesystem, all
Linux capabilities dropped, `no-new-privileges`, PID/memory/CPU limits, and a
bounded tmpfs. Writable mounts are limited to the disposable public workspace
during solver actions and an isolated command-results directory; Git metadata
lives outside both. Model-controlled argv and paths are validated and are never
interpolated into a host shell.

Bundle authors are trusted to provide the Dockerfile, patches, and base image.
Docker image builds necessarily execute author-supplied Dockerfile steps. The
runner excludes the full task bundle from the build context, but it cannot
generically prove a third-party base image contains no alternate source copy.
The included OpenLibrary image originally contained one at `/app`; its derived
Dockerfile preserves the needed dependency and explicitly removes that checkout
and its Git pointer before solver execution.

See [docs/DESIGN.md](docs/DESIGN.md) for the architectural tradeoffs and
extension points.

## SWE-bench Pro evidence

`examples/swebench-pro-openlibrary/` packages an official OpenLibrary
SWE-bench Pro instance at exact upstream commit
`90475fb6c168e8317e22bd5fbe057d98e570a715` with a digest-pinned benchmark
image.

```bash
task init examples/swebench-pro-openlibrary
task validate examples/swebench-pro-openlibrary

task run examples/swebench-pro-openlibrary \
  --solver patch \
  --solver-patch examples/swebench-pro-openlibrary/golden/solution.patch
```

The portable [evaluation artifact](examples/swebench-pro-openlibrary/evaluation.json)
records both a deterministic reference run and a real OpenAI agent run. The
reference patch passed one F2P and eight P2P selectors. The real agent used nine
tool actions, independently implemented the missing behavior, and also passed
all nine selectors in a fresh grader.

The live agent explicitly ran `py_compile`, which created ignored bytecode in
its workspace. The runner preserved that binary file in the frozen patch. This
is intentional: silently filtering solver-created artifacts would make the
reported candidate differ from what was actually graded.

A second independent official instance is packaged at
`examples/swebench-pro-openlibrary-runeberg/`:

```bash
task init examples/swebench-pro-openlibrary-runeberg
task validate examples/swebench-pro-openlibrary-runeberg

task run examples/swebench-pro-openlibrary-runeberg \
  --solver openai \
  --model gpt-5.6
```

Its [evaluation artifact](examples/swebench-pro-openlibrary-runeberg/evaluation.json)
records strict baseline/golden validation, a deterministic reference run, and
a real agent run. The live agent used 21 tool actions, passed 31 public tests,
changed only two source files, and passed the independent F2P and P2P selectors
after its frozen patch was applied to a fresh baseline.

## Development and verification

Run the fast suite:

```bash
PYTHONPATH=src python3 -m unittest discover -s tests -p 'test_*.py' -v
```

Run the opt-in Docker lifecycle tests:

```bash
THETA_RUN_DOCKER_TESTS=1 PYTHONPATH=src \
  python3 -m unittest discover -s tests -p test_docker_integration.py -v
```

The tests cover strict cache reuse, semantic pytest outcomes, process-group and
container timeout cleanup, host-shell avoidance, traversal and symlink
confinement, selected-test privacy, complete binary-capable patch capture,
fresh-baseline grading, failed patch application, SQLite records, and an
iterative mocked Responses API session.

## Current scope

Version 1 implements pytest/JUnit result semantics. Container builds and argv
execution are language-neutral, so another framework can be added behind a
result adapter without changing the isolation, patch-freezing, grading, or
database lifecycle. Distributed workers, Kubernetes, a web UI, and remote
artifact storage are deliberately outside this take-home's scope.
