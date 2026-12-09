from typing import Literal

from pydantic import BaseModel, Field

from models.final_pr_review import FinalPRReview


class PRReviewState(BaseModel):

    # Pull request context
    pr_diff: str = ""
    changed_files: str = ""

    # Reviewed commit information
    reviewed_head_sha: str | None = None
    reviewed_base_sha: str | None = None

    # Review output
    final_review: FinalPRReview | None = None

    # Execution metrics
    execution_time: float = 0.0
    token_usage: dict = Field(default_factory=dict)

    # Workflow status
    status: str = "pending"
    error: str | None = None

    # Execution mode
    review_mode: Literal["local", "github"] = "local"

    # Conditional routing
    review_route: str | None = None

    # Human-in-the-loop
    human_decision: Literal[
        "pending",
        "accepted",
        "rejected"
    ] = "pending"

    human_feedback: str | None = None

    # GitHub publishing
    github_comment_url: str | None = None

    inline_comment_results: dict = Field(
        default_factory=dict
    )
