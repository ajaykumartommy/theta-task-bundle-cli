# Manual benchmark lifecycle

This task deliberately implements `add(a, b)` as multiplication. Its visible
tests only prove that the project imports and returns an integer; the selected
grading tests remain outside the repository build context.

The manual lifecycle demonstrates four facts:

1. The baseline environment builds and its visible tests pass.
2. After trusted hidden-test injection, pass-to-pass remains passing and the two
   fail-to-pass selectors fail through real assertions.
3. The known golden patch applies cleanly to a fresh baseline.
4. The golden patch makes every selected grading test pass.

The CLI will automate these transitions. It must not treat an arbitrary
nonzero process exit as proof of an expected fail-to-pass assertion.

## Verified result

The lifecycle was run in Docker on 2026-08-15 with network disabled, all Linux
capabilities dropped, `no-new-privileges`, and a read-only root filesystem.

| Phase | Selector or group | Result |
|---|---|---|
| Public baseline | `tests/test_visible.py` | 2 passed |
| Hidden baseline | pass-to-pass selector | passed, exit 0 |
| Hidden baseline | positive fail-to-pass selector | assertion failed, exit 1 |
| Hidden baseline | negative fail-to-pass selector | assertion failed, exit 1 |
| Invalid control | nonexistent selector | no tests ran, exit 4 |
| Golden grading | visible and hidden tests | 5 passed |

The two nonzero outcomes are deliberately different. Exit 1 came with one
collected test case and an assertion failure. Exit 4 came with no matching test
case. Strict validation must accept only the former for a baseline
fail-to-pass expectation.

