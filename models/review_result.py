
from pydantic import BaseModel, Field
from models.finding import Finding, Category


class ReviewResult(BaseModel):

    reviewer: Category

    summary: str = Field(..., min_length=1)

    findings: list[Finding]

    files_reviewed: list[str]

    limitations: list[str]
