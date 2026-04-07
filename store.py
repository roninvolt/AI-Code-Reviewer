"""
Simple in-memory review store. 
Holds the last 200 reviews in a list — no external DB needed for local dev.
"""

from collections import deque
from datetime import datetime
import threading

_lock = threading.Lock()
_reviews: deque = deque(maxlen=200)


def save_review(state: dict):
    entry = {
        "id": f"{state['repo_full_name']}#{state['pr_number']}",
        "repo": state["repo_full_name"],
        "pr_number": state["pr_number"],
        "pr_title": state["pr_title"],
        "pr_author": state["pr_author"],
        "pr_url": state["pr_url"],
        "verdict": state["verdict"],
        "summary": state["summary"],
        "comments": state["review_comments"],
        "error": state.get("error", ""),
        "reviewed_at": datetime.utcnow().isoformat() + "Z",
        "stats": {
            "errors":   sum(1 for c in state["review_comments"] if c["severity"] == "error"),
            "warnings": sum(1 for c in state["review_comments"] if c["severity"] == "warning"),
            "nits":     sum(1 for c in state["review_comments"] if c["severity"] == "nit"),
            "files":    len(state.get("files", [])),
        }
    }
    with _lock:
        _reviews.appendleft(entry)
    return entry


def get_reviews() -> list:
    with _lock:
        return list(_reviews)


def get_review(review_id: str) -> dict | None:
    with _lock:
        for r in _reviews:
            if r["id"] == review_id:
                return r
    return None


def get_stats() -> dict:
    with _lock:
        reviews = list(_reviews)
    total = len(reviews)
    if not total:
        return {"total": 0, "approved": 0, "changes_requested": 0, "commented": 0}
    return {
        "total": total,
        "approved":           sum(1 for r in reviews if r["verdict"] == "APPROVE"),
        "changes_requested":  sum(1 for r in reviews if r["verdict"] == "REQUEST_CHANGES"),
        "commented":          sum(1 for r in reviews if r["verdict"] == "COMMENT"),
    }
