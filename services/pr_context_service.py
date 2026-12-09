
import json

from tools.get_pr_diff import GetPRDiffTool
from tools.list_changed_files import ListChangedFilesTool


class PRContextService:

    def collect(self) -> dict:

        print("Collecting pull request context...")

        pr_diff = GetPRDiffTool().run()

        if not pr_diff or pr_diff.startswith("Error:"):
            raise RuntimeError(
                f"Failed to retrieve PR diff: {pr_diff}"
            )

        if not pr_diff.startswith("diff --git"):
            raise RuntimeError(
                "No supported Git diff was returned."
            )

        changed_files_raw = ListChangedFilesTool().run()

        if changed_files_raw.startswith("Error:"):
            raise RuntimeError(
                f"Failed to retrieve changed files: {changed_files_raw}"
            )

        try:
            changed_files = json.loads(changed_files_raw)

        except json.JSONDecodeError as error:
            raise RuntimeError(
                "Invalid changed files response."
            ) from error

        if (
            not isinstance(changed_files, dict)
            or not isinstance(changed_files.get("files"), list)
            or changed_files.get("truncated") is not False
        ):
            raise RuntimeError(
                "Incomplete or invalid changed files response."
            )

        print(
            f"Collected {len(changed_files['files'])} changed files."
        )

        print(f"PR diff size: {len(pr_diff)} characters.")

        return {
            "pr_diff": pr_diff,
            "changed_files": json.dumps(
                changed_files["files"],
                indent=2
            )
        }
