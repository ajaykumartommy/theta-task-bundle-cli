"""Semantic classification of one pytest selector from JUnit XML."""

from __future__ import annotations

import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Iterable

from task_runner.models import TestOutcome, TestResult
from task_runner.process import ProcessResult


def _detail(elements: Iterable[ET.Element], fallback: str) -> str:
    values = []
    for element in elements:
        message = element.get("message", "").strip()
        body = (element.text or "").strip()
        value = "\n".join(part for part in (message, body) if part)
        if value:
            values.append(value)
    result = "\n\n".join(values) or fallback
    return result[-4000:]


def _process_detail(process: ProcessResult) -> str:
    value = process.stderr.strip() or process.stdout.strip() or "no diagnostic output"
    return value[-4000:]


def _case_matches_selector(case: ET.Element, selector: str) -> bool:
    """Match pytest's JUnit classname/name pair to a configured node selector."""

    path_text, *nodes = selector.split("::")
    module = path_text[:-3] if path_text.endswith(".py") else path_text
    module = module.replace("/", ".")
    classname = case.get("classname", "")
    name = case.get("name", "")
    if not classname or not name:
        return False

    # A file selector collects every case in that module, including class cases.
    if not nodes:
        return classname == module or classname.startswith(module + ".")

    # A class selector reports the selected class as part of ``classname`` and
    # each collected method separately in ``name``.
    scope = ".".join((module, *nodes))
    if classname == scope or classname.startswith(scope + "."):
        return True

    expected_classname = ".".join((module, *nodes[:-1]))
    expected_name = nodes[-1]
    if classname != expected_classname:
        return False

    # Selecting the unparametrized function runs all of its parameter cases;
    # selecting an explicit ``[id]`` must match only that exact case.
    if "[" in expected_name:
        return name == expected_name
    return name == expected_name or name.startswith(expected_name + "[")


def classify_pytest_result(
    *,
    phase: str,
    bucket: str,
    selector: str,
    process: ProcessResult,
    report_path: Path,
) -> TestResult:
    if process.timed_out:
        return TestResult(
            phase=phase,
            bucket=bucket,
            selector=selector,
            outcome=TestOutcome.TIMEOUT,
            duration_ms=process.duration_ms,
            exit_code=None,
            detail="test command exceeded its configured timeout",
        )

    base = {
        "phase": phase,
        "bucket": bucket,
        "selector": selector,
        "duration_ms": process.duration_ms,
        "exit_code": process.exit_code,
    }
    if not report_path.is_file():
        return TestResult(
            **base,
            outcome=TestOutcome.INFRASTRUCTURE_ERROR,
            detail="JUnit report was not produced: " + _process_detail(process),
        )

    try:
        root = ET.parse(report_path).getroot()
    except (ET.ParseError, OSError) as exc:
        return TestResult(
            **base,
            outcome=TestOutcome.INFRASTRUCTURE_ERROR,
            detail=f"JUnit report could not be parsed: {exc}",
        )

    cases = list(root.iter("testcase"))
    output = (process.stdout + "\n" + process.stderr).lower()
    if not cases:
        outcome = (
            TestOutcome.COLLECTION_ERROR
            if "error collecting" in output or "errors during collection" in output
            else TestOutcome.NOT_COLLECTED
        )
        return TestResult(
            **base,
            outcome=outcome,
            detail=_process_detail(process),
        )

    matched_cases = [case for case in cases if _case_matches_selector(case, selector)]
    if not matched_cases:
        outcome = (
            TestOutcome.COLLECTION_ERROR
            if "error collecting" in output or "errors during collection" in output
            else TestOutcome.NOT_COLLECTED
        )
        return TestResult(
            **base,
            outcome=outcome,
            detail=f"configured selector {selector!r} was not present in JUnit report",
        )

    errors = [child for case in matched_cases for child in case.findall("error")]
    failures = [child for case in matched_cases for child in case.findall("failure")]
    skipped = [child for case in matched_cases for child in case.findall("skipped")]

    if errors:
        error_detail = _detail(errors, _process_detail(process))
        normalized = error_detail.lower()
        if "setup" in normalized:
            outcome = TestOutcome.SETUP_ERROR
        elif "collect" in normalized:
            outcome = TestOutcome.COLLECTION_ERROR
        else:
            outcome = TestOutcome.INFRASTRUCTURE_ERROR
        return TestResult(**base, outcome=outcome, detail=error_detail)
    if failures:
        return TestResult(
            **base,
            outcome=TestOutcome.ASSERTION_FAILURE,
            detail=_detail(failures, "selected test failed an assertion"),
        )
    if skipped:
        return TestResult(
            **base,
            outcome=TestOutcome.SKIPPED,
            detail=_detail(skipped, "selected test was skipped"),
        )
    if process.exit_code != 0:
        return TestResult(
            **base,
            outcome=TestOutcome.INFRASTRUCTURE_ERROR,
            detail="tests appear to pass but pytest exited nonzero: "
            + _process_detail(process),
        )
    return TestResult(
        **base,
        outcome=TestOutcome.PASS,
        detail=f"{len(matched_cases)} selected test case(s) passed",
    )
