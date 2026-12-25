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

from widget import ledger, media_watch, paths, pet_states, quotes, sounds, win_follow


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

    def test_pixel_hakimi_png_and_gif(self) -> None:
        png_path = ROOT / "assets" / "pixel-hakimi.png"
        gif_path = ROOT / "assets" / "pixel-hakimi.gif"
        self.assertTrue(png_path.is_file(), "pixel-hakimi.png missing")
        self.assertTrue(gif_path.is_file(), "pixel-hakimi.gif missing")

        with Image.open(png_path) as raw_png:
            png = raw_png.convert("RGBA")
            self.assertEqual(png.size, (256, 256))
            for cx, cy in ((0, 0), (255, 0), (0, 255), (255, 255)):
                self.assertEqual(png.getpixel((cx, cy))[3], 0, f"png corner {(cx, cy)} not transparent")
            self.assertEqual(png.getpixel((128, 128))[3], 255)

        with Image.open(gif_path) as gif:
            self.assertEqual(gif.size, (256, 256))
            self.assertGreaterEqual(getattr(gif, "n_frames", 1), 4)
            for i in range(gif.n_frames):
                gif.seek(i)
                frame = gif.convert("RGBA")
                self.assertEqual(frame.getpixel((0, 0))[3], 0, f"gif frame {i} corner not transparent")

    def test_pixel_hakimi_state_pack(self) -> None:
        sdir = ROOT / "assets" / "pixel-hakimi"
        mf_path = sdir / "manifest.json"
        self.assertTrue(mf_path.is_file(), "assets/pixel-hakimi/manifest.json missing")
        mf = json.loads(mf_path.read_text(encoding="utf-8"))
        for state in pet_states.PIXEL_STATE_NAMES:
            self.assertIn(state, mf.get("states", {}), f"missing state {state} in manifest")
            gpath = sdir / mf["states"][state]
            self.assertTrue(gpath.is_file(), f"missing state gif: {gpath}")
            with Image.open(gpath) as gif:
                self.assertEqual(gif.size, (256, 256), f"{state} size mismatch")
                self.assertGreaterEqual(getattr(gif, "n_frames", 1), 4, f"{state} too few frames")
                for i in range(gif.n_frames):
                    gif.seek(i)
                    frame = gif.convert("RGBA")
                    self.assertEqual(frame.getpixel((0, 0))[3], 0, f"{state} frame {i} corner not transparent")


class TestPetStates(unittest.TestCase):
    def test_manifest_hit_zone_and_patrol(self) -> None:
        mf = pet_states.load_pixel_manifest(ROOT / "assets" / "pixel-hakimi")
        self.assertEqual(mf["canvas"], [256, 256])
        self.assertEqual(pet_states.hit_zone(100, 60, 0, 0, 148, 148, False, mf), "head")
        self.assertEqual(pet_states.hit_zone(74, 120, 0, 0, 148, 148, True, mf), "body")
        self.assertEqual(pet_states.hit_zone(-5, 60, 0, 0, 148, 148, False, mf), "none")
        tgt = pet_states.choose_patrol_target(200.0, 8.0, 700.0)
        self.assertTrue(8.0 <= tgt <= 700.0)
        self.assertGreaterEqual(abs(tgt - 200.0), 90.0)
        nx, pdir, arrived = pet_states.step_patrol_x(100.0, 200.0, 100.0, 0.25)
        self.assertAlmostEqual(nx, 125.0)
        self.assertEqual(pdir, 1)
        self.assertFalse(arrived)
        nx2, pdir2, arrived2 = pet_states.step_patrol_x(195.0, 200.0, 100.0, 0.25)
        self.assertAlmostEqual(nx2, 200.0)
        self.assertEqual(pdir2, 1)
        self.assertTrue(arrived2)
        tx, ty = pet_states.choose_patrol_target_2d(400.0, 300.0, 8.0, 1200.0, 42.0, 800.0)
        self.assertTrue(8.0 <= tx <= 1200.0 and 42.0 <= ty <= 800.0)
        self.assertGreaterEqual((tx - 400.0) ** 2 + (ty - 300.0) ** 2, 160.0 ** 2)
        sx, sy, sdir, sarr = pet_states.step_patrol_2d(100.0, 100.0, 130.0, 140.0, 100.0, 0.25)
        self.assertAlmostEqual(sx, 115.0)
        self.assertAlmostEqual(sy, 120.0)
        self.assertEqual(sdir, 1)
        self.assertFalse(sarr)
        sx2, sy2, sdir2, sarr2 = pet_states.step_patrol_2d(125.0, 136.0, 130.0, 140.0, 100.0, 0.25)
        self.assertAlmostEqual(sx2, 130.0)
        self.assertAlmostEqual(sy2, 140.0)
        self.assertEqual(sdir2, 1)
        self.assertTrue(sarr2)


