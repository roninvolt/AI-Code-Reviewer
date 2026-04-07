"""
FastAPI server
  POST /webhook      — receives GitHub PR events
  GET  /api/reviews  — list of recent reviews (for dashboard)
  GET  /api/reviews/{id} — single review detail
  GET  /api/stats    — aggregate counts
  GET  /             — serves the dashboard HTML
"""

import asyncio
import hashlib
import hmac
import json
import os
from pathlib import Path

from fastapi import FastAPI, Request, HTTPException, BackgroundTasks
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.middleware.cors import CORSMiddleware
from dotenv import load_dotenv

load_dotenv()

from graph import run_review
from store import save_review, get_reviews, get_review, get_stats

app = FastAPI(title="AI Code Reviewer")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


# ── Webhook signature verification ───────────────────────────────────────────

def verify_signature(payload: bytes, signature_header: str | None) -> bool:
    secret = os.environ.get("GITHUB_WEBHOOK_SECRET", "")
    if not secret:
        return True  # Skip verification in dev if no secret set
    if not signature_header or not signature_header.startswith("sha256="):
        return False
    expected = "sha256=" + hmac.new(
        secret.encode(), payload, hashlib.sha256
    ).hexdigest()
    return hmac.compare_digest(expected, signature_header)


# ── Background review task ────────────────────────────────────────────────────

async def process_pr(pr_payload: dict):
    loop = asyncio.get_event_loop()
    try:
        # Run the synchronous LangGraph agent in a thread pool
        state = await loop.run_in_executor(None, run_review, pr_payload)
        save_review(dict(state))
        print(f"✅  Review complete: {state['repo_full_name']}#{state['pr_number']} → {state['verdict']}")
    except Exception as e:
        print(f"❌  Review failed: {e}")
        save_review({
            "repo_full_name": pr_payload.get("base", {}).get("repo", {}).get("full_name", "unknown"),
            "pr_number": pr_payload.get("number", 0),
            "pr_title": pr_payload.get("title", ""),
            "pr_author": pr_payload.get("user", {}).get("login", ""),
            "pr_url": pr_payload.get("html_url", ""),
            "verdict": "COMMENT",
            "summary": "",
            "review_comments": [],
            "files": [],
            "error": str(e),
        })


# ── Routes ────────────────────────────────────────────────────────────────────

@app.post("/webhook")
async def github_webhook(request: Request, background_tasks: BackgroundTasks):
    body = await request.body()

    if not verify_signature(body, request.headers.get("X-Hub-Signature-256")):
        raise HTTPException(status_code=401, detail="Invalid signature")

    event = request.headers.get("X-GitHub-Event", "")
    if event != "pull_request":
        return {"ignored": True, "event": event}

    payload = json.loads(body)
    action = payload.get("action", "")

    if action not in ("opened", "synchronize", "reopened"):
        return {"ignored": True, "action": action}

    pr = payload["pull_request"]
    print(f"📥  PR #{pr['number']} ({action}) — {pr['title']}")
    background_tasks.add_task(process_pr, pr)
    return {"queued": True, "pr": pr["number"]}


@app.get("/api/reviews")
async def list_reviews():
    return JSONResponse(get_reviews())


@app.get("/api/reviews/{repo}/{pr_number}")
async def get_single_review(repo: str, pr_number: int):
    review = get_review(f"{repo}#{pr_number}")
    if not review:
        raise HTTPException(status_code=404, detail="Review not found")
    return JSONResponse(review)


@app.get("/api/stats")
async def stats():
    return JSONResponse(get_stats())


@app.get("/", response_class=HTMLResponse)
async def dashboard():
    base = Path(__file__).parent
    candidates = [
        base / "index.html",
        base / "dashboard" / "index.html",
    ]
    for html_path in candidates:
        if html_path.exists():
            return HTMLResponse(html_path.read_text())
    return HTMLResponse("<h1>Dashboard not found</h1>")


# ── Dev runner ────────────────────────────────────────────────────────────────

if __name__ == "__main__":
    import uvicorn
    uvicorn.run("api.server:app", host="0.0.0.0", port=int(os.getenv("PORT", 8000)), reload=True)
