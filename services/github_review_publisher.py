import re
import requests

from hashlib import sha256
from html import escape

from models.final_pr_review import FinalPRReview


class GitHubReviewPublisher:

    BASE_URL = "https://api.github.com"

    COMMENT_MARKER = "<!-- crewai-pr-review -->"

    SEVERITY_ICONS = {
        "critical": "🔴",
        "high": "🟠",
        "medium": "🟡",
        "low": "🟢"
    }

    # --------------------------------------------------
    # Initialization
    # --------------------------------------------------

    def __init__(
        self,
        token: str,
        repository: str,
        pr_number: int
    ):

        if not token:
            raise ValueError("GitHub token is missing.")

        if not re.fullmatch(
            r"[\w.-]+/[\w.-]+",
            repository
        ):
            raise ValueError("Invalid GitHub repository.")

        if pr_number < 1:
            raise ValueError("Invalid pull request number.")

        self.repository = repository
        self.pr_number = pr_number

        self.session = requests.Session()

        self.session.headers.update({
            "Authorization": f"Bearer {token}",
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28"
        })

    # --------------------------------------------------
    # HTTP Request
    # --------------------------------------------------

    def _request(self, method, path, **kwargs):

        try:
            response = self.session.request(
                method=method,
                url=f"{self.BASE_URL}{path}",
                timeout=30,
                allow_redirects=False,
                **kwargs
            )

        except requests.RequestException as error:
            raise RuntimeError(
                "Failed to communicate with GitHub."
            ) from error

        if not 200 <= response.status_code < 300:

            error_messages = {
                401: "Invalid or expired GitHub token.",
                403: "Insufficient permissions or rate limit exceeded.",
                404: "Repository or pull request not found.",
                422: "GitHub rejected the request parameters."
            }

            message = error_messages.get(
                response.status_code,
                "Unexpected GitHub API error."
            )

            raise RuntimeError(
                f"GitHub API HTTP "
                f"{response.status_code}: {message}"
            )

        return response.json()

    # --------------------------------------------------
    # Pagination Helper
    # --------------------------------------------------

    def _get_paginated(
        self,
        path: str,
        max_results: int | None = None
    ):

        results = []
        page = 1

        while True:

            response = self._request(
                "GET",
                path,
                params={
                    "per_page": 100,
                    "page": page
                }
            )

            results.extend(response)

            if max_results is not None:
                if len(results) >= max_results:
                    return results[:max_results]

            if len(response) < 100:
                break

            page += 1

        return results

    # --------------------------------------------------
    # Pull Request Information
    # --------------------------------------------------

    def get_pull_request(self):

        return self._request(
            "GET",
            f"/repos/{self.repository}"
            f"/pulls/{self.pr_number}"
        )

    def get_head_sha(self) -> str:

        pull_request = self.get_pull_request()

        return pull_request["head"]["sha"]

    def validate_pull_request(
        self,
        reviewed_head_sha: str | None = None
    ):

        pull_request = self.get_pull_request()

        if pull_request["state"] != "open":
            raise ValueError("Pull request is not open.")

        current_sha = pull_request["head"]["sha"]

        if (
            reviewed_head_sha is not None
            and current_sha != reviewed_head_sha
        ):
            raise ValueError(
                "The pull request has changed since "
                "the review was generated."
            )

        return pull_request

    # --------------------------------------------------
    # Authentication
    # --------------------------------------------------

    def get_authenticated_user(self):

        return self._request(
            "GET",
            "/user"
        )

    # --------------------------------------------------
    # Changed Files
    # --------------------------------------------------

    def get_changed_files(self):

        return self._get_paginated(
            f"/repos/{self.repository}"
            f"/pulls/{self.pr_number}/files",
            max_results=3000
        )

    # --------------------------------------------------
    # Extract Added Lines From GitHub Diff
    # --------------------------------------------------

    @staticmethod
    def extract_added_lines(patch: str) -> set[int]:

        added_lines = set()

        current_line = None

        for line in patch.splitlines():

            if line.startswith("@@"):

                match = re.match(
                    r"^@@ -\d+(?:,\d+)? "
                    r"\+(\d+)(?:,\d+)? @@",
                    line
                )

                current_line = (
                    int(match.group(1))
                    if match
                    else None
                )

                continue

            if current_line is None:
                continue

            if line.startswith("+"):

                added_lines.add(current_line)

                current_line += 1

            elif line.startswith("-"):

                continue

            elif line.startswith(" "):

                current_line += 1

        return added_lines

    # --------------------------------------------------
    # Generate Valid Inline Comment Locations
    # --------------------------------------------------

    def get_valid_comment_locations(self):

        changed_files = self.get_changed_files()

        return {
            file["filename"]: self.extract_added_lines(
                file.get("patch") or ""
            )
            for file in changed_files
        }

    # --------------------------------------------------
    # Retrieve Existing Summary Comments
    # --------------------------------------------------

    def get_existing_comments(self):

        return self._get_paginated(
            f"/repos/{self.repository}"
            f"/issues/{self.pr_number}/comments"
        )

    # --------------------------------------------------
    # Find Existing CrewAI Summary
    # --------------------------------------------------

    def find_existing_review(self):

        user_id = self.get_authenticated_user()["id"]

        comments = self.get_existing_comments()

        for comment in comments:

            body = comment.get("body") or ""

            author = comment.get("user") or {}

            if (
                body.startswith(self.COMMENT_MARKER)
                and author.get("id") == user_id
            ):
                return comment

        return None

    # --------------------------------------------------
    # Create Summary Comment
    # --------------------------------------------------

    def create_comment(self, markdown: str):

        return self._request(
            "POST",
            f"/repos/{self.repository}"
            f"/issues/{self.pr_number}/comments",
            json={
                "body": markdown
            }
        )

    # --------------------------------------------------
    # Update Summary Comment
    # --------------------------------------------------

    def update_comment(
        self,
        comment_id: int,
        markdown: str
    ):

        return self._request(
            "PATCH",
            f"/repos/{self.repository}"
            f"/issues/comments/{comment_id}",
            json={
                "body": markdown
            }
        )

    # --------------------------------------------------
    # Publish Summary Report
    # --------------------------------------------------

    def publish(
        self,
        markdown: str,
        reviewed_head_sha: str | None = None
    ):

        if not markdown.strip():
            raise ValueError("Review report is empty.")

        if not markdown.startswith(self.COMMENT_MARKER):

            markdown = (
                f"{self.COMMENT_MARKER}\n\n"
                f"{markdown}"
            )

        if len(markdown) > 60000:
            raise ValueError("Review report is too large.")

        self.validate_pull_request(reviewed_head_sha)

        existing_review = self.find_existing_review()

        self.validate_pull_request(reviewed_head_sha)

        if existing_review:

            print("Updating existing CrewAI review...")

            result = self.update_comment(
                comment_id=existing_review["id"],
                markdown=markdown
            )

            action = "updated"

        else:

            print("Creating CrewAI review comment...")

            result = self.create_comment(markdown)

            action = "created"

        return {
            "action": action,
            "comment_id": result["id"],
            "comment_url": result["html_url"]
        }

    # --------------------------------------------------
    # Text Formatting Helpers
    # --------------------------------------------------

    @staticmethod
    def enum_value(value):

        return str(
            getattr(value, "value", value)
        )

    @staticmethod
    def safe(value):

        return (
            escape(str(value))
            .replace("@", "&#64;")
            .replace("`", "&#96;")
            .replace("[", "&#91;")
            .replace("]", "&#93;")
        )

    # --------------------------------------------------
    # Format Inline Review Comment
    # --------------------------------------------------

    def format_inline_comment(self, finding):

        severity = self.enum_value(finding.severity)

        category = self.enum_value(finding.category)

        confidence = self.enum_value(finding.confidence)

        icon = self.SEVERITY_ICONS.get(
            severity,
            "⚪"
        )

        return "\n".join([
            f"### {icon} {self.safe(finding.title)}",
            "",
            f"**Severity:** {self.safe(severity.upper())}",
            "",
            f"**Category:** {self.safe(category)}",
            "",
            f"**Confidence:** {self.safe(confidence)}",
            "",
            "#### Description",
            "",
            self.safe(finding.description),
            "",
            "#### Evidence",
            "",
            f"<pre>{self.safe(finding.evidence)}</pre>",
            "",
            "#### Impact",
            "",
            self.safe(finding.impact),
            "",
            "#### Suggested Fix",
            "",
            self.safe(finding.suggested_fix),
            "",
            "---",
            "*Generated by CrewAI PR Review. "
            "Human verification is required.*"
        ])

    # --------------------------------------------------
    # Retrieve Existing Inline Comments
    # --------------------------------------------------

    def get_existing_inline_comments(self):

        return self._get_paginated(
            f"/repos/{self.repository}"
            f"/pulls/{self.pr_number}/comments"
        )

    # --------------------------------------------------
    # Generate Unique Finding Fingerprint
    # --------------------------------------------------

    @staticmethod
    def generate_fingerprint(
        commit_id: str,
        finding
    ) -> str:

        value = (
            f"{commit_id}:"
            f"{finding.file}:"
            f"{finding.line_number}:"
            f"{finding.title}"
        )

        return sha256(
            value.encode("utf-8")
        ).hexdigest()[:20]

    # --------------------------------------------------
    # Publish Inline Comments
    # --------------------------------------------------

    def publish_inline_comments(
        self,
        review: FinalPRReview,
        reviewed_head_sha: str,
        dry_run: bool = True
    ):

        if not reviewed_head_sha:
            raise ValueError("Reviewed commit SHA is missing.")

        pull_request = self.validate_pull_request(
            reviewed_head_sha
        )

        commit_id = pull_request["head"]["sha"]

        valid_lines = self.get_valid_comment_locations()

        user_id = self.get_authenticated_user()["id"]

        existing_comments = (
            self.get_existing_inline_comments()
        )

        existing_markers = {
            (comment.get("body") or "").split("\n", 1)[0]
            for comment in existing_comments
            if (comment.get("user") or {}).get("id") == user_id
        }

        published = []
        skipped = []
        planned = []

        for finding in review.findings:

            confidence = self.enum_value(
                finding.confidence
            )

            # Only confirmed findings become inline comments.

            if confidence != "confirmed":

                skipped.append({
                    "title": finding.title,
                    "reason": "Finding requires verification"
                })

                continue

            # Validate file and line number against the diff.

            if finding.line_number not in valid_lines.get(
                finding.file,
                set()
            ):

                skipped.append({
                    "title": finding.title,
                    "reason": "Line is not an added PR line"
                })

                continue

            # Generate a unique identifier.

            fingerprint = self.generate_fingerprint(
                commit_id,
                finding
            )

            marker = (
                f"<!-- crewai-inline:{fingerprint} -->"
            )

            # Prevent duplicate comments.

            if marker in existing_markers:

                skipped.append({
                    "title": finding.title,
                    "reason": "Comment already exists"
                })

                continue

            body = (
                f"{marker}\n\n"
                f"{self.format_inline_comment(finding)}"
            )

            payload = {
                "body": body,
                "commit_id": commit_id,
                "path": finding.file,
                "line": finding.line_number,
                "side": "RIGHT"
            }

            # Dry run: prepare the comment without publishing.

            if dry_run:

                planned.append(payload)

                existing_markers.add(marker)

                continue

            # Revalidate the PR immediately before writing.

            self.validate_pull_request(
                reviewed_head_sha
            )

            result = self._request(
                "POST",
                f"/repos/{self.repository}"
                f"/pulls/{self.pr_number}/comments",
                json=payload
            )

            existing_markers.add(marker)

            published.append({
                "title": finding.title,
                "file": finding.file,
                "line": finding.line_number,
                "comment_id": result["id"],
                "url": result["html_url"]
            })

            print(
                f"Published: {finding.file}:"
                f"{finding.line_number}"
            )

        return {
            "published": published,
            "skipped": skipped,
            "planned": planned,
            "statistics": {
                "published": len(published),
                "skipped": len(skipped),
                "planned": len(planned)
            }
        }