class TestMediaWatch(unittest.TestCase):
    def test_app_mapping_scoring_and_listen_spot(self) -> None:
        self.assertIn("msedge.exe", media_watch.app_id_to_process_names("MSEdge"))
        self.assertIn("cloudmusic.exe", media_watch.app_id_to_process_names("NetEaseCloudMusic"))
        pip_sc = media_watch.score_music_window(
            "msedge.exe", "画中画", (22, 74, 656, 431), (1536, 912), ("msedge.exe",), "Live in live"
        )
        self.assertGreaterEqual(pip_sc, 100)
        full_sc = media_watch.score_music_window(
            "msedge.exe", "Bilibili", (0, 0, 1536, 912), (1536, 912), ("msedge.exe",), "Live in live"
        )
        self.assertEqual(full_sc, 0)
        ox_r, oy_r, flip_r = media_watch.compute_listen_spot((22, 74, 656, 431), (0, 0, 1536, 912), 148, 148)
        self.assertGreaterEqual(ox_r, 648)
        self.assertFalse(flip_r)
        self.assertTrue(42.0 <= oy_r <= 912 - 148)
        ox_l, _oy_l, flip_l = media_watch.compute_listen_spot((900, 100, 1520, 450), (0, 0, 1536, 912), 148, 148)
        self.assertLessEqual(ox_l + 148, 908)
        self.assertTrue(flip_l)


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

    def test_burn_tiers_and_party_quote(self) -> None:
        t0 = quotes.get_burn_tier(0)
        t1 = quotes.get_burn_tier(100_000)
        t2 = quotes.get_burn_tier(500_000)
        t3 = quotes.get_burn_tier(1_500_000)
        t4 = quotes.get_burn_tier(5_000_000)
        self.assertEqual(len({t0[0], t1[0], t2[0], t3[0], t4[0]}), 5)
        self.assertTrue(quotes.pick_party_quote(100_000))
        combo_msg = quotes.pick_party_quote(100_000, combo_count=5)
        self.assertTrue(combo_msg)

    def test_interaction_quotes(self) -> None:
        self.assertGreaterEqual(len(quotes.INTERACTION_QUOTES), 6)
        for kind, pool in quotes.INTERACTION_QUOTES.items():
            first = quotes.pick_interaction_quote(kind)
            self.assertIn(first, pool)
            for _ in range(8):
                nxt = quotes.pick_interaction_quote(kind, last_text=first)
                self.assertIn(nxt, pool)
                if len(pool) > 1:
                    self.assertNotEqual(nxt, first)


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

    def test_scaled_cache(self) -> None:
        player = sounds.SoundPlayer()
        with mock.patch.object(sounds, "winsound", None):
            # Populate cache directly via helper + verify clear_cache resets both
            player._raw_cache["k"] = b"raw"
            player._scaled_cache[("k", 50)] = b"scaled"
            player.clear_cache()
            self.assertEqual(player._raw_cache, {})
            self.assertEqual(player._scaled_cache, {})

        if sounds.winsound is not None:
            player = sounds.SoundPlayer()
            with (
                mock.patch.object(sounds, "scale_wav_bytes", wraps=sounds.scale_wav_bytes) as spy_scale,
                mock.patch.object(sounds.winsound, "PlaySound"),
            ):
                self.assertTrue(player.play("turn_done", volume=0.5, enabled=True))
                player._last_play_ts = 0.0
                self.assertTrue(player.play("turn_done", volume=0.5, enabled=True))
                self.assertEqual(spy_scale.call_count, 1)
                player.clear_cache()
                self.assertEqual(player._scaled_cache, {})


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

    def test_pending_turn_accumulates_across_post_invocation_and_stop(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            td = Path(tmp)
            tp = td / "transcript.jsonl"
            today = ledger.local_today_str()
            step1 = json.dumps({
                "step_index": 1,
                "source": "MODEL",
                "model": "gemini-4-neon-high",
                "input_tokens": 1000,
                "cache_read_tokens": 500,
                "output_tokens": 200,
                "created_at": f"{today}T02:00:00Z",
            })
            step2 = json.dumps({
                "step_index": 2,
                "source": "MODEL",
                "model": "gemini-4-neon-high",
                "input_tokens": 400,
                "cache_read_tokens": 100,
                "output_tokens": 100,
                "created_at": f"{today}T02:00:05Z",
            })
            tp.write_text(step1 + "\n", encoding="utf-8")

            with (
                mock.patch.object(ledger, "LEDGER_PATH", td / "ledger.json"),
                mock.patch.object(ledger, "CURSORS_PATH", td / "cursors.json"),
                mock.patch.object(ledger, "LEDGER_LOCK_PATH", td / ".ledger.lock"),
                mock.patch.object(ledger, "ensure_data_dir", lambda: td),
            ):
                # PostInvocation ingests step 1 without closing the turn
                r_mid = ledger.ingest_transcript_delta(tp, conversation_id="conv-p", record_turn=False)
                self.assertEqual(r_mid["added_steps"], 1)
                self.assertIsNone(r_mid["turn"])
                self.assertEqual(r_mid["ledger"]["today"]["turns"], 0)
                self.assertIn("conv-p", r_mid["ledger"]["pending_turns"])

                # Stop with 0 new steps still emits full turn summary from pending_turns
                r_stop0 = ledger.ingest_transcript_delta(tp, conversation_id="conv-p", record_turn=True)
                self.assertEqual(r_stop0["added_steps"], 0)
                self.assertIsNotNone(r_stop0["turn"])
                self.assertEqual(r_stop0["turn"]["total_tokens"], 1700)
                self.assertEqual(r_stop0["turn"]["steps"], 1)
                self.assertEqual(r_stop0["ledger"]["today"]["turns"], 1)
                self.assertEqual(r_stop0["ledger"]["today"]["total_tokens"], 1700)
                self.assertNotIn("conv-p", r_stop0["ledger"]["pending_turns"])

                # Second turn: PostInvocation gets step 2, then Stop gets step 3
                step3 = json.dumps({
                    "step_index": 3,
                    "source": "MODEL",
                    "model": "gemini-4-neon-high",
                    "input_tokens": 300,
                    "cache_read_tokens": 0,
                    "output_tokens": 50,
                    "created_at": f"{today}T02:01:05Z",
                })
                tp.write_text("\n".join([step1, step2]) + "\n", encoding="utf-8")
                ledger.ingest_transcript_delta(tp, conversation_id="conv-p", record_turn=False)
                tp.write_text("\n".join([step1, step2, step3]) + "\n", encoding="utf-8")
                r_stop1 = ledger.ingest_transcript_delta(tp, conversation_id="conv-p", record_turn=True)
                self.assertEqual(r_stop1["added_steps"], 1)
                self.assertEqual(r_stop1["turn"]["total_tokens"], 950)
                self.assertEqual(r_stop1["turn"]["steps"], 2)
                self.assertEqual(r_stop1["ledger"]["today"]["turns"], 2)
                self.assertEqual(r_stop1["ledger"]["today"]["total_tokens"], 2650)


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

    def test_zorder_action_computation(self) -> None:
        ov = 900
        # Already between host and visible window (Gemini=200) -> noop
        self.assertEqual(win_follow.compute_zorder_action([(101, False, False), (ov, True, False), (200, True, False)], ov), ("noop", 0))
        # Behind host with only hidden IME + topmost above host -> hwnd_top
        self.assertEqual(win_follow.compute_zorder_action([(101, False, False), (102, True, True)], ov), ("hwnd_top", 0))
        # Behind host with visible Gemini above host -> insert directly below Gemini
        self.assertEqual(win_follow.compute_zorder_action([(101, False, False), (200, True, False)], ov), ("insert_after", 200))
        # Accidentally above visible Gemini -> tuck back below Gemini (still above host)
        self.assertEqual(win_follow.compute_zorder_action([(200, True, False), (ov, True, False)], ov), ("insert_after", 200))


class TestHeadlessGUI(unittest.TestCase):
    def test_widget_and_settings_offscreen(self) -> None:
        env = dict(os.environ)
        env["QT_QPA_PLATFORM"] = "offscreen"
        code = (
            "import sys; sys.path.insert(0, r'" + str(ROOT) + "'); "
            "from PySide6.QtWidgets import QApplication; "
            "from widget.main import GeminiCatWidget, should_show_in_follow_mode, compute_snap_decision; "
            "assert should_show_in_follow_mode(True, False, False, False, False, False, False) is True; "
            "assert should_show_in_follow_mode(True, False, True, False, False, False, False) is True; "
            "assert should_show_in_follow_mode(True, False, False, True, False, False, False) is True; "
            "assert should_show_in_follow_mode(True, True, False, False, False, False, False) is False; "
            "assert should_show_in_follow_mode(False, False, False, False, False, False, False) is False; "
            "assert should_show_in_follow_mode(False, False, False, False, False, False, True) is True; "
            "assert compute_snap_decision((30, 600, 178, 748), (0, 0, 1000, 800))[:2] == ('left', 'bottom'); "
            "assert compute_snap_decision((820, 40, 968, 188), (0, 0, 1000, 800))[:2] == ('right', 'top'); "
            "assert compute_snap_decision((400, 350, 548, 498), (0, 0, 1000, 800))[:2] == ('none', 'none'); "
            "app = QApplication([]); "
            "import widget.main as wm; "
            "wm.save_config = lambda _c: None; "
            "w = GeminiCatWidget(start_server=False, register_hotkey=False, start_media_watch=False); "
            "w.cfg['snap_h'] = 'left'; w._flipped = True; "
            "lp = w._compute_anchor_pos((20, 10, 700, 500)); "
            "assert abs((lp.x() + w._mascot_rect().left()) - 28) <= 2, f'left align off: {lp} {w._mascot_rect()}'; "
            "w.cfg['snap_h'] = 'right'; w._flipped = False; "
            "rp = w._compute_anchor_pos((20, 10, 700, 500)); "
            "assert abs((rp.x() + w._mascot_rect().right()) - 692) <= 2, f'right align off: {rp} {w._mascot_rect()}'; "
            "w.cfg['turn_bubble_close_sec'] = 6; "
            "w.show_today_stat(animate_roll=False); "
            "assert w._turn_close_timer.isActive(), 'today stat did not arm auto-close'; "
            "w.show_today_stat(animate_roll=False, arm_close=False); "
            "assert w._turn_close_timer.isActive(), 'arm_close=False stopped active timer'; "
            "w._turn_close_timer.stop(); "
            "w.show_today_stat(animate_roll=False, arm_close=False); "
            "assert not w._turn_close_timer.isActive(), 'arm_close=False re-armed stopped timer'; "
            "w.show_last_turn_stat(); "
            "assert w._turn_close_timer.isActive(), 'last turn stat did not arm auto-close'; "
            "w.show_quota_or_api(); "
            "assert w._turn_close_timer.isActive(), 'quota stat did not arm auto-close'; "
            "w.show_random_quote(); "
            "assert w._turn_close_timer.isActive(), 'random quote did not arm auto-close'; "
            "assert w.bubble.badge == '', f'unexpected badge: {w.bubble.badge}'; "
            "w._on_turn_bubble_timeout(); "
            "assert not w.bubble.visible and w._cycle_idx == -1, 'bubble timeout did not close'; "
            "w.show_turn_end_bubble({'total_tokens': 5000, 'input_tokens': 4000, 'cache_read_tokens': 1000, 'est_usd': 0.01, 'model': 'gemini-4-neon-high'}); "
            "w.cfg['turn_bubble_close_sec'] = 0; "
            "w.show_welcome_bubble('hi'); "
            "assert w._turn_close_timer.isActive(); "
            "w.show_today_stat(animate_roll=False); "
            "assert not w._turn_close_timer.isActive(), 'timer was not cancelled when turn_bubble_close_sec=0'; "
            "w.cfg['turn_bubble_close_sec'] = 6; "
            "w.set_mascot_preset('pixel_mini'); "
            "assert w._is_pixel_mascot is True and w._mascot_movie is not None; "
            "assert len(w._pixel_movies) == 8, f'expected 8 pixel states, got {len(w._pixel_movies)}'; "
            "w.set_mascot_preset('default'); "
            "assert w._is_pixel_mascot is False; "
            "w.show_party_bubble(combo_count=5); "
            "assert w.bubble.mode == 'party' and len(w._particles) > 0; "
            "w.enterEvent(None); "
            "assert w._hovered is True; "
            "w.leaveEvent(None); "
            "assert w._hovered is True and w._hover_leave_timer.isActive(); "
            "w._status['last_turn'] = {'total_tokens': 3120000, 'input_tokens': 3000000, 'cache_read_tokens': 120000, 'est_usd': 1.24, 'model': 'gemini-helium-xhigh'}; "
            "w.show_last_turn_stat(); "
            "assert w.grab().size() == w.size(); "
            "import tempfile; from pathlib import Path; "
            "td = tempfile.TemporaryDirectory(); "
            "sc = Path(td.name) / 'miniforge3' / 'Scripts'; sc.mkdir(parents=True); "
            "fake_py = sc.parent / ('pythonw.exe' if sys.platform == 'win32' else 'python3'); fake_py.write_bytes(b''); "
            "cands = wm._iter_python_candidates(env_path=str(sc), prefer_windowless=True); "
            "assert fake_py.resolve() in [c.resolve() for c in cands], f'missing candidate: {cands}'; "
            "td.cleanup(); "
            "pt = w._compute_anchor_pos((25, 5, 811, 9999)); "
            "from PySide6.QtGui import QGuiApplication; g = QGuiApplication.primaryScreen().availableGeometry(); "
            "assert g.left() <= pt.x() <= g.right() and g.top() <= pt.y() + w.height() - 1 <= g.bottom(), f'out of screen: {pt} vs {g}'; "
            "w.open_settings(); "
            "assert w._settings_dlg is not None; "
            "import time; "
            "from PySide6.QtCore import QEvent, QPoint, QPointF, Qt; "
            "from PySide6.QtGui import QMouseEvent, QWheelEvent; "
            "import widget.quotes as wq; "
            "w.cfg['sound_enabled'] = False; "
            "w.cfg['bubble_enabled'] = True; "
            "w.set_mascot_preset('pixel_mini'); "
            "mr = w._mascot_rect(); "
            "mc = mr.center(); "
            "g0 = w.mapToGlobal(mc.toPoint()); "
            "w.mousePressEvent(QMouseEvent(QEvent.Type.MouseButtonPress, mc, QPointF(g0), Qt.LeftButton, Qt.LeftButton, Qt.NoModifier)); "
            "assert w._pressed_on_mascot is True; "
            "w.mouseMoveEvent(QMouseEvent(QEvent.Type.MouseMove, mc, QPointF(g0.x() + 25, g0.y()), Qt.NoButton, Qt.LeftButton, Qt.NoModifier)); "
            "assert w._anim_state == 'drag', f'expected drag state, got {w._anim_state}'; "
            "[w.mouseMoveEvent(QMouseEvent(QEvent.Type.MouseMove, mc, QPointF(g0.x() + dx, g0.y()), Qt.NoButton, Qt.LeftButton, Qt.NoModifier)) for dx in (-25, 25, -25, 25, -25)]; "
            "assert w._dragging is True; "
            "assert w._dizzy_until > time.monotonic(), 'shake did not trigger dizzy'; "
            "assert w.bubble.quote_text in wq.DRAG_DIZZY_QUOTES, f'unexpected dizzy quote: {w.bubble.quote_text}'; "
            "[w._tick_anim() for _ in range(4)]; "
            "assert abs(w._tilt_deg) > 0.1, f'tilt stayed zero: {w._tilt_deg}'; "
            "assert w.grab().size() == w.size(); "
            "w.mouseReleaseEvent(QMouseEvent(QEvent.Type.MouseButtonRelease, mc, QPointF(g0), Qt.LeftButton, Qt.NoButton, Qt.NoModifier)); "
            "assert w._dragging is False; "
            "w._dizzy_until = 0.0; w.bubble.visible = False; w.bubble.cost_bubble_active = False; w._particles.clear(); "
            "head_y = mr.top() + mr.height() * 0.30; "
            "[w.mouseMoveEvent(QMouseEvent(QEvent.Type.MouseMove, QPointF(mc.x() + off, head_y), QPointF(w.mapToGlobal(QPoint(int(mc.x() + off), int(head_y)))), Qt.NoButton, Qt.NoButton, Qt.NoModifier)) for off in (-30, 30, -30, 30, -30)]; "
            "assert any(pt['kind'] == 'heart' for pt in w._particles), 'head pat spawned no hearts'; "
            "assert w.bubble.quote_text in wq.HEAD_PAT_QUOTES, f'unexpected head pat quote: {w.bubble.quote_text}'; "
            "assert w._anim_state == 'click_shy', f'expected click_shy, got {w._anim_state}'; "
            "w._click_times.clear(); w.bubble.cost_bubble_active = False; "
            "w.mouseDoubleClickEvent(QMouseEvent(QEvent.Type.MouseButtonDblClick, mc, QPointF(g0), Qt.LeftButton, Qt.LeftButton, Qt.NoModifier)); "
            "assert w._hop_vy < 0.0 and len(w._click_times) == 1; "
            "assert w.bubble.quote_text in wq.DOUBLE_CLICK_QUOTES; "
            "assert w._anim_state == 'click_happy', f'expected click_happy, got {w._anim_state}'; "
            "body_pt = QPointF(mc.x(), mr.top() + mr.height() * 0.80); "
            "w.mouseDoubleClickEvent(QMouseEvent(QEvent.Type.MouseButtonDblClick, body_pt, QPointF(w.mapToGlobal(body_pt.toPoint())), Qt.LeftButton, Qt.LeftButton, Qt.NoModifier)); "
            "assert w._anim_state == 'click_tsundere', f'expected click_tsundere, got {w._anim_state}'; "
            "assert w.bubble.quote_text in wq.BODY_POKE_QUOTES; "
            "[w._tick_anim() for _ in range(30)]; "
            "assert w._hop_y == 0.0 and w._hop_vy == 0.0, f'hop did not land: {w._hop_y} {w._hop_vy}'; "
            "w._on_command('state', {'state': 'turn', 'duration': 2.0}); "
            "assert w._anim_state == 'turn' and w.grab().size() == w.size(); "
            "w.show(); w._hovered = False; w.bubble.visible = False; w._dizzy_until = 0.0; w._thinking_until = 0.0; "
            "w.cfg['follow_mode'] = 'desktop'; "
            "w._toggle_patrol(True); "
            "assert w._anim_state == 'move', f'expected immediate move on patrol enable, got {w._anim_state}'; "
            "old_off = (w._patrol_offset_x, w._patrol_offset_y); "
            "w._patrol_last_tick_ts = time.monotonic() - 0.08; w._tick_anim(); "
            "w._patrol_last_tick_ts = time.monotonic() - 0.08; w._tick_anim(); "
            "assert w._anim_state == 'move' and (w._patrol_offset_x != old_off[0] or w._patrol_offset_y != old_off[1]), f'2d patrol did not move: {old_off} -> {(w._patrol_offset_x, w._patrol_offset_y)}'; "
            "w._hovered = True; w._tick_anim(); "
            "assert w._anim_state == 'idle', f'hover did not pause move state: {w._anim_state}'; "
            "w._hovered = False; "
            "w.reset_position(); "
            "assert w._patrol_offset_x is None and w._patrol_offset_y is None; "
            "w._toggle_patrol(False); "
            "w.cfg['music_react_enabled'] = True; w.cfg['follow_mode'] = 'desktop'; w._music_reapproach_after = 0.0; "
            "w._hovered = False; w.bubble.visible = False; w._particles.clear(); "
            "w._on_media_updated({'playing': True, 'app': 'MSEdge', 'title': 'Test Song', 'artist': 'Artist', 'window': {'hwnd': 1, 'title': '画中画', 'proc': 'msedge.exe', 'rect': [22, 74, 656, 431]}}); "
            "w._toggle_patrol(True); w.bubble.visible = False; w._patrol_offset_x = 1200.0; w._patrol_offset_y = 600.0; "
            "w._patrol_last_tick_ts = time.monotonic() - 0.08; w._tick_anim(); "
            "assert w._anim_state == 'move' and w._patrol_offset_x < 1200.0, f'did not walk toward music: {w._anim_state} {w._patrol_offset_x}'; "
            "import widget.media_watch as mw; "
            "tx, ty, _ = mw.compute_listen_spot([22, 74, 656, 431], w._target_bounds()[:4], w._mascot_rect().width(), w._mascot_rect().height()); "
            "w._patrol_offset_x = tx; w._patrol_offset_y = ty; w.bubble.visible = False; "
            "w._music_note_ts = 0.0; w._tick_anim(); "
            "assert w._anim_state == 'listen', f'did not enter listen on arrival: {w._anim_state}'; "
            "assert any(pt['kind'] == 'note' for pt in w._particles), 'listen spawned no music note particle'; "
            "assert w.grab().size() == w.size(); "
            "w._on_media_updated({'playing': False, 'app': '', 'title': '', 'artist': '', 'window': None}); "
            "assert w._anim_state == 'idle', f'did not stop listening: {w._anim_state}'; "
            "w._toggle_patrol(False); w.bubble.visible = True; w.bubble.cost_bubble_active = False; w._anim_state = 'idle'; w._anim_state_until = 0.0; "
            "w._on_media_updated({'playing': True, 'app': 'MSEdge', 'title': 'Stay Song', 'artist': '', 'window': None}); "
            "w._tick_anim(); "
            "assert w._anim_state == 'listen', f'did not listen in place with open bubble when patrol off: {w._anim_state}'; "
            "w._on_media_updated({'playing': False, 'app': '', 'title': '', 'artist': '', 'window': None}); "
            "assert w._hop_y == 0.0 and w._hop_vy == 0.0, f'hop did not land: {w._hop_y} {w._hop_vy}'; "
            "old_scale = w._scale(); "
            "w.wheelEvent(QWheelEvent(mc, QPointF(g0), QPoint(0, 0), QPoint(0, 120), Qt.NoButton, Qt.ControlModifier, Qt.NoScrollPhase, False)); "
            "assert abs(w._scale() - min(2.2, round(old_scale + 0.1, 2))) < 1e-6, f'ctrl wheel scale mismatch: {old_scale} -> {w._scale()}'; "
            "mc = w._mascot_rect().center(); g0 = w.mapToGlobal(mc.toPoint()); "
            "w.show_today_stat(animate_roll=False); "
            "w.wheelEvent(QWheelEvent(mc, QPointF(g0), QPoint(0, 0), QPoint(0, -120), Qt.NoButton, Qt.NoModifier, Qt.NoScrollPhase, False)); "
            "assert w.bubble.visible and w._cycle_idx == 1, f'wheel cycle failed: {w._cycle_idx}'; "
            "w.bubble.visible = False; w._hop_vy = 0.0; "
            "w.wheelEvent(QWheelEvent(mc, QPointF(g0), QPoint(0, 0), QPoint(0, 120), Qt.NoButton, Qt.NoModifier, Qt.NoScrollPhase, False)); "
            "assert w._hop_vy < 0.0, 'plain wheel over mascot did not hop'; "
            "print('GUI_OK')"
        )
        proc = subprocess.run([sys.executable, "-c", code], env=env, text=True, capture_output=True, timeout=15)
        self.assertEqual(proc.returncode, 0, f"stderr: {proc.stderr}")
        self.assertIn("GUI_OK", proc.stdout)


if __name__ == "__main__":
    unittest.main()
