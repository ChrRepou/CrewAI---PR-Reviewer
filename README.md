# CrewAI PR Reviewer — presentation build

Derived from ChrRepou/CrewAI---PR-Reviewer on main. Four agents, JSONC tasks, repository tools, guardrails, stateful Flow and GitHub publishing. GPT-5.4-mini is configured for all four agents. The original uv.lock pins CrewAI 1.15.50.

## Windows quick start (PowerShell)

Extract this archive into a NEW folder. Do not overwrite your old project until tested.
Open a terminal in the extracted crewai-pr-review folder.

```powershell
uv sync --locked --python 3.13
Copy-Item .env.example .env
notepad .env
```

Enter OPENAI_API_KEY, your existing GitHub PAT and the number of an open PR in
ChrRepou/shopflow-demo. Leave REVIEW_MODE=local for the first test. Your PAT needs
read access for local review and pull request write permission for publishing.
Never commit .env.

```powershell
uv run --locked python prepare_repository.py
uv run --locked python main.py
```

The first command clones ShopFlow and checks out the exact PR head. If repository/
already exists, move the existing directory aside (do not delete work) before
rerunning prepare_repository.py. The flow refuses a dirty or mismatched checkout.
Review output is in output/pr_review.json and output/pr_review.md.
Local mode prompts you to accept/reject the report, not to merge a PR.

## GitHub publishing

After the local test succeeds, change REVIEW_MODE=github in .env and rerun
main.py to publish a summary to the selected open PR. Keep inline comments
disabled until tested. The workflow template in integration/ belongs in
ShopFlow, not this repository. Set its reviewer ref to the commit SHA of
the updated reviewer code and configure OPENAI_API_KEY as a ShopFlow Actions
secret. The built-in GITHUB_TOKEN handles publishing. Both repos were public
when inspected; private reviewer checkout needs a separate read-only token.
Use only trusted demo branches and never execute the reviewed source.

## Evidence guardrail

Matches contiguous source tokens, tolerating formatting, fences and numbered
Read File output. Corrects a nearby uniquely matched line and stores the actual
source excerpt. Unsupported/ambiguous findings are omitted and recorded in
limitations rather than crashing a demo. Final review remains subject to
human verification. This is not a language parser or a proof of correctness.
Keep the demo PR small. Do not merge deliberately flawed demo code.

## Tests

```powershell
uv run --locked python -m unittest discover -s tests -v
```

Validation in the preparation environment: Python compilation, existing lock
consistency and seven guardrail tests passed (with TaskOutput stubbed because
CrewAI dependencies could not be downloaded). A real OpenAI/GitHub end-to-end run
requires your credentials and network; it has not been executed here.
