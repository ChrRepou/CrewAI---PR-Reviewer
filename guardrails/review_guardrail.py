"""Deterministic, fail-closed evidence filtering for review outputs."""
import re
from pathlib import Path
from typing import Any, Tuple

from crewai import TaskOutput
from pydantic import ValidationError
from models.finding import Finding
from models.review_result import ReviewResult
from models.final_pr_review import FinalPRReview, ReviewStatus

REPOSITORY_ROOT = (Path(__file__).resolve().parents[1] / "repository").resolve()
SUPPORTED_EXTENSIONS = {".ts", ".tsx", ".js", ".jsx", ".vue", ".java", ".py"}
LINE_TOLERANCE = 5
# Preserve literals, identifiers and contiguous operators; ignore formatting only.
TOKEN = re.compile(r""" "(?:\\.|[^"\\])*" | '(?:\\.|[^'\\])*' | `(?:\\.|[^`\\])*` | [\w$]+ | [=<>!&|+*/%^-]+ | [^\s] """, re.VERBOSE | re.DOTALL)


def strip_code_fences(code: str) -> str:
    code = code.strip()
    match = re.fullmatch(r"```[^\n]*\n(.*?)\n```", code, re.DOTALL)
    return match.group(1) if match else code


def normalize_code(code: str) -> str:
    return "\x1f".join(TOKEN.findall(strip_code_fences(code)))


def canonical_evidence(finding: Finding) -> tuple[int, str]:
    relative = Path(finding.file.replace("\\", "/"))
    path = (REPOSITORY_ROOT / relative).resolve()
    if relative.is_absolute() or not path.is_relative_to(REPOSITORY_ROOT):
        raise ValueError("File outside permitted repository.")
    if any(part.startswith(".") for part in path.relative_to(REPOSITORY_ROOT).parts):
        raise ValueError("Hidden paths are not permitted.")
    if path.suffix.lower() not in SUPPORTED_EXTENSIONS or not path.is_file():
        raise ValueError("Unsupported or missing source file.")
    if path.stat().st_size > 100_000:
        raise ValueError("Source file exceeds size limit.")
    source = path.read_text(encoding="utf-8")
    lines = source.splitlines()
    if not 1 <= finding.line_number <= len(lines):
        raise ValueError("Invalid source line.")
    evidence = strip_code_fences(finding.evidence)
    # Read File prefixes each line with its source line number.
    if all(re.match(r"^\s*\d+:\s", x) for x in evidence.splitlines() if x.strip()):
        evidence = re.sub(r"^\s*\d+: ", "", evidence, flags=re.MULTILINE)
    tokens = TOKEN.findall(evidence)
    if not tokens or len(evidence) > 8000:
        raise ValueError("Missing or oversized evidence.")
    matches = list(TOKEN.finditer(source))
    values = [m.group() for m in matches]
    found = []
    for i, match in enumerate(matches):
        if match.group() != tokens[0] or values[i:i+len(tokens)] != tokens:
            continue
        first = source.count("\n", 0, match.start()) + 1
        last = source.count("\n", 0, matches[i+len(tokens)-1].end()) + 1
        if first - LINE_TOLERANCE <= finding.line_number <= last + LINE_TOLERANCE:
            found.append((first, last, match.start(), matches[i+len(tokens)-1].end()))
    # Prefer a match containing the reported line. Reject ambiguous locations.
    exact = [m for m in found if m[0] <= finding.line_number <= m[1]]
    candidates = exact or found
    if len(candidates) != 1:
        raise ValueError("Evidence missing or ambiguous near reported line.")
    first, last, start, end = candidates[0]
    corrected_line = min(max(finding.line_number, first), last)
    return corrected_line, source[start:end]


def validate_finding(finding: Finding) -> list[str]:
    try:
        canonical_evidence(finding)
        return []
    except (OSError, UnicodeError, ValueError, RuntimeError) as exc:
        return [f"{finding.file}:{finding.line_number}: {exc}"]


def sanitize_review(review: ReviewResult | FinalPRReview):
    """Retain only verifiable findings; report omissions instead of aborting."""
    accepted, omissions, seen = [], [], set()
    for finding in review.findings:
        try:
            if isinstance(review, ReviewResult) and finding.category != review.reviewer:
                raise ValueError("Category outside reviewer role.")
            line, evidence = canonical_evidence(finding)
            clean = finding.model_copy(update={
                "file": finding.file.replace("\\", "/"),
                "line_number": line, "evidence": evidence
            })
            key = (clean.file, line, clean.category, clean.title.strip().casefold())
            if key in seen:
                raise ValueError("Duplicate finding.")
            seen.add(key)
            accepted.append(clean)
        except (OSError, UnicodeError, ValueError, RuntimeError) as exc:
            omissions.append(f"Omitted finding at {finding.file}:{finding.line_number}: {exc}")
    updates = {"findings": accepted, "limitations": list(dict.fromkeys([*review.limitations, *omissions]))}
    if isinstance(review, ReviewResult) and omissions:
        updates["summary"] = f"{len(accepted)} findings retained after source verification; some were omitted."
    if isinstance(review, FinalPRReview) and omissions:
        # Remove narrative claims potentially based on discarded findings.
        updates.update(
            review_status=ReviewStatus.NEEDS_HUMAN_REVIEW,
            executive_summary=f"{len(accepted)} findings retained after source verification. Some findings could not be verified.",
            justification="Incomplete evidence validation requires human review.",
            action_plan=["Inspect retained findings and validation limitations."],
            positive_observations=[]
        )
    if omissions:
        print(f"[Guardrail] Omitted {len(omissions)} unsupported or duplicate finding(s).")
    print(f"[Guardrail] Retained {len(accepted)} evidence-matched finding(s).")
    return review.model_copy(update=updates)


def validate_review(result: TaskOutput) -> Tuple[bool, Any]:
    try:
        if not isinstance(result.pydantic, (ReviewResult, FinalPRReview)):
            return False, "Return a validated ReviewResult or FinalPRReview object."
        clean = sanitize_review(result.pydantic)
        return True, clean.model_dump_json()
    except (ValidationError, AttributeError, TypeError):
        return False, "Invalid structured review output."
