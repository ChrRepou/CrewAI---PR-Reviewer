
from pathlib import Path
from typing import Any, Tuple

from crewai import TaskOutput
from pydantic import ValidationError

from models.finding import Finding
from models.review_result import ReviewResult
from models.final_pr_review import FinalPRReview


REPOSITORY_ROOT = (
    Path(__file__).resolve().parent.parent / "repository"
).resolve()

SUPPORTED_EXTENSIONS = {
    ".ts", ".tsx", ".js", ".jsx",
    ".vue", ".java", ".py"
}


def normalize_code(code: str) -> str:
    return " ".join(code.split())


def validate_finding(finding: Finding) -> list[str]:

    errors = []

    try:
        relative_path = Path(finding.file)

        if relative_path.is_absolute():
            return ["File path must be relative."]

        file_path = (
            REPOSITORY_ROOT / relative_path
        ).resolve()

        if not file_path.is_relative_to(REPOSITORY_ROOT):
            return ["File is outside the permitted repository."]

        if file_path.suffix.lower() not in SUPPORTED_EXTENSIONS:
            return ["Unsupported source file type."]

        if not file_path.is_file():
            return [f"File not found: {finding.file}"]

        if file_path.stat().st_size > 100_000:
            return ["Source file exceeds the size limit."]

        lines = file_path.read_text(
            encoding="utf-8"
        ).splitlines()

        if not 1 <= finding.line_number <= len(lines):
            return [
                f"Invalid line number {finding.line_number} "
                f"for {finding.file}."
            ]

        source_index = finding.line_number - 1

        evidence = normalize_code(finding.evidence)

        # Allow multiline evidence and nearby context.
        evidence_line_count = len(
            finding.evidence.splitlines()
        )

        start = max(0, source_index - 2)

        end = min(
            len(lines),
            source_index + evidence_line_count + 2
        )

        source_context = normalize_code(
            "\n".join(lines[start:end])
        )

        if not evidence or evidence not in source_context:
            errors.append(
                f"Evidence does not match source code near "
                f"{finding.file}:{finding.line_number}."
            )

    except (OSError, UnicodeError, ValueError, RuntimeError):
        errors.append("Unable to validate the source file.")

    return errors


def validate_review(
    result: TaskOutput
) -> Tuple[bool, Any]:

    try:
        if isinstance(
            result.pydantic,
            (ReviewResult, FinalPRReview)
        ):
            review = result.pydantic

        else:
            return (
                False,
                "The output must be a validated "
                "ReviewResult or FinalPRReview object."
            )

        errors = []
        seen_findings = set()

        for finding in review.findings:

            errors.extend(validate_finding(finding))

            finding_key = (
                finding.file,
                finding.line_number,
                finding.category.value,
                finding.title.strip().casefold()
            )

            if finding_key in seen_findings:
                errors.append(
                    f"Duplicate finding: {finding.title}"
                )

            seen_findings.add(finding_key)

            if isinstance(review, ReviewResult):
                if finding.category != review.reviewer:
                    errors.append(
                        f"Finding '{finding.title}' has a "
                        "category outside the reviewer's role."
                    )

        if errors:
            return (
                False,
                "Correct the following validation errors:\n"
                + "\n".join(errors)
            )

        return True, review.model_dump_json()

    except (ValidationError, AttributeError, TypeError):
        return False, "Invalid structured review output."
