"""Token/cost ledger, transcript scanner, AGY CLI quota, and optional external API balance."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import threading
import time
import urllib.error
import urllib.request
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

from .paths import (
    BRAIN_ROOTS,
    CURSORS_PATH,
    LEDGER_LOCK_PATH,
    LEDGER_PATH,
    ensure_data_dir,
    read_json,
    write_json_atomic,
)

# Reference USD pricing per 1M tokens (input, cache_read, output)
# These are estimates for local display & budgeting, not official billing invoices.
MODEL_PRICING_PER_M: list[tuple[str, tuple[float, float, float]]] = [
    ("gemini-4-neon", (3.00, 0.30, 15.00)),
    ("gemini-4-carbon", (2.50, 0.25, 12.00)),
    ("gemini-4-hydrogen", (0.50, 0.05, 2.50)),
    ("gemini-3.5-pro", (2.00, 0.20, 10.00)),
    ("gemini-3.5-flash", (0.35, 0.035, 1.50)),
    ("gemini-3", (1.25, 0.125, 5.00)),
    ("gemini-2.5-pro", (1.25, 0.125, 10.00)),
    ("gemini-2.5-flash", (0.30, 0.03, 2.50)),
    ("claude-opus", (15.00, 1.50, 75.00)),
    ("claude-sonnet", (3.00, 0.30, 15.00)),
    ("claude-haiku", (0.80, 0.08, 4.00)),
]
DEFAULT_PRICING = (1.00, 0.10, 4.00)

_BALANCE_CACHE: dict[str, tuple[float, dict[str, Any]]] = {}
BALANCE_CACHE_TTL = 25.0
_INPROC_LOCK = threading.Lock()
_SCAN_STAT_CACHE: dict[str, tuple[int, int]] = {}


@contextmanager
def _ledger_lock(timeout_sec: float = 1.5) -> Iterator[None]:
    """Best-effort in-process + cross-process lock (fails open on timeout so hooks never hang)."""
    deadline = time.monotonic() + timeout_sec
    inproc_acquired = _INPROC_LOCK.acquire(timeout=timeout_sec)
    fh = None
    file_locked = False
    try:
        if inproc_acquired:
            try:
                ensure_data_dir()
                fh = LEDGER_LOCK_PATH.open("a+b")
                while True:
                    try:
                        fh.seek(0)
                        if os.name == "nt":
                            import msvcrt

                            msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)
                        else:
                            import fcntl

                            fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                        file_locked = True
                        break
                    except OSError:
                        if time.monotonic() >= deadline:
                            break
                        time.sleep(0.015)
            except Exception:
                pass
        yield
    finally:
        if file_locked and fh is not None:
            try:
                fh.seek(0)
                if os.name == "nt":
                    import msvcrt

                    msvcrt.locking(fh.fileno(), msvcrt.LK_UNLCK, 1)
                else:
                    import fcntl

                    fcntl.flock(fh.fileno(), fcntl.LOCK_UN)
            except OSError:
                pass
        if fh is not None:
            try:
                fh.close()
            except OSError:
                pass
        if inproc_acquired:
            _INPROC_LOCK.release()


def local_today_str() -> str:
    return datetime.now().strftime("%Y-%m-%d")


def parse_iso_local_date(ts_str: str | None) -> str:
    if not ts_str:
        return local_today_str()
    try:
        norm = ts_str.replace("Z", "+00:00")
        dt = datetime.fromisoformat(norm)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone().strftime("%Y-%m-%d")
    except Exception:
        return local_today_str()


def get_model_pricing(model: str) -> tuple[float, float, float]:
    ml = (model or "").lower()
    for prefix, prices in MODEL_PRICING_PER_M:
        if prefix in ml:
            return prices
    return DEFAULT_PRICING


def estimate_cost_usd(
    model: str,
    input_tokens: int,
    cache_read_tokens: int,
    output_tokens: int,
) -> float:
    # In AGY transcript.jsonl, input_tokens is uncached input and cache_read_tokens is separate.
    in_price, cache_price, out_price = get_model_pricing(model)
    return (
        max(0, input_tokens) * in_price
        + max(0, cache_read_tokens) * cache_price
        + max(0, output_tokens) * out_price
    ) / 1_000_000.0


def _empty_day(date_str: str) -> dict[str, Any]:
    return {
        "date": date_str,
        "input_tokens": 0,
        "cache_read_tokens": 0,
        "output_tokens": 0,
        "total_tokens": 0,
        "est_usd": 0.0,
        "steps": 0,
        "turns": 0,
        "models": {},
    }


def load_ledger() -> dict[str, Any]:
    ensure_data_dir()
    today = local_today_str()
    raw = read_json(LEDGER_PATH, None)
    if not isinstance(raw, dict):
        return {
            "today": _empty_day(today),
            "history": [],
            "recent_turns": [],
            "pending_turns": {},
            "api_balance_ledger": {},
            "updated_at": datetime.now().isoformat(timespec="seconds"),
        }
    raw.setdefault("today", _empty_day(today))
    raw.setdefault("history", [])
    raw.setdefault("recent_turns", [])
    raw.setdefault("pending_turns", {})
    raw.setdefault("api_balance_ledger", {})
    rollover_ledger(raw, today)
    return raw


def rollover_ledger(ledger: dict[str, Any], current_date: str | None = None) -> bool:
    """If ledger['today']['date'] is older than current_date, archive it into history."""
    today = current_date or local_today_str()
    cur = ledger.get("today")
    if not isinstance(cur, dict):
        ledger["today"] = _empty_day(today)
        return True
    cur_date = cur.get("date", today)
    if cur_date == today:
        return False

    # Archive previous day if it had activity
    if cur.get("total_tokens", 0) > 0 or cur.get("steps", 0) > 0:
        history = [h for h in ledger.get("history", []) if h.get("date") != cur_date]
        history.append(cur)
        history.sort(key=lambda h: h.get("date", ""))
        ledger["history"] = history[-365:]

    # Promote matching day from history if somehow rolling backward, else empty
    existing = next((h for h in ledger.get("history", []) if h.get("date") == today), None)
    if existing:
        ledger["today"] = existing
        ledger["history"] = [h for h in ledger["history"] if h.get("date") != today]
    else:
        ledger["today"] = _empty_day(today)
    ledger["pending_turns"] = {}
    return True


def _add_to_day(day: dict[str, Any], model: str, inp: int, cache: int, out: int, cost: float) -> None:
    total = inp + cache + out
    day["input_tokens"] = int(day.get("input_tokens", 0)) + inp
    day["cache_read_tokens"] = int(day.get("cache_read_tokens", 0)) + cache
    day["output_tokens"] = int(day.get("output_tokens", 0)) + out
    day["total_tokens"] = int(day.get("total_tokens", 0)) + total
    day["est_usd"] = round(float(day.get("est_usd", 0.0)) + cost, 8)
    day["steps"] = int(day.get("steps", 0)) + 1

    models = day.setdefault("models", {})
    m_entry = models.setdefault(
        model,
        {"input_tokens": 0, "cache_read_tokens": 0, "output_tokens": 0, "total_tokens": 0, "est_usd": 0.0, "steps": 0},
    )
    m_entry["input_tokens"] += inp
    m_entry["cache_read_tokens"] += cache
    m_entry["output_tokens"] += out
    m_entry["total_tokens"] += total
    m_entry["est_usd"] = round(m_entry["est_usd"] + cost, 8)
    m_entry["steps"] += 1


def _record_day_bucket(ledger: dict[str, Any], day_str: str, model: str, inp: int, cache: int, out: int, cost: float) -> None:
    today_str = local_today_str()
    if day_str >= today_str:
        _add_to_day(ledger["today"], model, inp, cache, out, cost)
        return
    # Earlier day -> merge into history
    history = ledger.setdefault("history", [])
    bucket = next((h for h in history if h.get("date") == day_str), None)
    if bucket is None:
        bucket = _empty_day(day_str)
        history.append(bucket)
        history.sort(key=lambda h: h.get("date", ""))
        if len(history) > 365:
            del history[:-365]
    _add_to_day(bucket, model, inp, cache, out, cost)


def _derive_conv_id(transcript_path: Path) -> str:
    # ~/.gemini/antigravity/brain/<conv_id>/.system_generated/logs/transcript.jsonl
    try:
        return transcript_path.parents[2].name
    except IndexError:
        return transcript_path.stem


def ingest_transcript_delta(
    transcript_path: str | Path,
    conversation_id: str | None = None,
    root_conversation_id: str | None = None,
    record_turn: bool = True,
) -> dict[str, Any]:
    """Ingest unseen MODEL steps from transcript.jsonl, deduplicating by (conv_id, step_index).

    Returns a summary dict with `added_steps`, `turn` (if tokens were added), and `ledger`.
    """
    ensure_data_dir()
    tp = Path(transcript_path)
    if not tp.is_file():
        return {"added_steps": 0, "turn": None, "ledger": load_ledger()}

    conv_id = conversation_id or _derive_conv_id(tp)
    root_id = root_conversation_id or conv_id

    with _ledger_lock():
        cursors = read_json(CURSORS_PATH, {})
        if not isinstance(cursors, dict):
            cursors = {}
        last_step = int(cursors.get(conv_id, -1))

        ledger = load_ledger()
        added_steps = 0
        new_max_step = last_step
        turn_inp = 0
        turn_cache = 0
        turn_out = 0
        turn_cost = 0.0
        turn_steps = 0
        turn_model = ""
        turn_ts = ""
        today_str = local_today_str()

        try:
            with tp.open("r", encoding="utf-8", errors="ignore") as f:
                for line in f:
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        rec = json.loads(line)
                    except Exception:
                        continue
                    if rec.get("source") != "MODEL":
                        continue
                    step_idx = rec.get("step_index")
                    if not isinstance(step_idx, int) or step_idx <= last_step:
                        continue
                    if "input_tokens" not in rec and "output_tokens" not in rec:
                        continue

                    inp = int(rec.get("input_tokens") or 0)
                    cache = int(rec.get("cache_read_tokens") or 0)
                    out = int(rec.get("output_tokens") or 0)
                    if inp == 0 and out == 0 and cache == 0:
                        if step_idx > new_max_step:
                            new_max_step = step_idx
                        continue

                    model = str(rec.get("model") or "unknown")
                    cost = estimate_cost_usd(model, inp, cache, out)
                    day_str = parse_iso_local_date(rec.get("created_at"))
                    _record_day_bucket(ledger, day_str, model, inp, cache, out, cost)

                    added_steps += 1
                    if step_idx > new_max_step:
                        new_max_step = step_idx

                    if day_str == today_str:
                        turn_inp += inp
                        turn_cache += cache
                        turn_out += out
                        turn_cost += cost
                        turn_steps += 1
                        turn_model = model
                        turn_ts = str(rec.get("created_at") or datetime.now().isoformat(timespec="seconds"))
        except Exception:
            return {"added_steps": 0, "turn": None, "ledger": ledger}

        turn_summary: dict[str, Any] | None = None
        if new_max_step > last_step or added_steps > 0:
            cursors[conv_id] = new_max_step
            write_json_atomic(CURSORS_PATH, cursors)

        pending_turns = ledger.setdefault("pending_turns", {})
        ledger_dirty = added_steps > 0

        if not record_turn:
            if turn_steps > 0:
                prev = pending_turns.get(conv_id)
                if isinstance(prev, dict) and prev.get("date") == today_str:
                    pending_turns[conv_id] = {
                        "date": today_str,
                        "model": turn_model or prev.get("model", "unknown"),
                        "input_tokens": int(prev.get("input_tokens", 0)) + turn_inp,
                        "cache_read_tokens": int(prev.get("cache_read_tokens", 0)) + turn_cache,
                        "output_tokens": int(prev.get("output_tokens", 0)) + turn_out,
                        "est_usd": round(float(prev.get("est_usd", 0.0)) + turn_cost, 8),
                        "steps": int(prev.get("steps", 0)) + turn_steps,
                        "ts": turn_ts or prev.get("ts", ""),
                    }
                else:
                    pending_turns[conv_id] = {
                        "date": today_str,
                        "model": turn_model or "unknown",
                        "input_tokens": turn_inp,
                        "cache_read_tokens": turn_cache,
                        "output_tokens": turn_out,
                        "est_usd": round(turn_cost, 8),
                        "steps": turn_steps,
                        "ts": turn_ts or datetime.now().isoformat(timespec="seconds"),
                    }
                if len(pending_turns) > 50:
                    for old_key in list(pending_turns.keys())[:-50]:
                        pending_turns.pop(old_key, None)
                ledger_dirty = True
        else:
            prev = pending_turns.pop(conv_id, None)
            if isinstance(prev, dict):
                ledger_dirty = True
                if prev.get("date") == today_str:
                    turn_inp += int(prev.get("input_tokens", 0))
                    turn_cache += int(prev.get("cache_read_tokens", 0))
                    turn_out += int(prev.get("output_tokens", 0))
                    turn_cost += float(prev.get("est_usd", 0.0))
                    turn_steps += int(prev.get("steps", 0))
                    if not turn_model:
                        turn_model = str(prev.get("model") or "unknown")
                    if not turn_ts:
                        turn_ts = str(prev.get("ts") or "")

            total_turn = turn_inp + turn_cache + turn_out
            if total_turn > 0:
                turn_summary = {
                    "conversation_id": conv_id,
                    "root_conversation_id": root_id,
                    "model": turn_model or "unknown",
                    "input_tokens": turn_inp,
                    "cache_read_tokens": turn_cache,
                    "output_tokens": turn_out,
                    "total_tokens": total_turn,
                    "est_usd": round(turn_cost, 8),
                    "steps": turn_steps or added_steps,
                    "ts": turn_ts or datetime.now().isoformat(timespec="seconds"),
                }
                ledger["today"]["turns"] = int(ledger["today"].get("turns", 0)) + 1
                recent = ledger.setdefault("recent_turns", [])
                recent.append(turn_summary)
                if len(recent) > 100:
                    del recent[:-100]
                ledger_dirty = True

        if ledger_dirty:
            ledger["updated_at"] = datetime.now().isoformat(timespec="seconds")
            write_json_atomic(LEDGER_PATH, ledger)

    return {"added_steps": added_steps, "turn": turn_summary, "ledger": ledger}


def scan_transcripts_today() -> dict[str, Any]:
    """Scan all transcript.jsonl files modified today across AGY brain roots."""
    now = datetime.now()
    today_start_ts = datetime(now.year, now.month, now.day).timestamp()
    total_added = 0

    for root in BRAIN_ROOTS:
        if not root.is_dir():
            continue
        try:
            for conv_dir in root.iterdir():
                if not conv_dir.is_dir():
                    continue
                tp = conv_dir / ".system_generated" / "logs" / "transcript.jsonl"
                if not tp.is_file():
                    continue
                try:
                    st = tp.stat()
                    if st.st_mtime < today_start_ts - 60:
                        continue
                    stat_key = (st.st_mtime_ns, st.st_size)
                except OSError:
                    continue
                cache_id = str(tp)
                if _SCAN_STAT_CACHE.get(cache_id) == stat_key:
                    continue
                res = ingest_transcript_delta(tp, conversation_id=conv_dir.name, root_conversation_id=conv_dir.name, record_turn=False)
                _SCAN_STAT_CACHE[cache_id] = stat_key
                total_added += int(res.get("added_steps", 0))
        except Exception:
            continue

    ledger = load_ledger()
    return {"added_steps": total_added, "ledger": ledger}


def get_status_snapshot() -> dict[str, Any]:
    ledger = load_ledger()
    today = ledger.get("today", _empty_day(local_today_str()))
    inp = int(today.get("input_tokens", 0))
    cache = int(today.get("cache_read_tokens", 0))
    total_prompt = inp + cache
    cache_ratio = (cache / total_prompt) if total_prompt > 0 else 0.0
    recent = ledger.get("recent_turns", [])
    return {
        "date": today.get("date", local_today_str()),
        "today": today,
        "cache_ratio": round(cache_ratio, 4),
        "last_turn": recent[-1] if recent else None,
        "history_7d": ledger.get("history", [])[-7:],
        "updated_at": ledger.get("updated_at", ""),
    }


def fetch_agy_usage(timeout_sec: float = 8.0) -> dict[str, Any]:
    """Run official `agy usage --json` CLI and parse quota status gracefully."""
    agy_exe = shutil.which("agy")
    if not agy_exe:
        return {"ok": False, "signed_in": False, "error": "未找到 agy CLI", "summary": "未找到 agy CLI"}

    kwargs: dict[str, Any] = {
        "capture_output": True,
        "text": True,
        "encoding": "utf-8",
        "errors": "ignore",
        "timeout": timeout_sec,
    }
    if os.name == "nt":
        kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)

    try:
        proc = subprocess.run([agy_exe, "usage", "--json"], **kwargs)
    except subprocess.TimeoutExpired:
        return {"ok": False, "signed_in": False, "error": "agy usage 查询超时", "summary": "CLI 查询超时"}
    except Exception as exc:
        return {"ok": False, "signed_in": False, "error": str(exc), "summary": "CLI 调用失败"}

    out = (proc.stdout or "").strip()
    err = (proc.stderr or "").strip()
    combined = (out + "\n" + err).lower()

    if proc.returncode != 0 or "sign in" in combined or "login" in combined:
        if "sign in" in combined or "please sign in" in combined or "login" in combined:
            return {
                "ok": False,
                "signed_in": False,
                "error": "CLI未登录，已显示本机实时用量",
                "summary": "CLI未登录",
            }
        return {
            "ok": False,
            "signed_in": False,
            "error": (err or out or f"退出码 {proc.returncode}")[:180],
            "summary": "额度暂不可用",
        }

    try:
        data = json.loads(out)
    except Exception:
        return {
            "ok": True,
            "signed_in": True,
            "raw": out[:400],
            "summary": out[:80] or "已登录",
        }

    return {
        "ok": True,
        "signed_in": True,
        "data": data,
        "summary": _summarize_agy_usage(data),
    }


def _summarize_agy_usage(data: Any) -> str:
    if isinstance(data, dict):
        for key in ("remaining_percent", "remainingPercent", "quota_percent", "usage_percent", "percent"):
            if key in data and isinstance(data[key], (int, float)):
                return f"剩余 {data[key]:.0f}%"
        if "quotas" in data and isinstance(data["quotas"], list) and data["quotas"]:
            first = data["quotas"][0]
            if isinstance(first, dict):
                label = first.get("name") or first.get("label") or "额度"
                pct = first.get("remaining_percent") or first.get("remainingPercent") or first.get("percent")
                if isinstance(pct, (int, float)):
                    return f"{label} {pct:.0f}%"
        if "plan" in data and isinstance(data["plan"], str):
            return data["plan"]
    return "已获取额度快照"


def select_deepseek_balance(balance_infos: list[dict[str, Any]]) -> tuple[float, str]:
    """Select display balance from DeepSeek balance_infos.

    Matches DeepSeek-Balance-Whale-Widget rule:
    1) CNY with balance > 0
    2) Any currency with balance > 0
    3) CNY (even 0)
    4) First item
    """
    if not balance_infos:
        return 0.0, "CNY"

    def parse_item(item: dict[str, Any]) -> tuple[float, str]:
        cur = str(item.get("currency") or "CNY").upper()
        try:
            bal = float(item.get("total_balance", 0))
        except Exception:
            bal = 0.0
        return bal, cur

    parsed = [parse_item(i) for i in balance_infos if isinstance(i, dict)]
    if not parsed:
        return 0.0, "CNY"

    for bal, cur in parsed:
        if cur == "CNY" and bal > 0:
            return bal, cur
    for bal, cur in parsed:
        if bal > 0:
            return bal, cur
    for bal, cur in parsed:
        if cur == "CNY":
            return bal, cur
    return parsed[0]


def extract_json_dot_path(data: Any, path: str) -> Any:
    cur = data
    for part in [p.strip() for p in path.split(".") if p.strip()]:
        if isinstance(cur, list):
            try:
                cur = cur[int(part)]
            except Exception:
                return None
        elif isinstance(cur, dict):
            if part not in cur:
                return None
            cur = cur[part]
        else:
            return None
    return cur


def _http_get_json_with_retry(url: str, headers: dict[str, str], timeout: float = 12.0) -> tuple[dict[str, Any] | None, str | None, bool]:
    """Return (json_data, error_msg, is_transient)."""
    last_err = ""
    transient = False
    for attempt in range(2):
        try:
            req = urllib.request.Request(url, headers=headers, method="GET")
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                raw = resp.read().decode("utf-8", errors="replace")
                return json.loads(raw), None, False
        except urllib.error.HTTPError as e:
            last_err = f"HTTP {e.code}"
            transient = 500 <= e.code < 600
            if not transient:
                return None, last_err, False
        except Exception as exc:
            last_err = str(exc)
            transient = True
        if attempt == 0:
            time.sleep(0.5)
    return None, last_err, transient


def _update_api_balance_drop_ledger(provider_key: str, balance: float, currency: str) -> float:
    """Track observed balance drops today as account usage (currency-aware)."""
    with _ledger_lock():
        ledger = load_ledger()
        today = local_today_str()
        bal_map = ledger.setdefault("api_balance_ledger", {})
        rec = bal_map.get(provider_key)
        if not isinstance(rec, dict) or rec.get("date") != today or rec.get("currency") != currency:
            rec = {
                "date": today,
                "currency": currency,
                "last_balance": round(balance, 8),
                "today_drop": 0.0,
            }
            bal_map[provider_key] = rec
            write_json_atomic(LEDGER_PATH, ledger)
            return 0.0

        last_bal = float(rec.get("last_balance", balance))
        today_drop = float(rec.get("today_drop", 0.0))
        if balance < last_bal:
            today_drop += last_bal - balance
        rec["last_balance"] = round(balance, 8)
        rec["today_drop"] = round(today_drop, 8)
        write_json_atomic(LEDGER_PATH, ledger)
        return today_drop


def fetch_api_balance(provider_cfg: dict[str, Any], use_cache: bool = True) -> dict[str, Any]:
    """Fetch optional external API balance (DeepSeek / OpenRouter / Moonshot / Custom)."""
    ptype = str(provider_cfg.get("type") or "none").lower()
    api_key = str(provider_cfg.get("api_key") or "").strip()
    if ptype == "none":
        return {"ok": False, "disabled": True, "error": "未启用外部 API"}
    if not api_key and ptype != "custom":
        return {"ok": False, "error": "未填写 API Key"}

    cache_key = f"{ptype}:{provider_cfg.get('url', '')}:{api_key[-6:]}"
    now = time.monotonic()
    if use_cache and cache_key in _BALANCE_CACHE:
        ts, cached = _BALANCE_CACHE[cache_key]
        if now - ts < BALANCE_CACHE_TTL:
            return cached

    headers: dict[str, str] = {"User-Agent": "agy-gemini-widget/1.0"}
    if ptype == "deepseek":
        url = "https://api.deepseek.com/user/balance"
        headers["Authorization"] = f"Bearer {api_key}"
    elif ptype == "openrouter":
        url = "https://openrouter.ai/api/v1/credits"
        headers["Authorization"] = f"Bearer {api_key}"
    elif ptype == "moonshot":
        url = "https://api.moonshot.cn/v1/users/me/balance"
        headers["Authorization"] = f"Bearer {api_key}"
    else:
        url = str(provider_cfg.get("url") or "").strip()
        if not url:
            return {"ok": False, "error": "未填写自定义 URL"}
        if api_key:
            hname = str(provider_cfg.get("auth_header") or "Authorization").strip()
            hpref = str(provider_cfg.get("auth_prefix") or "Bearer ")
            headers[hname] = f"{hpref}{api_key}"

    data, err, transient = _http_get_json_with_retry(url, headers)
    if data is None:
        if transient and cache_key in _BALANCE_CACHE:
            stale = dict(_BALANCE_CACHE[cache_key][1])
            stale["stale"] = True
            return stale
        return {"ok": False, "error": err or "请求失败", "transient": transient}

    balance = 0.0
    currency = str(provider_cfg.get("currency") or "USD").upper()
    try:
        if ptype == "deepseek":
            infos = data.get("balance_infos") or []
            balance, currency = select_deepseek_balance(infos)
        elif ptype == "openrouter":
            d = data.get("data") or {}
            total = float(d.get("total_credits", 0))
            used = float(d.get("total_usage", 0))
            balance = total - used
            currency = "USD"
        elif ptype == "moonshot":
            d = data.get("data") or {}
            balance = float(d.get("available_balance", 0))
            currency = "CNY"
        else:
            jp = str(provider_cfg.get("json_path") or "").strip()
            val = extract_json_dot_path(data, jp) if jp else data
            balance = float(val)
    except Exception as exc:
        return {"ok": False, "error": f"解析余额失败: {exc}"}

    today_drop = _update_api_balance_drop_ledger(ptype, balance, currency)
    res = {
        "ok": True,
        "provider": ptype,
        "balance": round(balance, 4),
        "currency": currency,
        "today_drop": round(today_drop, 4),
        "stale": False,
        "updated_at": datetime.now().strftime("%H:%M:%S"),
    }
    _BALANCE_CACHE[cache_key] = (now, res)
    return res
