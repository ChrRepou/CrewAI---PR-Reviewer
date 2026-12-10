# CrewAI PR Reviewer

A four-agent pull request reviewer built with CrewAI 1.15.50 and GPT-5.4 mini. It inspects a GitHub PR, validates findings against the checked-out source, and produces JSON and Markdown reports. Human reviewers always make the final merge decision.

## Local setup (Windows PowerShell)

### 1. Install prerequisites

Install [Git for Windows](https://git-scm.com/download/win) if needed. Check:

```powershell
git --version
```

Install [uv](https://docs.astral.sh/uv/getting-started/installation/) if needed:

```powershell
powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"
```

Refresh PATH in your current PowerShell session after installation:

```powershell
$env:Path = [System.Environment]::GetEnvironmentVariable("Path", "Machine") + ";" + [System.Environment]::GetEnvironmentVariable("Path", "User")
uv --version
```

If uv is still not recognized, close and reopen PowerShell (or restart the IDE). Install Python using uv:

```powershell
uv python install 3.13
```

### 2. Clone the working project

```powershell
git clone --branch feature/demo-ready https://github.com/ChrRepou/CrewAI---PR-Reviewer.git
cd CrewAI---PR-Reviewer
```

If you already cloned the project, save or commit any local changes first, then run `git fetch origin`, `git switch feature/demo-ready` and `git pull --ff-only` instead. If the local branch does not exist, use `git switch --track origin/feature/demo-ready`.

### 3. Install the locked dependencies

```powershell
uv sync --locked --python 3.13
uv run --locked python --version
uv run --locked python -c "import crewai; print(crewai.__version__)"
```

The lockfile pins CrewAI 1.15.50. Do not regenerate it or upgrade dependencies immediately before the demo. No manual virtual environment activation is needed when using uv run.

### 4. Configure credentials

Create an [OpenAI API key](https://platform.openai.com/api-keys) in a project with available API credit and access to GPT-5.4 mini.

Create a [fine-grained GitHub personal access token](https://github.com/settings/personal-access-tokens/new) scoped to `ChrRepou/shopflow-demo`. Use Contents: read, Pull requests: read (read/write if publishing comments), and Metadata: read.

Create the local environment file if it does not already exist:

```powershell
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
notepad .env
```

Fill in:

```dotenv
OPENAI_API_KEY=your_openai_api_key
GITHUB_TOKEN=your_github_pat
GITHUB_REPOSITORY=ChrRepou/shopflow-demo
GITHUB_PR_NUMBER=4
REVIEW_MODE=local
PUBLISH_INLINE_COMMENTS=false
PLOT_FLOW=false
```

PR #4 is the demo example; substitute another **open** PR number if needed. Do not put real keys in source files, screenshots or commits. Keep .env private. Existing shell environment variables take precedence over .env; remove stale values from the current session if necessary.

### 5. Prepare the repository being reviewed

From the CrewAI project directory:

```powershell
uv run --locked python prepare_repository.py
git -C repository rev-parse HEAD
git -C repository status --short
```

This clones ShopFlow into repository/ and checks out the exact PR head in detached HEAD mode. No ShopFlow code is executed. A clean checkout is required.

If repository/ already exists, keep it if it matches the selected PR and is clean. Otherwise safely move it outside the project before rerunning the preparation script:

```powershell
Move-Item repository ("../shopflow-backup-" + (Get-Date -Format yyyyMMddHHmmss))
uv run --locked python prepare_repository.py
```

Never delete or reset a checkout containing work you need. Repeat this step when switching PRs or when the PR head changes.

### 6. Run the reviewer locally

```powershell
uv run --locked python main.py
```

The flow collects the PR diff and changed files, runs Code Quality, Performance and Security reviewers, then consolidates with the Technical Lead. Guardrails verify evidence against repository source. Local mode asks you to accept or reject the **AI report**, not merge the PR. Select 1 or 2, then enter optional feedback.

Reports:
- `output/pr_review.json`: structured review and metadata
- `output/pr_review.md`: formatted review

```powershell
Get-Content output/pr_review.md
```

Set PLOT_FLOW=true in .env if you want the optional flow visualization.

### 7. Optional: publish the report to GitHub

Set REVIEW_MODE=github in .env and run main.py again. This generates a new AI review and posts or updates its summary on the configured PR. The PAT must have pull request write permission. Keep PUBLISH_INLINE_COMMENTS=false until inline publishing has been tested. No automatic approval or merge occurs.

## GitHub Actions (optional)

The separate ShopFlow repo contains .github/workflows/ai-pr-review.yml. It checks out the trusted reviewer commit and the PR head, installs the locked environment, and runs main.py. Configure OPENAI_API_KEY under ShopFlow Settings → Secrets and variables → Actions. The workflow uses GitHub's built-in GITHUB_TOKEN; there is no need to create that secret. Both repositories are public; a private reviewer checkout requires separate read-only credentials.

The verified demo workflow pins reviewer code commit `f00b4aa34a97eda55774d79beda48f1a5a5b8d83`. This README-only update does not require changing that pin. Use trusted same-repository demo branches; never execute reviewed PR source. Do not merge deliberately flawed demo PRs.

## Project layout

| Path | Purpose |
| --- | --- |
| agents/ | JSONC agent definitions and model configuration |
| crew.jsonc | Tasks, execution order and output schemas |
| tools/ | Read-only source exploration and PR context |
| models/ | Pydantic findings, review and flow state |
| guardrails/ | Evidence and duplicate validation |
| flows/ | Review lifecycle and routing |
| services/ | Context collection, report formatting and publishing |
| prepare_repository.py | Clone and check out PR source |
| main.py | Run the full flow |
| tests/ | Offline guardrail tests |
| integration/ | Example ShopFlow workflow |

## Troubleshooting

| Problem | Solution |
| --- | --- |
| uv not recognized | Refresh PATH using the command in step 1; restart the IDE if necessary. |
| GitHub HTTP 404 | Check repository name, open PR number and token access. |
| GitHub HTTP 403 | Verify token permissions and rate limits. |
| OpenAI HTTP 401 | Check the API key and its project. |
| OpenAI HTTP 429 | Check API credit and request limits; avoid repeated full runs. |
| Local SHA mismatch | Prepare a fresh checkout for the selected PR. |
| Repository dirty | Save your work and prepare a clean checkout. |
| Evidence mismatch | Guardrails omit unsupported/ambiguous findings and record limitations; inspect the report. |
| Dependency error | Use Python 3.13 and the existing uv.lock; avoid forcing incompatible dependencies. |

Run the offline tests with:

```powershell
uv run --locked python -m unittest discover -s tests -v
```

The evidence matcher tolerates formatting and nearby uniquely matched lines, but is not a language parser or proof of correctness. AI findings require human verification. The demo's automated workflow was reported working by its developer.

## Learn more

- [CrewAI version-specific documentation](https://docs.crewai.com/v1.15.50/en/concepts/agents)
- [uv installation](https://docs.astral.sh/uv/getting-started/installation/)
- [OpenAI usage dashboard](https://platform.openai.com/usage)
