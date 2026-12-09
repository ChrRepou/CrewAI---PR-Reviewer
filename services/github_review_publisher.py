
import hashlib
import os
import re
from typing import Any

import requests


class GitHubReviewPublisher:

    API_BASE_URL = "https://api.github.com"
    REVIEW_MARKER = "<!-- crewai-pr-review -->"
    INLINE_MARKER = "crewai-inline-review"

    def __init__(
        self,
        token: str,
        repository: str,
        pr_number: int
    ):
        if not token:
            raise ValueError("GitHub token is required.")

        if not re.fullmatch(
            r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+",
            repository
        ):
            raise ValueError(
                "Repository must use the owner/repository format."
            )

        if int(pr_number) <= 0:
            raise ValueError("Invalid pull request number.")

        self.token = token
        self.repository = repository
        self.pr_number = int(pr_number)

        self.repo_path = f"/repos/{self.repository}"
        self.pr_path = (
            f"{self.repo_path}/pulls/{self.pr_number}"
        )

        self.session = requests.Session()

        self.session.headers.update({
            "Authorization": f"Bearer {self.token}",
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
            "User-Agent": "CrewAI-PR-Reviewer"
        })

        self._comment_author_id = None

    # --------------------------------------------------
    # HTTP CLIENT
    # --------------------------------------------------

    def _request(
        self,
        method: str,
        endpoint: str,
        **kwargs
    ) -> Any:

        url = f"{self.API_BASE_URL}{endpoint}"

        try:
            response = self.session.request(
                method=method,
                url=url,
                timeout=30,
                **kwargs
            )

        except requests.RequestException as exc:
            raise RuntimeError(
                "GitHub API request failed."
            ) from exc

        if not response.ok:
            try:
                message = response.json().get(
                    "message",
                    "Unknown GitHub API error"
                )
            except ValueError:
                message = "Invalid GitHub API response."

            raise RuntimeError(
                f"GitHub API returned HTTP "
                f"{response.status_code}: {message}"
            )

        if response.status_code == 204:
            return None

        return response.json()

    def _get_paginated(
        self,
        endpoint: str
    ) -> list[dict]:

        results = []
        page = 1

        while True:
            items = self._request(
                "GET",
                endpoint,
                params={
                    "per_page": 100,
                    "page": page
                }
            )

            if not isinstance(items, list):
                raise RuntimeError(
                    "Expected a paginated GitHub response."
                )

            if not items:
                break

            results.extend(items)

            if len(items) < 100:
                break

            page += 1

        return results

    # --------------------------------------------------
    # AUTHENTICATION
    # --------------------------------------------------

    def get_authenticated_user(self) -> dict:

        return self._request(
            "GET",
            "/user"
        )

    def get_comment_author_id(self) -> int:

        if self._comment_author_id is not None:
            return self._comment_author_id

        # GitHub Actions environment
        if os.getenv("GITHUB_ACTIONS") == "true":

            bot = self._request(
                "GET",
                "/users/github-actions%5Bbot%5D"
            )

            self._comment_author_id = bot["id"]

        # Local execution using a PAT
        else:

            user = self.get_authenticated_user()

            self._comment_author_id = user["id"]

        return self._comment_author_id

    # --------------------------------------------------
    # PULL REQUEST VALIDATION
    # --------------------------------------------------

    def get_pull_request(self) -> dict:

        return self._request(
            "GET",
            self.pr_path
        )

    def get_head_sha(self) -> str:

        pull_request = self.get_pull_request()

        return pull_request["head"]["sha"]

    def validate_pull_request(
        self,
        reviewed_head_sha: str | None = None
    ) -> dict:

        pull_request = self.get_pull_request()

        if pull_request["state"] != "open":
            raise RuntimeError(
                f"Pull request #{self.pr_number} is not open."
            )

        current_head_sha = pull_request["head"]["sha"]

        if (
            reviewed_head_sha
            and current_head_sha != reviewed_head_sha
        ):
            raise RuntimeError(
                "The pull request changed during the review. "
                "Publishing was cancelled to avoid posting "
                "outdated findings."
            )

        return pull_request

    # --------------------------------------------------
    # CHANGED FILES
    # --------------------------------------------------

    def get_changed_files(self) -> list[dict]:

        return self._get_paginated(
            f"{self.pr_path}/files"
        )

    @staticmethod
    def extract_added_lines(patch: str) -> set[int]:

        added_lines = set()
        new_line_number = None

        if not patch:
            return added_lines

        for line in patch.splitlines():

            if line.startswith("@@"):

                match = re.match(
                    r"^@@ -\d+(?:,\d+)? "
                    r"\+(\d+)(?:,\d+)? @@",
                    line
                )

                new_line_number = (
                    int(match.group(1))
                    if match
                    else None
                )

                continue

            if new_line_number is None:
                continue

            if line.startswith("+"):

                added_lines.add(new_line_number)
                new_line_number += 1

            elif line.startswith("-"):

                # Deleted lines do not exist in the new file.
                continue

            elif line.startswith(" "):

                # Unchanged context line.
                new_line_number += 1

        return added_lines

    def get_valid_comment_locations(
        self
    ) -> dict[str, set[int]]:

        locations = {}

        for changed_file in self.get_changed_files():

            if changed_file.get("status") == "removed":
                continue

            filename = changed_file["filename"]

            patch = changed_file.get("patch") or ""

            locations[filename] = (
                self.extract_added_lines(patch)
            )

        return locations

    # --------------------------------------------------
    # SUMMARY COMMENT MANAGEMENT
    # --------------------------------------------------

    def get_existing_comments(self) -> list[dict]:

        return self._get_paginated(
            f"{self.repo_path}/issues/"
            f"{self.pr_number}/comments"
        )

    def find_existing_review(self) -> dict | None:

        user_id = self.get_comment_author_id()

        for comment in self.get_existing_comments():

            body = comment.get("body") or ""

            author_id = (
                comment.get("user") or {}
            ).get("id")

            if (
                self.REVIEW_MARKER in body
                and author_id == user_id
            ):
                return comment

        return None

    def create_comment(self, body: str) -> dict:

        return self._request(
            "POST",
            f"{self.repo_path}/issues/"
            f"{self.pr_number}/comments",
            json={
                "body": body
            }
        )

    def update_comment(
        self,
        comment_id: int,
        body: str
    ) -> dict:

        return self._request(
            "PATCH",
            f"{self.repo_path}/issues/"
            f"comments/{comment_id}",
            json={
                "body": body
            }
        )

    # --------------------------------------------------
    # PUBLISH REVIEW SUMMARY
    # --------------------------------------------------

    def publish(
        self,
        markdown: str,
        reviewed_head_sha: str | None = None
    ) -> dict:

        pull_request = self.validate_pull_request(
            reviewed_head_sha
        )

        reviewed_head_sha = (
            reviewed_head_sha
            or pull_request["head"]["sha"]
        )

        if not markdown or not markdown.strip():
            raise ValueError(
                "Cannot publish an empty review."
            )

        if self.REVIEW_MARKER not in markdown:

            markdown = (
                f"{self.REVIEW_MARKER}\n\n"
                f"{markdown}"
            )

        existing_review = self.find_existing_review()

        # Validate again immediately before publishing.
        self.validate_pull_request(reviewed_head_sha)

        if existing_review:

            print(
                "Updating existing CrewAI review..."
            )

            comment = self.update_comment(
                existing_review["id"],
                markdown
            )

        else:

            print(
                "Creating new CrewAI review..."
            )

            comment = self.create_comment(
                markdown
            )

        print(
            "Review successfully published:\n"
            f"{comment.get('html_url', '')}"
        )

        return comment

    # --------------------------------------------------
    # INLINE REVIEW COMMENTS
    # --------------------------------------------------

    def get_existing_inline_comments(
        self
    ) -> list[dict]:

        return self._get_paginated(
            f"{self.pr_path}/comments"
        )

    @staticmethod
    def _normalize_model(value: Any) -> dict:

        if isinstance(value, dict):
            return value

        if hasattr(value, "model_dump"):
            return value.model_dump(mode="json")

        raise TypeError(
            "Expected a dictionary or Pydantic model."
        )

    def _create_fingerprint(
        self,
        finding: dict
    ) -> str:

        identifier = "|".join([
            str(finding.get("file", "")),
            str(finding.get("line_number", "")),
            str(finding.get("category", "")),
            str(finding.get("title", "")).strip().lower()
        ])

        return hashlib.sha256(
            identifier.encode("utf-8")
        ).hexdigest()[:20]

    def _build_inline_body(
        self,
        finding: dict,
        fingerprint: str
    ) -> str:

        severity = str(
            finding.get("severity", "unknown")
        ).lower()

        severity_icons = {
            "critical": "🔴",
            "high": "🟠",
            "medium": "🟡",
            "low": "🔵"
        }

        icon = severity_icons.get(
            severity,
            "⚪"
        )

        category = str(
            finding.get("category", "general")
        ).replace("_", " ").title()

        title = finding.get(
            "title",
            "Review finding"
        )

        description = finding.get(
            "description",
            ""
        )

        impact = finding.get(
            "impact",
            ""
        )

        suggested_fix = finding.get(
            "suggested_fix",
            ""
        )

        confidence = finding.get(
            "confidence",
            "unknown"
        )

        return (
            f"<!-- {self.INLINE_MARKER}:{fingerprint} -->\n\n"
            f"### {icon} {title}\n\n"
            f"**Severity:** {severity.upper()}\n\n"
            f"**Category:** {category}\n\n"
            f"**Confidence:** {confidence}\n\n"
            f"**Description**\n\n"
            f"{description}\n\n"
            f"**Impact**\n\n"
            f"{impact}\n\n"
            f"**Suggested fix**\n\n"
            f"{suggested_fix}\n\n"
            f"---\n"
            f"*Generated by CrewAI PR Reviewer. "
            f"Human verification is required.*"
        )

    def create_inline_comment(
        self,
        body: str,
        path: str,
        line: int,
        commit_id: str
    ) -> dict:

        return self._request(
            "POST",
            f"{self.pr_path}/comments",
            json={
                "body": body,
                "commit_id": commit_id,
                "path": path,
                "line": line,
                "side": "RIGHT"
            }
        )

    def publish_inline_comments(
        self,
        review: Any,
        reviewed_head_sha: str,
        dry_run: bool = True
    ) -> dict:

        if not reviewed_head_sha:
            raise ValueError(
                "A reviewed commit SHA is required "
                "for inline comments."
            )

        review = self._normalize_model(review)

        # Support both the review model and saved JSON report.
        if "review" in review:
            review = self._normalize_model(
                review["review"]
            )

        findings = review.get("findings", [])

        self.validate_pull_request(
            reviewed_head_sha
        )

        valid_locations = (
            self.get_valid_comment_locations()
        )

        user_id = self.get_comment_author_id()

        existing_comments = (
            self.get_existing_inline_comments()
        )

        existing_bodies = [
            comment.get("body") or ""
            for comment in existing_comments
            if (
                (comment.get("user") or {}).get("id")
                == user_id
                and comment.get("commit_id")
                == reviewed_head_sha
            )
        ]

        results = {
            "dry_run": dry_run,
            "published": [],
            "would_publish": [],
            "skipped": [],
            "errors": []
        }

        for raw_finding in findings:

            finding = self._normalize_model(
                raw_finding
            )

            path = finding.get("file")
            line = finding.get("line_number")

            finding_info = {
                "file": path,
                "line_number": line,
                "title": finding.get("title")
            }

            # Only publish confirmed findings.
            if finding.get("confidence") != "confirmed":

                results["skipped"].append({
                    **finding_info,
                    "reason": "Finding requires verification."
                })

                continue

            # Validate the affected file and line.
            if (
                not path
                or type(line) is not int
                or line <= 0
                or path not in valid_locations
                or line not in valid_locations[path]
            ):

                results["skipped"].append({
                    **finding_info,
                    "reason": (
                        "Finding is not on an added PR line."
                    )
                })

                continue

            fingerprint = (
                self._create_fingerprint(finding)
            )

            marker = (
                f"<!-- {self.INLINE_MARKER}:"
                f"{fingerprint} -->"
            )

            # Prevent duplicate comments.
            if any(
                marker in body
                for body in existing_bodies
            ):

                results["skipped"].append({
                    **finding_info,
                    "reason": "Duplicate inline comment."
                })

                continue

            body = self._build_inline_body(
                finding,
                fingerprint
            )

            # Preview without publishing.
            if dry_run:

                results["would_publish"].append({
                    **finding_info,
                    "body": body
                })

                existing_bodies.append(body)

                continue

            # Stop if the reviewed commit is outdated.
            self.validate_pull_request(
                reviewed_head_sha
            )

            try:

                comment = self.create_inline_comment(
                    body=body,
                    path=path,
                    line=line,
                    commit_id=reviewed_head_sha
                )

                existing_bodies.append(body)

                results["published"].append({
                    **finding_info,
                    "comment_id": comment["id"],
                    "url": comment.get("html_url")
                })

            except RuntimeError as exc:

                results["errors"].append({
                    **finding_info,
                    "error": str(exc)
                })

        print(
            "\nInline review results:"
        )

        print(
            f"  Published: {len(results['published'])}"
        )

        print(
            f"  Would publish: {len(results['would_publish'])}"
        )

        print(
            f"  Skipped: {len(results['skipped'])}"
        )

        print(
            f"  Errors: {len(results['errors'])}"
        )

        return results
