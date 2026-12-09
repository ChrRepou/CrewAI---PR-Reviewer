
import os
import re

from pathlib import Path
from dotenv import load_dotenv
from urllib.request import (
    Request,
    build_opener,
    HTTPRedirectHandler
)
from urllib.error import HTTPError, URLError

load_dotenv(
    Path(__file__).resolve().parent.parent / ".env"
)


class GitHubError(Exception):
    pass


class NoRedirect(HTTPRedirectHandler):

    def redirect_request(
        self, req, fp, code, msg, headers, newurl
    ):
        return None


def get_pr_path() -> str:

    repository = os.getenv("GITHUB_REPOSITORY", "")
    pr_number = os.getenv("GITHUB_PR_NUMBER", "")

    if (
        not re.fullmatch(
            r"[A-Za-z0-9_-]+/[A-Za-z0-9_.-]+",
            repository
        )
        or any(
            part in {".", ".."}
            for part in repository.split("/")
        )
        or not re.fullmatch(r"[1-9][0-9]{0,9}", pr_number)
    ):
        raise GitHubError(
            "Configure GITHUB_REPOSITORY and "
            "GITHUB_PR_NUMBER in your .env file."
        )

    return f"/repos/{repository}/pulls/{pr_number}"


def github_get(
    suffix="",
    accept="application/vnd.github+json",
    limit=500_000
):

    path = get_pr_path()

    headers = {
        "Accept": accept,
        "User-Agent": "PR-Crew-Demo"
    }

    token = os.getenv("GITHUB_TOKEN")

    if token:
        headers["Authorization"] = f"Bearer {token}"

    request = Request(
        "https://api.github.com" + path + suffix,
        headers=headers,
        method="GET"
    )

    try:

        opener = build_opener(NoRedirect())

        with opener.open(request, timeout=30) as response:

            content = response.read(limit + 1)

            if len(content) > limit:
                raise GitHubError(
                    "Response exceeds the maximum supported size."
                )

            return content.decode("utf-8"), response.headers

    except HTTPError as error:

        raise GitHubError(
            f"GitHub returned HTTP {error.code}. "
            "Check PR access, quota and credentials."
        ) from None

    except (URLError, TimeoutError, UnicodeError, OSError):

        raise GitHubError(
            "GitHub request failed or timed out."
        ) from None
