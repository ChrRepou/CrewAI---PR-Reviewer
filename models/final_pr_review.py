
from enum import Enum
from pydantic import BaseModel, Field
from models.finding import Finding, Severity


class ReviewStatus(str, Enum):

    CHANGES_REQUESTED = "changes_requested"

    NEEDS_HUMAN_REVIEW = "needs_human_review"

    NO_BLOCKING_FINDINGS = "no_blocking_findings"


class FinalPRReview(BaseModel):

    executive_summary: str = Field(..., min_length=1)

    review_status: ReviewStatus

    justification: str

    findings: list[Finding]

    action_plan: list[str]

    positive_observations: list[str]

    limitations: list[str]

    @property
    def total_findings(self) -> int:
        return len(self.findings)

    @property
    def findings_by_severity(self) -> dict[str, int]:
        return {
            severity.value: sum(
                finding.severity == severity
                for finding in self.findings
            )
            for severity in Severity
        }
