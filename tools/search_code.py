
from pathlib import Path
import os
from crewai.tools import BaseTool
from pydantic import BaseModel, Field

REPOSITORY_ROOT = (
    Path(__file__).resolve().parent.parent / "repository"
).resolve()

SUPPORTED_EXTENSIONS = {
    ".ts", ".tsx", ".js", ".jsx", ".vue", ".java", ".py"
}

EXCLUDED_DIRECTORIES = {
    "node_modules", "dist", "build", "vendor", "__pycache__"
}


class SearchCodeInput(BaseModel):

    query: str = Field(
        ...,
        min_length=1,
        max_length=200,
        description="Literal text, function or class name to find."
    )


class SearchCodeTool(BaseTool):

    name: str = "Search Code"

    description: str = (
        "Search repository source files for literal, case-sensitive "
        "text. Return relative file paths, line numbers and matching "
        "source lines. Use this tool to locate function definitions, "
        "class implementations and code references."
    )

    args_schema: type[BaseModel] = SearchCodeInput

    def _run(self, query: str) -> str:

        if not query.strip() or len(query) > 200 or "\n" in query:
            return "Error: Invalid search query."

        if not REPOSITORY_ROOT.is_dir():
            return "Error: Repository directory does not exist."

        matches = []
        scanned = 0
        skipped = 0

        for directory, dirs, names in os.walk(
            REPOSITORY_ROOT, followlinks=False
        ):
            dirs[:] = sorted(
                d for d in dirs
                if not d.startswith(".")
                and d not in EXCLUDED_DIRECTORIES
                and not (Path(directory) / d).is_symlink()
            )

            for name in sorted(names):

                path = Path(directory) / name

                if (
                    name.startswith(".")
                    or path.is_symlink()
                    or path.suffix.lower() not in SUPPORTED_EXTENSIONS
                    or not path.is_file()
                    or not path.resolve().is_relative_to(REPOSITORY_ROOT)
                ):
                    continue

                if scanned >= 500:
                    return "\n".join(
                        matches + ["[Search capped at 500 files.]"]
                    )

                scanned += 1

                try:
                    with path.open("rb") as file:
                        data = file.read(100_001)

                    if len(data) > 100_000:
                        skipped += 1
                        continue

                    lines = data.decode("utf-8").splitlines()

                except (OSError, UnicodeError):
                    skipped += 1
                    continue

                for number, line in enumerate(lines, start=1):

                    if query in line:

                        relative_path = path.relative_to(
                            REPOSITORY_ROOT
                        ).as_posix()

                        matches.append(
                            f"{relative_path}:{number}: {line[:500]}"
                        )

                        if len(matches) >= 50:
                            return "\n".join(
                                matches + ["[Search capped at 50 matches.]"]
                            )

        result = "\n".join(matches) or "No matches found."

        if skipped:
            result += f"\n[Skipped {skipped} oversized or unreadable files.]"

        return result
