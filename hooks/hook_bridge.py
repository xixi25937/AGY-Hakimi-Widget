"""Antigravity lifecycle hook bridge for AGY 哈基米猫娘挂件.

Always prints `{}` to stdout and exits 0 even on errors so Antigravity turns
are never slowed down or broken.
"""

from __future__ import annotations

import json
import sys
import urllib.request
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

EVENT_URL = "http://127.0.0.1:19487/event"


def _post_event(payload: dict[str, Any], timeout: float = 0.15) -> None:
    try:
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        req = urllib.request.Request(
            EVENT_URL,
            data=data,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=timeout):
            pass
    except Exception:
        pass


def handle_payload(raw_text: str) -> None:
    if not raw_text or not raw_text.strip():
        return
    data = json.loads(raw_text)
    if not isinstance(data, dict):
        return

    event_name = str(data.get("hookEventName") or "")
    conv_id = str(data.get("conversationId") or "")
    root_id = str(data.get("rootConversationId") or conv_id)
    transcript = str(data.get("transcriptPath") or "")
    model = str(data.get("modelName") or "")

    if event_name == "PreInvocation":
        _post_event({"event": "thinking", "model": model, "conversation_id": conv_id}, timeout=0.15)
        return

    if event_name in ("PostInvocation", "Stop") and transcript:
        from widget.ledger import ingest_transcript_delta

        # Only record a discrete turn summary on Stop for top-level conversations
        is_root_stop = event_name == "Stop" and (not root_id or root_id == conv_id)
        res = ingest_transcript_delta(
            transcript,
            conversation_id=conv_id or None,
            root_conversation_id=root_id or None,
            record_turn=is_root_stop,
        )
        if is_root_stop and res.get("turn"):
            _post_event({"event": "turn_end", "turn": res["turn"]}, timeout=0.15)


def main() -> int:
    try:
        raw = sys.stdin.read()
        handle_payload(raw)
    except Exception:
        pass
    sys.stdout.write("{}")
    sys.stdout.flush()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
