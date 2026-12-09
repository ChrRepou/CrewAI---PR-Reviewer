import os
import json
import subprocess

from pathlib import Path
from time import perf_counter
from typing import Literal

from crewai.flow.flow import (
    Flow,
    start,
    listen,
    router,
    or_
)

from crewai.project import load_crew

from models.pr_review_state import PRReviewState
from models.final_pr_review import FinalPRReview
from guardrails.review_guardrail import sanitize_review

from services.pr_context_service import PRContextService
from services.review_formatter import ReviewFormatter
from services.github_review_publisher import (
    GitHubReviewPublisher
)


PROJECT_ROOT = Path(__file__).resolve().parents[1]

OUTPUT_DIR = PROJECT_ROOT / "output"

JSON_OUTPUT_FILE = OUTPUT_DIR / "pr_review.json"

MARKDOWN_OUTPUT_FILE = OUTPUT_DIR / "pr_review.md"

REPOSITORY_DIR = PROJECT_ROOT / "repository"


class PRReviewFlow(Flow[PRReviewState]):

    # --------------------------------------------------
    # 1. Collect PR Context
    # --------------------------------------------------

    @start()
    def collect_pr_context(self):

        print("\nCollecting PR context...")

        self.state.status = "collecting_context"
        self.state.error = None
        self.state.final_review = None
        self.state.review_route = None
        self.state.human_decision = "pending"
        self.state.human_feedback = None
        self.state.execution_time = 0.0
        self.state.token_usage = {}
        self.state.github_comment_url = None
        self.state.inline_comment_results = {}
        self.state.reviewed_head_sha = None
        self.state.reviewed_base_sha = None

        try:

            mode = os.getenv(
                "REVIEW_MODE",
                "local"
            ).strip().lower()

            if mode not in ("local", "github"):
                raise ValueError("Invalid REVIEW_MODE.")

            self.state.review_mode = mode

            publisher = self.get_github_publisher()

            # Capture the PR version before reviewing it.
            pr = publisher.validate_pull_request()

            self.state.reviewed_head_sha = (
                pr["head"]["sha"]
            )

            self.state.reviewed_base_sha = (
                pr["base"]["sha"]
            )

            # Ensure the local repository matches the PR.
            self.validate_local_repository()

            context = PRContextService().collect()

            self.state.pr_diff = context["pr_diff"]

            self.state.changed_files = (
                context["changed_files"]
            )

            # Ensure the PR did not change during retrieval.
            self.validate_reviewed_pr()

            self.state.status = "context_collected"

            print(f"Review mode: {self.state.review_mode}")

            print(
                f"Reviewed commit: "
                f"{self.state.reviewed_head_sha}"
            )

            print("PR context collected successfully.")

        except Exception as error:

            self.handle_error(error)

            raise

    # --------------------------------------------------
    # 2. Execute PR Review Crew
    # --------------------------------------------------

    @listen(collect_pr_context)
    def execute_review(self):

        print("\nStarting PR Review Crew...")

        self.state.status = "reviewing"

        start_time = perf_counter()

        try:

            crew, default_inputs = load_crew(
                PROJECT_ROOT / "crew.jsonc"
            )

            result = crew.kickoff(
                inputs={
                    **default_inputs,
                    "pr_diff": self.state.pr_diff,
                    "changed_files": self.state.changed_files
                }
            )

            if not isinstance(
                result.pydantic,
                FinalPRReview
            ):
                raise ValueError(
                    "Crew did not return a valid "
                    "FinalPRReview."
                )

            self.state.final_review = result.pydantic
            # Preserve prior reviewer omissions even if the lead overlooks them.
            prior_limits = []
            for task_output in getattr(result, "tasks_output", [])[:-1]:
                prior = getattr(task_output, "pydantic", None)
                if prior is not None:
                    prior_limits.extend(getattr(prior, "limitations", []))
            self.state.final_review.limitations = list(dict.fromkeys(
                [*self.state.final_review.limitations, *prior_limits]
            ))
            if any(x.startswith("Omitted finding at ") for x in prior_limits):
                if self.state.final_review.review_status == "no_blocking_findings":
                    from models.final_pr_review import ReviewStatus
                    self.state.final_review.review_status = ReviewStatus.NEEDS_HUMAN_REVIEW

            if result.token_usage is not None:

                self.state.token_usage = (
                    result.token_usage.model_dump(
                        mode="json"
                    )
                )

            self.state.status = "review_completed"

            print("\nPR Review completed successfully.")

            print(
                f"Token usage: "
                f"{self.state.token_usage}"
            )

        except Exception as error:

            self.handle_error(error)

            raise

        finally:

            self.state.execution_time = (
                perf_counter() - start_time
            )

    # --------------------------------------------------
    # 3. Validate Final Review
    # --------------------------------------------------

    @listen(execute_review)
    def validate_review(self):

        print("\nValidating final review...")

        self.state.status = "validating"

        try:

            if self.state.final_review is None:
                raise ValueError("Final review is missing.")

            self.state.final_review = (
                FinalPRReview.model_validate(
                    self.state.final_review.model_dump()
                )
            )

            self.state.final_review = sanitize_review(self.state.final_review)

            self.validate_reviewed_pr()

            self.validate_local_repository()

            self.state.status = "validated"

            print("Final review validated successfully.")

        except Exception as error:

            self.handle_error(error)

            raise

    # --------------------------------------------------
    # 4. Save Preliminary Review
    # --------------------------------------------------

    @listen(validate_review)
    def save_review(self):

        print("\nSaving preliminary PR review...")

        self.state.status = "saving"

        try:

            self.write_report()

            self.state.status = "report_saved"

            print(f"JSON report: {JSON_OUTPUT_FILE}")

            print(f"Markdown report: {MARKDOWN_OUTPUT_FILE}")

            print(
                f"Crew execution time: "
                f"{self.state.execution_time:.2f} seconds"
            )

        except Exception as error:

            self.handle_error(error)

            raise

    # --------------------------------------------------
    # 5. Conditional Routing
    # --------------------------------------------------

    @router(save_review)
    def route_review(self) -> Literal[
        "critical_issues",
        "changes_required",
        "manual_review",
        "no_blockers"
    ]:

        print("\nEvaluating review results...")

        try:

            review = self.state.final_review

            if review is None:
                raise ValueError("Final review is missing.")

            if any(
                finding.severity == "critical"
                for finding in review.findings
            ):

                route = "critical_issues"

            elif (
                review.review_status == "changes_requested"
                or any(
                    finding.severity == "high"
                    for finding in review.findings
                )
            ):

                route = "changes_required"

            elif (
                review.review_status == "needs_human_review"
                or review.limitations
                or any(
                    finding.confidence == "needs_verification"
                    for finding in review.findings
                )
            ):

                route = "manual_review"

            elif (
                review.review_status
                == "no_blocking_findings"
            ):

                route = "no_blockers"

            else:

                route = "manual_review"

            self.state.review_route = route

            self.state.status = "routed"

            print(f"Selected route: {route}")

            return route

        except Exception as error:

            self.handle_error(error)

            raise

    # --------------------------------------------------
    # 6. Route Handlers
    # --------------------------------------------------

    @listen("critical_issues")
    def handle_critical_issues(self):

        print("\nCRITICAL ISSUES DETECTED")

        print("Escalation to human reviewer required.")

    @listen("changes_required")
    def handle_changes_required(self):

        print("\nCHANGES REQUIRED")

        print("Address identified issues before merging.")

    @listen("manual_review")
    def handle_manual_review(self):

        print("\nMANUAL REVIEW REQUIRED")

        print("Some findings require further investigation.")

    @listen("no_blockers")
    def handle_no_blockers(self):

        print("\nNO BLOCKING ISSUES DETECTED")

        print("Human approval is still required.")

    # --------------------------------------------------
    # 7. Select Execution Mode
    # --------------------------------------------------

    @router(
        or_(
            handle_critical_issues,
            handle_changes_required,
            handle_manual_review,
            handle_no_blockers
        )
    )
    def select_execution_mode(self) -> Literal[
        "local_mode",
        "github_mode"
    ]:

        if self.state.review_mode == "github":

            print("\nGitHub publishing mode selected.")

            return "github_mode"

        print("\nLocal review mode selected.")

        return "local_mode"

    # --------------------------------------------------
    # 8A. Local Human-in-the-Loop Approval
    # --------------------------------------------------

    @listen("local_mode")
    def request_human_approval(self):

        self.state.status = "awaiting_human_approval"

        try:

            review = self.state.final_review

            if review is None:
                raise ValueError("Final review is missing.")

            print("\n" + "=" * 60)

            print("HUMAN REVIEW REQUIRED")

            print("=" * 60)

            print(
                f"\nAI recommendation: "
                f"{review.review_status}"
            )

            print(
                f"Total findings: "
                f"{len(review.findings)}"
            )

            print(
                f"Review route: "
                f"{self.state.review_route}"
            )

            print("\nExecutive Summary:")

            print(review.executive_summary)

            print("\nFindings:")

            for index, finding in enumerate(
                review.findings,
                start=1
            ):

                print(f"\n{index}. {finding.title}")

                print(f"   File: {finding.file}")

                print(f"   Line: {finding.line_number}")

                print(f"   Severity: {finding.severity}")

                print(f"   Category: {finding.category}")

                print(f"   Confidence: {finding.confidence}")

                print(
                    f"   Description: "
                    f"{finding.description}"
                )

                print(f"   Evidence: {finding.evidence}")

                print(f"   Impact: {finding.impact}")

                print(
                    f"   Suggested fix: "
                    f"{finding.suggested_fix}"
                )

            self.write_report()

            print("\n" + "=" * 60)

            print("Do you accept the AI-generated review?")

            print("1. Accept review")

            print("2. Reject review")

            while True:

                decision = input(
                    "\nYour decision (1/2): "
                ).strip()

                if decision in ("1", "2"):
                    break

                print("Invalid option. Please try again.")

            self.state.human_decision = (
                "accepted"
                if decision == "1"
                else "rejected"
            )

            self.state.human_feedback = (
                input(
                    "Additional feedback (optional): "
                ).strip() or None
            )

            self.state.status = "human_review_completed"

        except Exception as error:

            self.handle_error(error)

            raise

    # --------------------------------------------------
    # 8B. Publish Review to GitHub
    # --------------------------------------------------

    @listen("github_mode")
    def publish_github_review(self):

        print("\nPublishing review to GitHub...")

        self.state.status = "publishing"

        try:

            if self.state.final_review is None:
                raise ValueError("Final review is missing.")

            if not self.state.reviewed_head_sha:
                raise ValueError(
                    "Reviewed commit SHA is missing."
                )

            self.validate_reviewed_pr()

            publisher = self.get_github_publisher()

            report = self.write_report()

            markdown = ReviewFormatter().format(
                review=self.state.final_review,
                metadata=report["metadata"]
            )

            markdown += (
                f"\n\n**Reviewed commit:** "
                f"`{self.state.reviewed_head_sha}`"
            )

            # Publish the summary report first.
            result = publisher.publish(
                markdown=markdown,
                reviewed_head_sha=self.state.reviewed_head_sha
            )

            self.state.github_comment_url = (
                result["html_url"]
            )

            print("GitHub summary published successfully.")

            print(
                f"Comment URL: "
                f"{self.state.github_comment_url}"
            )

            # Save the URL before attempting inline comments.
            self.write_report()

            publish_inline = (
                os.getenv(
                    "PUBLISH_INLINE_COMMENTS",
                    "false"
                ).lower() == "true"
            )

            if publish_inline:

                print("\nPublishing inline comments...")

                self.validate_reviewed_pr()

                self.state.inline_comment_results = (
                    publisher.publish_inline_comments(
                        review=self.state.final_review,
                        reviewed_head_sha=(
                            self.state.reviewed_head_sha
                        ),
                        dry_run=False
                    )
                )

                statistics = (
                    self.state.inline_comment_results
                    
                )

                print(
                    f"Published comments: "
                    f"{len(statistics.get('published', []))}"
                )

                print(
                    f"Skipped comments: "
                    f"{len(statistics.get('skipped', []))}"
                )

            else:

                print("Inline comment publishing disabled.")

            self.state.human_decision = "pending"

            self.state.status = "published"

            self.write_report()

            print("\nHuman review will take place on GitHub.")

        except Exception as error:

            self.handle_error(error)

            if self.state.final_review is not None:
                self.write_report()

            raise

    # --------------------------------------------------
    # 9. Finalize Review
    # --------------------------------------------------

    @listen(
        or_(
            request_human_approval,
            publish_github_review
        )
    )
    def finalize_review(self):

        print("\nFinalizing PR review...")

        try:

            if self.state.review_mode == "github":

                self.state.status = (
                    "awaiting_github_human_review"
                )

            else:

                self.state.status = "completed"

            final_output = self.write_report()

            print("\n" + "=" * 60)

            print("PR REVIEW EXECUTION COMPLETED")

            print("=" * 60)

            print(f"Mode: {self.state.review_mode}")

            print(f"Workflow status: {self.state.status}")

            print(f"Review route: {self.state.review_route}")

            print(
                f"Human decision: "
                f"{self.state.human_decision}"
            )

            print(
                f"Crew execution time: "
                f"{self.state.execution_time:.2f} seconds"
            )

            print(
                f"Total tokens: "
                f"{self.state.token_usage.get('total_tokens', 'N/A')}"
            )

            if self.state.github_comment_url:

                print(
                    f"GitHub review: "
                    f"{self.state.github_comment_url}"
                )

            print(f"JSON report: {JSON_OUTPUT_FILE}")

            print(f"Markdown report: {MARKDOWN_OUTPUT_FILE}")

            return final_output

        except Exception as error:

            self.handle_error(error)

            raise

    # --------------------------------------------------
    # Helper: Initialize GitHub Publisher
    # --------------------------------------------------

    def get_github_publisher(self):

        return GitHubReviewPublisher(
            token=os.environ["GITHUB_TOKEN"],
            repository=os.environ["GITHUB_REPOSITORY"],
            pr_number=int(
                os.environ["GITHUB_PR_NUMBER"]
            )
        )

    # --------------------------------------------------
    # Helper: Validate Reviewed PR Version
    # --------------------------------------------------

    def validate_reviewed_pr(self):

        publisher = self.get_github_publisher()

        pr = publisher.validate_pull_request(
            self.state.reviewed_head_sha
        )

        if (
            pr["base"]["sha"]
            != self.state.reviewed_base_sha
        ):
            raise ValueError(
                "PR base changed since the review started."
            )

        return pr

    # --------------------------------------------------
    # Helper: Validate Local Repository
    # --------------------------------------------------

    def validate_local_repository(self):

        if not REPOSITORY_DIR.is_dir():

            raise ValueError(
                f"Repository directory not found: "
                f"{REPOSITORY_DIR}"
            )

        result = subprocess.run(
            [
                "git",
                "-C",
                str(REPOSITORY_DIR),
                "rev-parse",
                "HEAD"
            ],
            capture_output=True,
            text=True,
            check=True
        )

        local_sha = result.stdout.strip()

        if local_sha != self.state.reviewed_head_sha:

            raise ValueError(
                "Local repository does not match "
                "the reviewed PR commit."
                f"\nLocal SHA: {local_sha}"
                f"\nPR SHA: {self.state.reviewed_head_sha}"
            )

        status = subprocess.run(
            [
                "git",
                "-C",
                str(REPOSITORY_DIR),
                "status",
                "--porcelain",
                "--untracked-files=all"
            ],
            capture_output=True,
            text=True,
            check=True
        )

        if status.stdout.strip():

            raise ValueError(
                "Local repository contains uncommitted "
                "or untracked changes."
            )

    # --------------------------------------------------
    # Helper: Generate and Save Reports
    # --------------------------------------------------

    def write_report(self):

        review = self.state.final_review

        if review is None:
            raise ValueError("Final review is missing.")

        metadata = {
            "status": self.state.status,

            "review_mode": self.state.review_mode,

            "repository": os.environ["GITHUB_REPOSITORY"],

            "pr_number": int(
                os.environ["GITHUB_PR_NUMBER"]
            ),

            "reviewed_head_sha": (
                self.state.reviewed_head_sha
            ),

            "reviewed_base_sha": (
                self.state.reviewed_base_sha
            ),

            "execution_time_seconds": round(
                self.state.execution_time,
                2
            ),

            "token_usage": self.state.token_usage,

            "review_route": self.state.review_route,

            "human_decision": self.state.human_decision,

            "human_feedback": self.state.human_feedback,

            "github_comment_url": (
                self.state.github_comment_url
            ),

            "inline_comment_results": (
                self.state.inline_comment_results
            ),

            "error": self.state.error
        }

        final_output = {
            "review": review.model_dump(
                mode="json"
            ),
            "metadata": metadata
        }

        OUTPUT_DIR.mkdir(
            parents=True,
            exist_ok=True
        )

        # Save JSON report.
        JSON_OUTPUT_FILE.write_text(
            json.dumps(
                final_output,
                indent=2,
                ensure_ascii=False
            ),
            encoding="utf-8"
        )

        # Save Markdown report.
        markdown = ReviewFormatter().format(
            review=review,
            metadata=metadata
        )

        MARKDOWN_OUTPUT_FILE.write_text(
            markdown,
            encoding="utf-8"
        )

        return final_output

    # --------------------------------------------------
    # Helper: Error Handling
    # --------------------------------------------------

    def handle_error(self, error: Exception):

        self.state.status = "failed"

        self.state.error = str(error)

        print(f"\nPR Review failed: {error}")
