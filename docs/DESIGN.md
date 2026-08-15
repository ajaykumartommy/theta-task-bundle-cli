# Design notes

## Lifecycle and reproducibility

The runner models a task as three progressively broader identities rather than
one loose cache key. The build fingerprint covers the public source identity,
Dockerfile, work directory, task ID, schema, and runner version. The validation
fingerprint adds the exact test argv, timeouts, ordered selectors, hidden-test
patch, and golden patch. The run fingerprint additionally covers the public
description, solver redaction, visible-test command, and executable allowlist.
An image is reusable only when its embedded label matches the build
fingerprint, while a validation marker must also match the baseline commit,
image ID, and complete ordered result matrix. This costs more hashing and
metadata than reusing a task-name image, but it prevents the stale-success
failure mode that is especially dangerous in benchmark infrastructure.

Remote source acquisition checks out the requested full commit SHA with a
depth-one fetch, copies only the public tree, and creates a new synthetic
single-commit repository with no remote. Local sources use the same snapshot
path and are content-hashed. The synthetic commit differs from the upstream
SHA, but its tree is the requested source while its history cannot reveal a
solution or hidden task material. Docker builds receive that sanitized tree and
the chosen Dockerfile, never the full bundle directory. This makes the source
tree reproducible and gives the solver useful Git-diff semantics without
exposing upstream history.

## Privacy boundary and grading integrity

Selected grading tests remain a trusted-runner concern. F2P tests are normally
introduced by a hidden patch. If a P2P test exists in the upstream tree, an
optional redaction patch deletes its dedicated file in the solver view and is
committed using a Git directory outside the mounted workspace. Before either
solver receives control, a mandatory gate verifies that every configured P2P
and F2P file path is absent. A bundle with incomplete redaction fails closed.
The external redaction commit means candidate diff capture starts from the
redacted public state, so privacy changes are not mistaken for model changes.

Solver output is represented as an immutable, binary-capable Git patch rather
than a copied container filesystem. The runner stages with `git add --all
--force`, preserving additions, modifications, renames, deletions, ignored
files, and binary files. After capture, the solver workspace is destroyed. A
different temporary workspace is cloned from the unredacted sanitized
baseline, the frozen patch hash is rechecked, the candidate is applied with a
separate `git apply --check`, and only then are hidden tests introduced. Failed
or partial application is terminal. This design is somewhat slower than
grading the dirty solver directory, but it proves that the reported patch—and
nothing else from the solver environment—is what passed.

File-level P2P redaction is deliberately narrower than parsing test source. A
Python-AST rewriter could remove individual functions, but it would introduce
language-specific complexity and could leave fixtures or parametrization data
that reveal the selected tests. Version 1 instead requires selected tests to be
kept in dedicated files. That authoring constraint is easy to explain, verify,
and extend later through explicit adapter-owned redaction strategies.

## Test semantics and observability

The evaluator does not infer meaning from process exit codes. Every configured
pytest selector runs independently and must produce JUnit XML. The adapter
distinguishes a passing test, a selected test that ran and failed, a skip, no
collection, collection failure, setup failure, timeout, and infrastructure
failure. Baseline F2P accepts only a collected test failure; baseline P2P and
all golden/grading selectors require a pass. Running selectors independently is
less performant than one large pytest invocation, but it makes each configured
contract item attributable and prevents a passing subset from hiding an
uncollected selector. The adapter additionally matches JUnit `classname` and
`name` values to the configured pytest node selector, including parameter IDs;
unrelated cases are ignored, an absent match is `not_collected`, and matched
outcomes use the severity order error, failure, skipped, then pass.

SQLite is the local source of operational truth. A command row is created
before initialization work begins and is finalized on both expected and
unexpected failures. Ordered events show lifecycle transitions, test-result
rows retain normalized outcomes and details, and artifact rows bind paths to
SHA-256 digests. Human-readable JSON reports mirror the important data, while
raw stdout, stderr, JUnit, solver patches, and real-agent transcripts make poor
solver behavior debuggable. The database and generated artifacts remain local
runtime state; the checked-in SWE-bench Pro evaluation JSON is the portable
summary suitable for repository review.

## Solver design and isolation

The deterministic patch backend exists for repeatability, negative tests, and
offline evaluator use. The real OpenAI backend is a genuine iterative coding
agent rather than a one-shot patch prompt. A Responses API loop exposes bounded
tools for listing, literal search, ranged reads, exact text replacement, file
creation/deletion, visible tests, and allowlisted container commands. Existing
files must be read before mutation, paths are resolved against the public
workspace with symlink and `.git` confinement, and model-selected argv is sent
as an argument array without a host shell. `finish` is rejected until the agent
has inspected, edited, and run visible tests.

Every test and agent command runs in a named disposable Docker container with
networking disabled, a read-only root filesystem, all capabilities dropped,
`no-new-privileges`, resource limits, and bounded tmpfs. A writable workspace
is mounted only for solver actions. One monotonic deadline governs the full
agent run; individual API and tool calls receive at most the remaining time,
and container cleanup force-removes the entire named container even after the
host-side process group is killed. These controls contain untrusted solver
commands, but Docker itself and the task-authored Dockerfile/base image remain
trusted infrastructure inputs.

The runner cannot generically prove that an arbitrary third-party image lacks
another copy of a repository outside the configured work directory. Performing
a whole-filesystem content scan would be expensive, prone to false positives,
and still weaker than controlling image provenance. The included OpenLibrary
task documents this boundary concretely: its official image contained an
upstream checkout at `/app`, so the derived image copies only the required
dependency, removes its Git pointer, and deletes `/app`. Production task intake
could add signed image policies, build attestations, and organization-specific
image scanners without changing the solver/grader separation.

## Extension and scaling path

Version 1 implements pytest/JUnit semantics because semantic result parsing is
the framework-specific part of the system. Repository acquisition, Docker
execution, workspace privacy, patch freezing, grading, and persistence are
otherwise language-neutral. Supporting another framework should add a strict
adapter that renders commands and classifies structured results; it should not
weaken the exact selector matrix or fall back to zero-versus-nonzero behavior.

At larger scale, the command/session interface is a natural boundary for a job
queue, remote workers, object storage, and a shared relational database. Build
and validation fingerprints can become cross-worker cache keys, while artifact
digests can address immutable remote blobs. Those components are intentionally
absent here: a local CLI with Docker and SQLite is sufficient to demonstrate
the correctness and isolation properties within the take-home scope, and is
small enough for a reviewer to audit directly.
