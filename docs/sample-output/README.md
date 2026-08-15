# Sample lifecycle output

These sanitized, abridged files come from a successful real-agent run of the
included calculator task. They let a reviewer follow the product flow without
Docker or an API key:

1. [`run-report.json`](run-report.json) shows the validated baseline, frozen
   candidate patch, fresh grading results, and final `solved: true` decision.
2. [`task-show.json`](task-show.json) shows the same command reconstructed from
   SQLite, including ordered boundary events, artifact digests, normalized test
   results, and verified log content.
3. [`agent-transcript.txt`](agent-transcript.txt) is a ten-line excerpt of the
   public tool sequence: list, read implementation, read tests, edit, run tests,
   then finish.

Only presentation data was changed: the command ID is illustrative, local
absolute paths use `$STATE_DIR`, timestamps and API response identifiers are
removed, and verbose assertion traces are shortened. No hidden test source,
model reasoning, credentials, or private machine information is included.
Generated runtime state under `.task-runner/` remains ignored by Git; these
small files are intentionally maintained as review documentation.
