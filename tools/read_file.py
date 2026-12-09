
from pathlib import Path
from crewai.tools import BaseTool
from pydantic import BaseModel, Field

REPOSITORY_ROOT = (
    Path(__file__).resolve().parent.parent / "repository"
).resolve()


class ReadFileInput(BaseModel):
    """Input schema for the Read File tool."""

    filename: str = Field(
        ...,
        description="Relative path of the source file to read."
    )


class ReadFileTool(BaseTool):

    name: str = "Read File"

    description: str = (
        "Read a source file from the permitted repository and "
        "return its contents with line numbers. Use this tool "
        "to inspect implementation details, verify findings, "
        "and gather additional source-code evidence."
    )

    args_schema: type[BaseModel] = ReadFileInput

    def _run(self, filename: str) -> str:

        try:
            file_path = (REPOSITORY_ROOT / filename).resolve()

            if not file_path.is_relative_to(REPOSITORY_ROOT):
                return "Error: Access outside the repository is forbidden."

            if not file_path.is_file():
                return f"Error: File '{filename}' not found."

            if file_path.suffix.lower() not in {
                ".ts", ".tsx", ".js", ".jsx", ".vue", ".java", ".py"
            }:
                return "Error: Unsupported file type."

            if file_path.stat().st_size > 100_000:
                return "Error: File exceeds the maximum supported size."

            content = file_path.read_text(encoding="utf-8")

            return "\n".join(
                f"{index}: {line}"
                for index, line in enumerate(
                    content.splitlines(), start=1
                )
            )

        except (OSError, UnicodeError, ValueError) as error:
            return f"Error reading file: {type(error).__name__}"
