"""Core unit tests for agy-gemini-widget."""

from __future__ import annotations

import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
import wave
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from PIL import Image

from widget import ledger, paths, quotes, sounds, win_follow


class TestAssets(unittest.TestCase):
    def test_mascot_cutout_transparency(self) -> None:
        mascot_path = ROOT / "assets" / "gemini-cat.png"
        self.assertTrue(mascot_path.is_file(), "gemini-cat.png missing")
        img = Image.open(mascot_path).convert("RGBA")
        w, h = img.size
        self.assertLessEqual(max(w, h), 512)
        # Corners must be transparent
        for cx, cy in ((0, 0), (w - 1, 0), (0, h - 1), (w - 1, h - 1)):
            self.assertEqual(img.getpixel((cx, cy))[3], 0, f"corner {(cx, cy)} not transparent")
        # Center/face area should contain opaque pixels
        center_a = img.getpixel((w // 2, int(h * 0.50)))[3]
        self.assertEqual(center_a, 255, "face center should be fully opaque")

    def test_logo_size_and_rgba(self) -> None:
        logo_path = ROOT / "assets" / "logo.png"
        self.assertTrue(logo_path.is_file(), "logo.png missing")
        img = Image.open(logo_path)
        self.assertEqual(img.size, (256, 256))
        self.assertEqual(img.mode, "RGBA")
        self.assertEqual(img.getpixel((0, 0))[3], 0)


class TestQuotes(unittest.TestCase):
    def test_total_quote_count_and_category_filter(self) -> None:
        total = sum(len(v) for v in quotes.QUOTES.values())
        self.assertGreaterEqual(total, 50)
        cat, text = quotes.pick_quote(["hakimi"])
        self.assertEqual(cat, "hakimi")
        self.assertIn(text, quotes.QUOTES["hakimi"])

    def test_non_repeat_and_custom_quotes(self) -> None:
        first_cat, first_text = quotes.pick_quote(["rich_girl"], last_text=None)
        self.assertEqual(first_cat, "rich_girl")
        for _ in range(10):
            _, nxt = quotes.pick_quote(["rich_girl"], last_text=first_text)
            self.assertNotEqual(nxt, first_text)
        c_cat, c_text = quotes.pick_quote([], custom_quotes=["专属台词测试喵"])
        self.assertEqual(c_cat, "custom")
        self.assertEqual(c_text, "专属台词测试喵")

    def test_turn_reaction_nonempty(self) -> None:
        self.assertTrue(quotes.pick_turn_reaction(150_000, 0.1, "gemini-4-neon-high"))
        self.assertTrue(quotes.pick_turn_reaction(10_000, 0.85, "gemini-4-neon-high"))
        self.assertTrue(quotes.pick_turn_reaction(2_000, 0.0, "gemini-4-hydrogen"))


class TestSounds(unittest.TestCase):
    def test_wav_headers_and_volume_scaling(self) -> None:
        p = ROOT / "assets" / "sounds" / "meow_press.wav"
        self.assertTrue(p.is_file())
        raw = p.read_bytes()
        with wave.open(io.BytesIO(raw), "rb") as wf:
            self.assertEqual(wf.getnchannels(), 1)
            self.assertEqual(wf.getsampwidth(), 2)
            self.assertGreater(wf.getnframes(), 100)

        half = sounds.scale_wav_bytes(raw, 0.5)
        with wave.open(io.BytesIO(half), "rb") as wf:
            self.assertEqual(wf.getnchannels(), 1)
            self.assertGreater(wf.getnframes(), 100)

        zero = sounds.scale_wav_bytes(raw, 0.0)
        with wave.open(io.BytesIO(zero), "rb") as wf:
            frames = wf.readframes(wf.getnframes())
            self.assertTrue(all(b == 0 for b in frames))


class TestLedger(unittest.TestCase):
    def test_deepseek_currency_selection(self) -> None:
        infos = [
            {"currency": "USD", "total_balance": "10.00"},
            {"currency": "CNY", "total_balance": "0.00"},
        ]
        self.assertEqual(ledger.select_deepseek_balance(infos), (10.0, "USD"))

        infos2 = [
            {"currency": "USD", "total_balance": "50.00"},
            {"currency": "CNY", "total_balance": "12.34"},
        ]
        self.assertEqual(ledger.select_deepseek_balance(infos2), (12.34, "CNY"))

        infos3 = [
            {"currency": "USD", "total_balance": "0.00"},
            {"currency": "CNY", "total_balance": "0.00"},
        ]
        self.assertEqual(ledger.select_deepseek_balance(infos3), (0.0, "CNY"))

    def test_transcript_ingestion_dedup_and_rollover(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            td = Path(tmp)
            tp = td / "transcript.jsonl"
            today = ledger.local_today_str()
            lines = [
                json.dumps({"step_index": 0, "source": "USER", "content": "hi"}),
                json.dumps({
                    "step_index": 1,
                    "source": "MODEL",
                    "model": "gemini-4-neon-high",
                    "input_tokens": 10000,
                    "cache_read_tokens": 4000,
                    "output_tokens": 500,
                    "created_at": f"{today}T01:00:00Z",
                }),
                json.dumps({
                    "step_index": 2,
                    "source": "MODEL",
                    "model": "gemini-4-neon-high",
                    "input_tokens": 2000,
                    "cache_read_tokens": 0,
                    "output_tokens": 100,
                    "created_at": f"{today}T01:01:00Z",
                }),
            ]
            tp.write_text("\n".join(lines), encoding="utf-8")

            with (
                mock.patch.object(ledger, "LEDGER_PATH", td / "ledger.json"),
                mock.patch.object(ledger, "CURSORS_PATH", td / "cursors.json"),
                mock.patch.object(ledger, "ensure_data_dir", lambda: td),
            ):
                r1 = ledger.ingest_transcript_delta(tp, conversation_id="conv-1", record_turn=True)
                self.assertEqual(r1["added_steps"], 2)
                self.assertEqual(r1["ledger"]["today"]["total_tokens"], 16600)
                self.assertEqual(r1["ledger"]["today"]["turns"], 1)
                self.assertGreater(r1["ledger"]["today"]["est_usd"], 0.0)

                # Re-ingest MUST deduplicate strictly
                r2 = ledger.ingest_transcript_delta(tp, conversation_id="conv-1", record_turn=True)
                self.assertEqual(r2["added_steps"], 0)
                self.assertIsNone(r2["turn"])
                self.assertEqual(r2["ledger"]["today"]["total_tokens"], 16600)

                # Test rollover to next day
                led = r2["ledger"]
                led["today"]["date"] = "2020-01-01"
                changed = ledger.rollover_ledger(led, today)
                self.assertTrue(changed)
                self.assertEqual(led["today"]["date"], today)
                self.assertEqual(led["today"]["total_tokens"], 0)
                self.assertEqual(len(led["history"]), 1)
                self.assertEqual(led["history"][0]["date"], "2020-01-01")

    def test_extract_json_dot_path(self) -> None:
        sample = {"data": {"credits": [{"bal": 42.5}]}}
        self.assertEqual(ledger.extract_json_dot_path(sample, "data.credits.0.bal"), 42.5)
        self.assertIsNone(ledger.extract_json_dot_path(sample, "data.missing"))


class TestHookBridge(unittest.TestCase):
    def test_hook_bridge_contract(self) -> None:
        script = ROOT / "hooks" / "hook_bridge.py"
        for bad_input in ("", "not json", json.dumps({"hookEventName": "SessionStart"})):
            proc = subprocess.run(
                [sys.executable, str(script)],
                input=bad_input,
                text=True,
                capture_output=True,
                timeout=5,
            )
            self.assertEqual(proc.returncode, 0)
            self.assertEqual(json.loads(proc.stdout.strip()), {})


class TestDpiAndClamping(unittest.TestCase):
    def test_physical_rect_to_logical(self) -> None:
        self.assertEqual(win_follow.physical_rect_to_logical((31, 6, 1014, 1156), 1.25), (25, 5, 811, 925))
        self.assertEqual(win_follow.physical_rect_to_logical((0, 0, 1920, 1080), 1.0), (0, 0, 1920, 1080))
        self.assertEqual(win_follow.physical_rect_to_logical((100, 200, 500, 600), 0.0), (100, 200, 500, 600))


class TestHeadlessGUI(unittest.TestCase):
    def test_widget_and_settings_offscreen(self) -> None:
        env = dict(os.environ)
        env["QT_QPA_PLATFORM"] = "offscreen"
        code = (
            "import sys; sys.path.insert(0, r'" + str(ROOT) + "'); "
            "from PySide6.QtWidgets import QApplication; "
            "from widget.main import GeminiCatWidget, should_show_in_follow_mode; "
            "assert should_show_in_follow_mode(True, False, False, False, False, False, False) is False; "
            "assert should_show_in_follow_mode(True, False, True, False, False, False, False) is True; "
            "assert should_show_in_follow_mode(True, False, False, True, False, False, False) is True; "
            "assert should_show_in_follow_mode(True, True, True, False, False, False, False) is False; "
            "assert should_show_in_follow_mode(False, False, False, False, False, False, True) is True; "
            "app = QApplication([]); "
            "w = GeminiCatWidget(start_server=False, register_hotkey=False); "
            "w.show_today_stat(animate_roll=False); "
            "w.show_random_quote(); "
            "assert w.bubble.badge == '', f'unexpected badge: {w.bubble.badge}'; "
            "w.show_turn_end_bubble({'total_tokens': 5000, 'input_tokens': 4000, 'cache_read_tokens': 1000, 'est_usd': 0.01, 'model': 'gemini-4-neon-high'}); "
            "pt = w._compute_anchor_pos((25, 5, 811, 9999)); "
            "from PySide6.QtGui import QGuiApplication; g = QGuiApplication.primaryScreen().availableGeometry(); "
            "assert g.left() <= pt.x() <= g.right() and g.top() <= pt.y() + w.height() - 1 <= g.bottom(), f'out of screen: {pt} vs {g}'; "
            "w.open_settings(); "
            "assert w._settings_dlg is not None; "
            "print('GUI_OK')"
        )
        proc = subprocess.run([sys.executable, "-c", code], env=env, text=True, capture_output=True, timeout=15)
        self.assertEqual(proc.returncode, 0, f"stderr: {proc.stderr}")
        self.assertIn("GUI_OK", proc.stdout)


if __name__ == "__main__":
    unittest.main()
