# AI Code Reviewer

A lightweight GitHub pull request review service that uses an AI agent to analyze PRs and display review results in a browser dashboard.

This project is a local dev prototype for automating PR review workflows with:
- `FastAPI` for the server and API
- `uvicorn` for serving the app
- `Anthropic` language model calls for AI review logic
- `PyGithub` to fetch PR metadata
- `LangGraph` for agent workflow orchestration
- A static `index.html` dashboard front end

## Project structure

```
fil/
├── graph.py          # AI review agent and LangGraph workflow
├── server.py         # FastAPI server and webhook/API routes
├── store.py          # In-memory review storage
├── index.html        # Dashboard UI served from /
├── requirements.txt  # Python dependencies
├── start.sh          # UNIX-like setup helper
└── .env.example      # Example environment variables
```

## Features

- Receives GitHub `pull_request` webhook events
- Runs PR review analysis in the background
- Stores recent review summaries in memory
- Serves a dashboard at `/`
- Exposes review APIs:
  - `GET /api/reviews`
  - `GET /api/reviews/{repo}/{pr_number}`
  - `GET /api/stats`

## Requirements

- Python 3.11+ (3.13 tested)
- GitHub personal access token with repo and pull request access
- Anthropic API key

## Setup

### 1. Create the virtual environment

Windows PowerShell:
```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
```

macOS / Linux:
```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
```

### 2. Create `.env`

Copy the example file:
```bash
copy .env.example .env
```

Then fill in:
```env
ANTHROPIC_API_KEY=your_anthropic_api_key_here
GITHUB_TOKEN=your_github_personal_access_token_here
GITHUB_WEBHOOK_SECRET=your_webhook_secret_here
PORT=8000
```

### 3. Start the server

```powershell
.\.venv\Scripts\python.exe -m uvicorn server:app --host 0.0.0.0 --port 8000 --reload
```

or

```bash
python -m uvicorn server:app --host 0.0.0.0 --port 8000 --reload
```

## Usage

- Browse the dashboard at: `http://127.0.0.1:8000`
- GitHub webhook endpoint: `http://<host>:8000/webhook`

### API endpoints

- `GET /api/reviews` — list recent reviews
- `GET /api/reviews/{repo}/{pr_number}` — review detail for one PR
- `GET /api/stats` — aggregate review counts

## Notes

- Review state is stored in memory only; restarting the app clears previous results.
- If `GITHUB_WEBHOOK_SECRET` is not set, webhook signature verification is disabled for local testing.
- The dashboard is served from `index.html` at the repository root.

## Troubleshooting

- If `GET /` returns "Dashboard not found", make sure `index.html` exists in the project root.
- If the server fails to import `fastapi`, ensure the virtual environment is activated and dependencies are installed.

## License

Add a license file if you want to publish this repository publicly.
- `GITHUB_WEBHOOK_SECRET`: any random string, e.g. `openssl rand -hex 20`

### 3. Start the server
```bash
./start.sh
```

### 4. Expose with ngrok
```bash
# in a new terminal
ngrok http 8000
```
Copy the `https://xxxx.ngrok.io` URL.

### 5. Add GitHub webhook
Go to your repo → Settings → Webhooks → Add webhook:
- **Payload URL**: `https://xxxx.ngrok.io/webhook`
- **Content type**: `application/json`
- **Secret**: same value as `GITHUB_WEBHOOK_SECRET` in your `.env`
- **Events**: select "Pull requests"

### 6. Open a PR and watch the magic
- Agent reviews the diff automatically
- Posts inline comments + overall verdict to the PR
- Dashboard updates at `http://localhost:8000`

## How the agent works

```
GitHub webhook
     ↓
fetch_context   — pulls diff + file metadata via GitHub API
     ↓
llm_review      — sends chunked diff to Claude, gets structured JSON
     ↓
[conditional]   — needs more context? fetch related files, re-review
     ↓
post_to_github  — creates PR review with inline comments + verdict
```

## Customising the review prompt

Edit `SYSTEM_PROMPT` in `agent/graph.py` to:
- Focus on specific languages or frameworks
- Add project-specific rules (e.g. "always check for SQL injection")
- Change severity thresholds
- Add custom output fields

## Troubleshooting

| Problem | Fix |
|---------|-----|
| `401 Invalid signature` | Check `GITHUB_WEBHOOK_SECRET` matches exactly |
| `403` from GitHub API | Check token has `repo` scope |
| Agent not triggered | Check webhook shows green tick in GitHub → Settings → Webhooks |
| Large PRs timing out | Reduce `max_chars` in `chunk_diff()` in `graph.py` |
