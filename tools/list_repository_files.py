
from pathlib import Path
import os
from crewai.tools import BaseTool
from pydantic import BaseModel

REPOSITORY_ROOT = (
    Path(__file__).resolve().parent.parent / "repository"
).resolve()

SUPPORTED_EXTENSIONS = {
    ".ts", ".tsx", ".js", ".jsx", ".vue", ".java", ".py"
}

EXCLUDED_DIRECTORIES = {
    "node_modules", "dist", "build", "vendor", "__pycache__"
}


class ListRepositoryFilesInput(BaseModel):
    """No arguments required."""


class ListRepositoryFilesTool(BaseTool):

    name: str = "List Repository Files"

    description: str = (
        "List relative source file paths in the local repository. "
        "Use this tool to discover the repository structure and "
        "locate relevant files before using the Read File tool."
    )

    args_schema: type[BaseModel] = ListRepositoryFilesInput

    def _run(self) -> str:

        if not REPOSITORY_ROOT.is_dir():
            return "Error: Repository directory does not exist."

        files = []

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

                files.append(
                    path.relative_to(REPOSITORY_ROOT).as_posix()
                )

                if len(files) >= 500:
                    return "\n".join(files) + "\n[Listing capped at 500 files.]"

        return "\n".join(files) or "No supported source files found."
