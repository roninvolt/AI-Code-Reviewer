"""
AI Code Review Agent — LangGraph graph definition.
State flows through: fetch → chunk → review → route → format → post
"""

import os
import json
import hashlib
import hmac
from typing import TypedDict, Annotated
from datetime import datetime

import anthropic
from github import Github, GithubException
from langgraph.graph import StateGraph, END


# ── State ────────────────────────────────────────────────────────────────────

class ReviewState(TypedDict):
    # PR metadata
    repo_full_name: str
    pr_number: int
    pr_title: str
    pr_author: str
    base_branch: str
    head_branch: str
    pr_url: str

    # Diff content
    files: list[dict]          # [{filename, patch, status, additions, deletions}]
    diff_chunks: list[str]     # chunked diffs for large PRs

    # Review output
    review_comments: list[dict]   # [{file, line, severity, body}]
    summary: str
    verdict: str               # APPROVE | REQUEST_CHANGES | COMMENT

    # Agent control
    iteration: int
    needs_more_context: bool
    extra_context: list[str]   # fetched file contents
    error: str


# ── GitHub helpers ────────────────────────────────────────────────────────────

def get_github_client():
    return Github(os.environ["GITHUB_TOKEN"])


def fetch_pr_files(repo_name: str, pr_number: int) -> list[dict]:
    gh = get_github_client()
    repo = gh.get_repo(repo_name)
    pr = repo.get_pull(pr_number)
    files = []
    for f in pr.get_files():
        files.append({
            "filename": f.filename,
            "status": f.status,
            "additions": f.additions,
            "deletions": f.deletions,
            "patch": f.patch or "",
        })
    return files


def read_repo_file(repo_name: str, file_path: str, ref: str) -> str:
    try:
        gh = get_github_client()
        repo = gh.get_repo(repo_name)
        content = repo.get_contents(file_path, ref=ref)
        return content.decoded_content.decode("utf-8", errors="replace")[:4000]
    except GithubException:
        return f"[Could not fetch {file_path}]"


# ── Chunking ──────────────────────────────────────────────────────────────────

def chunk_diff(files: list[dict], max_chars: int = 12000) -> list[str]:
    """Split files into chunks that fit in context window."""
    chunks = []
    current = []
    current_len = 0

    for f in files:
        block = f"### {f['filename']} ({f['status']}, +{f['additions']}/-{f['deletions']})\n```diff\n{f['patch']}\n```\n"
        if current_len + len(block) > max_chars and current:
            chunks.append("\n".join(current))
            current = [block]
            current_len = len(block)
        else:
            current.append(block)
            current_len += len(block)

    if current:
        chunks.append("\n".join(current))
    return chunks or ["(no diff)"]


# ── LLM review ────────────────────────────────────────────────────────────────

SYSTEM_PROMPT = """You are a senior software engineer doing a thorough code review.
Analyse the provided diff and return a JSON object with this exact shape:

{
  "comments": [
    {
      "file": "<filename>",
      "line": <integer line number in the NEW file, or 1 if unknown>,
      "severity": "error" | "warning" | "nit",
      "body": "<clear explanation and, where relevant, a suggested fix>"
    }
  ],
  "summary": "<2-4 sentence overall assessment>",
  "verdict": "APPROVE" | "REQUEST_CHANGES" | "COMMENT",
  "needs_more_context": true | false
}

Guidelines:
- "error" = correctness bugs, security issues, data loss risks
- "warning" = potential issues, missing error handling, performance
- "nit" = style, naming, minor improvements
- Set needs_more_context=true only if you genuinely cannot assess correctness without seeing related files
- verdict APPROVE only if you find no errors or warnings
- Return ONLY the JSON object. No markdown fences, no preamble.
"""


def call_llm(diff_chunk: str, extra_context: list[str] = None) -> dict:
    client = anthropic.Anthropic(api_key=os.environ["ANTHROPIC_API_KEY"])

    context_block = ""
    if extra_context:
        context_block = "\n\n### Additional context files:\n" + "\n\n".join(extra_context)

    message = client.messages.create(
        model="claude-opus-4-5",
        max_tokens=2048,
        system=SYSTEM_PROMPT,
        messages=[{
            "role": "user",
            "content": f"Review this diff:{context_block}\n\n{diff_chunk}"
        }]
    )

    raw = message.content[0].text.strip()
    # Strip accidental markdown fences
    if raw.startswith("```"):
        raw = raw.split("```")[1]
        if raw.startswith("json"):
            raw = raw[4:]
    return json.loads(raw)


# ── Graph nodes ───────────────────────────────────────────────────────────────

def node_fetch_context(state: ReviewState) -> dict:
    try:
        files = fetch_pr_files(state["repo_full_name"], state["pr_number"])
        chunks = chunk_diff(files)
        return {"files": files, "diff_chunks": chunks, "iteration": 0, "extra_context": []}
    except Exception as e:
        return {"error": str(e), "files": [], "diff_chunks": [], "iteration": 0, "extra_context": []}


