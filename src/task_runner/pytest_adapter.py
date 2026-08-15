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

    errors = [child for case in cases for child in case.findall("error")]
    failures = [child for case in cases for child in case.findall("failure")]
    skipped = [child for case in cases for child in case.findall("skipped")]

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
    if skipped:
        return TestResult(
            **base,
            outcome=TestOutcome.SKIPPED,
            detail=_detail(skipped, "selected test was skipped"),
        )
    if failures:
        return TestResult(
            **base,
            outcome=TestOutcome.ASSERTION_FAILURE,
            detail=_detail(failures, "selected test failed an assertion"),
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
        detail=f"{len(cases)} selected test case(s) passed",
    )
