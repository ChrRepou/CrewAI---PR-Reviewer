from pathlib import Path

from dotenv import load_dotenv

from flows.pr_review_flow import PRReviewFlow


PROJECT_ROOT = Path(__file__).resolve().parent


def main():

    load_dotenv(
        PROJECT_ROOT / ".env",
        override=False
    )

    flow = PRReviewFlow()

    try:

        # Plot only when explicitly requested (avoid CI browser launch).
        import os
        if os.getenv("PLOT_FLOW", "false").lower() == "true":
            flow.plot(str(PROJECT_ROOT / "pr_review_flow"))

        result = flow.kickoff()

        print(
            "\nWorkflow status:",
            flow.state.status
        )

        if flow.state.status not in {"completed", "awaiting_github_human_review"}:
            raise RuntimeError(
                flow.state.error or "Review failed."
            )

        return result

    except Exception as error:

        print(
            "\nWorkflow status:",
            flow.state.status
        )

        print("Error:", error)

        raise


if __name__ == "__main__":
    main()