def node_llm_review(state: ReviewState) -> dict:
    all_comments = []
    overall_verdict = "APPROVE"
    summaries = []
    needs_context = False

    for chunk in state["diff_chunks"]:
        try:
            result = call_llm(chunk, state.get("extra_context", []))
            all_comments.extend(result.get("comments", []))
            summaries.append(result.get("summary", ""))
            if result.get("needs_more_context"):
                needs_context = True
            chunk_verdict = result.get("verdict", "COMMENT")
            if chunk_verdict == "REQUEST_CHANGES":
                overall_verdict = "REQUEST_CHANGES"
            elif chunk_verdict == "COMMENT" and overall_verdict == "APPROVE":
                overall_verdict = "COMMENT"
        except json.JSONDecodeError:
            all_comments.append({
                "file": "unknown", "line": 1, "severity": "warning",
                "body": "Agent could not parse LLM response for one chunk."
            })

    summary = " ".join(s for s in summaries if s) or "Review complete."

    return {
        "review_comments": all_comments,
        "summary": summary,
        "verdict": overall_verdict,
        "needs_more_context": needs_context,
        "iteration": state["iteration"] + 1,
    }


def node_fetch_extra_context(state: ReviewState) -> dict:
    """Fetch additional files the LLM flagged as needed."""
    extra = list(state.get("extra_context", []))
    # Heuristic: grab imported modules referenced in diffs
    for f in state["files"][:3]:
        if f["patch"]:
            content = read_repo_file(
                state["repo_full_name"],
                f["filename"],
                state["head_branch"]
            )
            extra.append(f"# {f['filename']}\n{content}")
    return {"extra_context": extra, "needs_more_context": False}


def node_post_to_github(state: ReviewState) -> dict:
    if state.get("error"):
        return {}

    gh = get_github_client()
    repo = gh.get_repo(state["repo_full_name"])
    pr = repo.get_pull(state["pr_number"])

    inline = []
    for c in state["review_comments"]:
        emoji = {"error": "🔴", "warning": "🟡", "nit": "🔵"}.get(c["severity"], "⚪")
        inline.append({
            "path": c["file"],
            "line": max(1, c["line"]),
            "body": f"{emoji} **{c['severity'].upper()}**: {c['body']}"
        })

    verdict_map = {
        "APPROVE": "APPROVE",
        "REQUEST_CHANGES": "REQUEST_CHANGES",
        "COMMENT": "COMMENT"
    }

    body = f"## AI Code Review\n\n{state['summary']}\n\n"
    errors = [c for c in state["review_comments"] if c["severity"] == "error"]
    warnings = [c for c in state["review_comments"] if c["severity"] == "warning"]
    nits = [c for c in state["review_comments"] if c["severity"] == "nit"]
    body += f"**{len(errors)} errors · {len(warnings)} warnings · {len(nits)} nits**"

    try:
        pr.create_review(
            body=body,
            event=verdict_map.get(state["verdict"], "COMMENT"),
            comments=inline[:50],  # GitHub caps at 50 per review
        )
    except GithubException as e:
        # Fallback: post as a single comment
        pr.create_issue_comment(body + "\n\n*(inline comments unavailable)*")

    return {}


# ── Routing ───────────────────────────────────────────────────────────────────

def route_after_review(state: ReviewState) -> str:
    if state.get("error"):
        return "post"
    if state["needs_more_context"] and state["iteration"] < 2:
        return "fetch_extra"
    return "post"


# ── Build graph ───────────────────────────────────────────────────────────────

def build_graph() -> StateGraph:
    g = StateGraph(ReviewState)

    g.add_node("fetch_context", node_fetch_context)
    g.add_node("llm_review", node_llm_review)
    g.add_node("fetch_extra", node_fetch_extra_context)
    g.add_node("post_to_github", node_post_to_github)

    g.set_entry_point("fetch_context")
    g.add_edge("fetch_context", "llm_review")
    g.add_conditional_edges(
        "llm_review",
        route_after_review,
        {"fetch_extra": "fetch_extra", "post": "post_to_github"}
    )
    g.add_edge("fetch_extra", "llm_review")
    g.add_edge("post_to_github", END)

    return g.compile()


graph = build_graph()


def run_review(pr_payload: dict) -> ReviewState:
    """Entry point called by the webhook handler."""
    pr = pr_payload
    initial_state = ReviewState(
        repo_full_name=pr["base"]["repo"]["full_name"],
        pr_number=pr["number"],
        pr_title=pr["title"],
        pr_author=pr["user"]["login"],
        base_branch=pr["base"]["ref"],
        head_branch=pr["head"]["ref"],
        pr_url=pr["html_url"],
        files=[],
        diff_chunks=[],
        review_comments=[],
        summary="",
        verdict="COMMENT",
        iteration=0,
        needs_more_context=False,
        extra_context=[],
        error="",
    )
    return graph.invoke(initial_state)
