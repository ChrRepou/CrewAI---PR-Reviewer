
import json

from crewai.tools import BaseTool
from pydantic import BaseModel
from tools.github_pr_client import github_get, GitHubError


class ListChangedFilesInput(BaseModel):
    """The pull request is configured in the environment."""


class ListChangedFilesTool(BaseTool):

    name: str = "List Changed Files"

    description: str = (
        "List files changed by the configured GitHub pull request. "
        "Return filenames, change status, additions and deletions. "
        "Use this tool to understand the scope of the pull request."
    )

    args_schema: type[BaseModel] = ListChangedFilesInput

    def _run(self) -> str:

        files = []

        try:

            for page in range(1, 6):

                raw, headers = github_get(
                    f"/files?per_page=100&page={page}",
                    limit=2_000_000
                )

                records = json.loads(raw)

                if not isinstance(records, list):
                    return "Error: Unexpected GitHub response."

                for item in records:

                    files.append({
                        key: item.get(key)
                        for key in (
                            "filename",
                            "status",
                            "additions",
                            "deletions",
                            "previous_filename"
                        )
                        if key in item
                    })

                if 'rel="next"' not in headers.get("Link", ""):

                    return json.dumps({
                        "files": files,
                        "truncated": False
                    }, indent=2)

            return json.dumps({
                "files": files,
                "truncated": True
            }, indent=2)

        except GitHubError as error:

            return f"Error: {error}"

        except (ValueError, AttributeError):

            return "Error: Invalid GitHub response."
