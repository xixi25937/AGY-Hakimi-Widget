"""Starry-lavender settings & usage ledger dialog (5 tabs)."""

from __future__ import annotations

import json
import subprocess
import sys
import threading
from pathlib import Path
from typing import Any, Callable

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QListWidget,
    QMessageBox,
    QPushButton,
    QSlider,
    QSpinBox,
    QTabWidget,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from .ledger import fetch_api_balance, load_ledger
from .paths import CUSTOM_QUOTES_PATH, LOGO_PATH, read_json, write_json_atomic
from .quotes import CATEGORY_LABELS
from .sounds import SOUND_PRESETS, SoundPlayer

DIALOG_STYLE = """
QDialog {
    background-color: #F7F5FF;
    color: #2B2158;
    font-family: "Microsoft YaHei UI", "Segoe UI", sans-serif;
    font-size: 12px;
}
QTabWidget::pane {
    border: 1.5px solid #D9D1F5;
    border-radius: 10px;
    background: #FFFFFF;
    padding: 8px;
}
QTabBar::tab {
    background: #ECE7FF;
    color: #4D3F8C;
    padding: 7px 14px;
    margin-right: 4px;
    border-top-left-radius: 8px;
    border-top-right-radius: 8px;
    font-weight: bold;
}
QTabBar::tab:selected {
    background: #FFFFFF;
    color: #2B2158;
    border: 1.5px solid #D9D1F5;
    border-bottom: none;
}
QGroupBox {
    border: 1px solid #E1DAF7;
    border-radius: 8px;
    margin-top: 10px;
    padding: 10px;
    font-weight: bold;
    color: #4A3A94;
}
QGroupBox::title {
    subcontrol-origin: margin;
    left: 10px;
    padding: 0 5px;
}
QPushButton {
    background-color: #6B53D6;
    color: #FFFFFF;
    border: none;
    border-radius: 6px;
    padding: 6px 12px;
    font-weight: bold;
}
QPushButton:hover {
    background-color: #5A42C4;
}
QPushButton#secondary {
    background-color: #EFEAFF;
    color: #46358C;
    border: 1px solid #D5CBF7;
}
QPushButton#secondary:hover {
    background-color: #E3DCFF;
}
QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox, QListWidget {
    background: #FFFFFF;
    border: 1px solid #CFC5F2;
    border-radius: 6px;
    padding: 4px 6px;
    color: #2B2158;
}
QTableWidget {
    border: 1px solid #E1DAF7;
    border-radius: 6px;
    gridline-color: #EFEAFF;
    selection-background-color: #ECE7FF;
    selection-color: #2B2158;
}
QHeaderView::section {
    background: #F1EDFF;
    color: #46358C;
    border: none;
    border-bottom: 1px solid #D9D1F5;
    padding: 4px;
    font-weight: bold;
}
QLabel#kpiValue {
    font-size: 18px;
    font-weight: bold;
    color: #4C34B5;
}
QLabel#kpiLabel {
    font-size: 11px;
    color: #74699C;
}
"""


def _fmt_tok(n: int) -> str:
    if n >= 1_000_000:
        return f"{n / 1_000_000:.2f}M"
    if n >= 1_000:
        return f"{n / 1_000:.1f}K"
    return str(int(n))


class SettingsDialog(QDialog):
    _api_test_done = Signal(dict)

    def __init__(
        self,
        cfg: dict[str, Any],
        sound_player: SoundPlayer,
        on_config_changed: Callable[[dict[str, Any]], None],
        on_reset_position: Callable[[], None],
        on_show_quote: Callable[[], None],
        on_refresh_all: Callable[[], None],
        get_agy_status: Callable[[], dict[str, Any]],
        get_api_status: Callable[[], dict[str, Any]],
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.cfg = cfg
        self.sound_player = sound_player
        self.on_config_changed = on_config_changed
        self.on_reset_position = on_reset_position
        self.on_show_quote = on_show_quote
        self.on_refresh_all = on_refresh_all
        self.get_agy_status = get_agy_status
        self.get_api_status = get_api_status

        self.setWindowTitle("AGY 哈基米猫娘挂件 · 设置与账本")
        if LOGO_PATH.is_file():
            self.setWindowIcon(QIcon(str(LOGO_PATH)))
        self.resize(680, 560)
        self.setStyleSheet(DIALOG_STYLE)

        root = QVBoxLayout(self)
        self.tabs = QTabWidget()
        root.addWidget(self.tabs)

        self.tabs.addTab(self._build_overview_tab(), "概览与账本")
        self.tabs.addTab(self._build_appearance_tab(), "外观与跟随")
        self.tabs.addTab(self._build_quotes_tab(), "气泡与语录")
        self.tabs.addTab(self._build_quota_tab(), "额度与 API")
        self.tabs.addTab(self._build_sound_tab(), "音效与手感")

        footer = QHBoxLayout()
        footer.addWidget(QLabel("快捷键：Alt+Shift+G 显示/隐藏 · 右键猫娘打开快捷菜单"))
        footer.addStretch()
        close_btn = QPushButton("完成")
        close_btn.clicked.connect(self.accept)
        footer.addWidget(close_btn)
        root.addLayout(footer)

        self._api_test_done.connect(self._on_api_test_done)
        self.refresh_ledger_views()

    def _emit_save(self) -> None:
        self.on_config_changed(self.cfg)

    # ---- Tab 1: Overview & Ledger ----
    def _build_overview_tab(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)

        kpi_row = QHBoxLayout()
        self.kpi_tokens = self._make_kpi_card("今日总 Token", "0")
        self.kpi_cost = self._make_kpi_card("今日估算消耗", "¥0.00")
        self.kpi_cache = self._make_kpi_card("缓存命中率", "0%")
        self.kpi_turns = self._make_kpi_card("今日轮次 / 步骤", "0 / 0")
        for card in (self.kpi_tokens, self.kpi_cost, self.kpi_cache, self.kpi_turns):
            kpi_row.addWidget(card["box"])
        lay.addLayout(kpi_row)

        self.detail_tokens_lbl = QLabel("输入: 0 · 缓存命中: 0 · 输出: 0")
        self.detail_tokens_lbl.setStyleSheet("color:#6C6390; padding-left:4px;")
        lay.addWidget(self.detail_tokens_lbl)

        inner_tabs = QTabWidget()
        self.model_table = self._make_table(["模型", "步骤", "输入", "缓存命中", "输出", "估算(USD)"])
        self.turns_table = self._make_table(["时间", "模型", "总Token", "缓存", "估算(USD)"])
        self.history_table = self._make_table(["日期", "总Token", "步骤", "轮次", "估算(USD)"])
        inner_tabs.addTab(self.model_table, "按模型统计")
        inner_tabs.addTab(self.turns_table, "最近轮次")
        inner_tabs.addTab(self.history_table, "近 7 天归档")
        lay.addWidget(inner_tabs)

        btn_row = QHBoxLayout()
        btn_refresh = QPushButton("立即刷新账本")
        btn_refresh.clicked.connect(lambda: (self.on_refresh_all(), self.refresh_ledger_views()))
        btn_export = QPushButton("导出账本 JSON")
        btn_export.setObjectName("secondary")
        btn_export.clicked.connect(self._export_ledger)
        btn_row.addWidget(btn_refresh)
        btn_row.addWidget(btn_export)
        btn_row.addStretch()
        lay.addLayout(btn_row)
        return w

    def _make_kpi_card(self, title: str, value: str) -> dict[str, Any]:
        box = QGroupBox()
        box.setStyleSheet("QGroupBox { border:1px solid #E1DAF7; border-radius:8px; margin-top:2px; padding:8px; background:#FAF8FF; }")
        v = QVBoxLayout(box)
        v.setContentsMargins(6, 4, 6, 4)
        lbl = QLabel(title)
        lbl.setObjectName("kpiLabel")
        val = QLabel(value)
        val.setObjectName("kpiValue")
        v.addWidget(lbl)
        v.addWidget(val)
        return {"box": box, "val": val}

    def _make_table(self, headers: list[str]) -> QTableWidget:
        tbl = QTableWidget(0, len(headers))
        tbl.setHorizontalHeaderLabels(headers)
        tbl.verticalHeader().setVisible(False)
        tbl.setEditTriggers(QTableWidget.NoEditTriggers)
        tbl.setSelectionBehavior(QTableWidget.SelectRows)
        tbl.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        return tbl

    def refresh_ledger_views(self) -> None:
        ledger = load_ledger()
        today = ledger.get("today", {})
        inp = int(today.get("input_tokens", 0))
        cache = int(today.get("cache_read_tokens", 0))
        out = int(today.get("output_tokens", 0))
        total = int(today.get("total_tokens", inp + out))
        usd = float(today.get("est_usd", 0.0))
        rate = float(self.cfg.get("usd_cny_rate", 7.25))
        cur = self.cfg.get("currency", "CNY")
        cny = usd * rate
        total_prompt = inp + cache
        ratio = (cache / total_prompt * 100.0) if total_prompt > 0 else 0.0

        self.kpi_tokens["val"].setText(_fmt_tok(total))
        self.kpi_cost["val"].setText(f"¥{cny:.2f}" if cur == "CNY" else f"${usd:.4f}")
        self.kpi_cache["val"].setText(f"{ratio:.1f}%")
        self.kpi_turns["val"].setText(f"{int(today.get('turns', 0))} / {int(today.get('steps', 0))}")
        self.detail_tokens_lbl.setText(
            f"未缓存输入: {_fmt_tok(inp)} · 缓存命中: {_fmt_tok(cache)} · 输出: {_fmt_tok(out)} · "
            f"估算: ${usd:.4f} (约 ¥{cny:.2f}) · 非官方账单，仅供参考"
        )

        # Model breakdown
        models = today.get("models", {})
        self.model_table.setRowCount(len(models))
        for row, (mname, mdata) in enumerate(sorted(models.items(), key=lambda kv: kv[1].get("est_usd", 0), reverse=True)):
            vals = [
                mname,
                str(mdata.get("steps", 0)),
                _fmt_tok(int(mdata.get("input_tokens", 0))),
                _fmt_tok(int(mdata.get("cache_read_tokens", 0))),
                _fmt_tok(int(mdata.get("output_tokens", 0))),
                f"${float(mdata.get('est_usd', 0)):.4f}",
            ]
            for col, text in enumerate(vals):
                self.model_table.setItem(row, col, QTableWidgetItem(text))

        # Recent turns (newest first)
        recent = list(reversed(ledger.get("recent_turns", [])[-30:]))
        self.turns_table.setRowCount(len(recent))
        for row, t in enumerate(recent):
            ts = str(t.get("ts", ""))[-8:]
            vals = [
                ts,
                str(t.get("model", "")),
                _fmt_tok(int(t.get("total_tokens", 0))),
                _fmt_tok(int(t.get("cache_read_tokens", 0))),
                f"${float(t.get('est_usd', 0)):.4f}",
            ]
            for col, text in enumerate(vals):
                self.turns_table.setItem(row, col, QTableWidgetItem(text))

        # History 7 days (include today at top)
        hist = [today] + list(reversed(ledger.get("history", [])[-7:]))
        self.history_table.setRowCount(len(hist))
        for row, d in enumerate(hist):
            vals = [
                str(d.get("date", "")),
                _fmt_tok(int(d.get("total_tokens", 0))),
                str(d.get("steps", 0)),
                str(d.get("turns", 0)),
                f"${float(d.get('est_usd', 0)):.4f}",
            ]
            for col, text in enumerate(vals):
                self.history_table.setItem(row, col, QTableWidgetItem(text))

        # Also refresh quota labels if created
        if hasattr(self, "agy_status_lbl"):
            st = self.get_agy_status()
            self.agy_status_lbl.setText(st.get("error") or st.get("summary") or "未查询")
        if hasattr(self, "api_status_lbl"):
            ast = self.get_api_status()
            if ast.get("ok"):
                self.api_status_lbl.setText(
                    f"余额 {ast.get('balance'):.2f} {ast.get('currency')} · 今日下降 {ast.get('today_drop', 0):.2f}"
                )
            elif ast.get("disabled"):
                self.api_status_lbl.setText("未启用")
            else:
                self.api_status_lbl.setText(ast.get("error", "未查询"))
        self.sync_mascot_controls()

    def sync_mascot_controls(self) -> None:
        if hasattr(self, "cmb_mascot_preset"):
            preset = str(self.cfg.get("mascot_preset") or "default")
            idx = self.cmb_mascot_preset.findData(preset)
            if idx >= 0 and self.cmb_mascot_preset.currentIndex() != idx:
                self.cmb_mascot_preset.blockSignals(True)
                self.cmb_mascot_preset.setCurrentIndex(idx)
                self.cmb_mascot_preset.blockSignals(False)
        if hasattr(self, "chk_patrol"):
            want_patrol = bool(self.cfg.get("patrol_enabled", False))
            if self.chk_patrol.isChecked() != want_patrol:
                self.chk_patrol.blockSignals(True)
                self.chk_patrol.setChecked(want_patrol)
                self.chk_patrol.blockSignals(False)
        if hasattr(self, "chk_music_react"):
            want_music = bool(self.cfg.get("music_react_enabled", True))
            if self.chk_music_react.isChecked() != want_music:
                self.chk_music_react.blockSignals(True)
                self.chk_music_react.setChecked(want_music)
                self.chk_music_react.blockSignals(False)
        if hasattr(self, "mascot_path_lbl"):
            preset = str(self.cfg.get("mascot_preset") or "default")
            if preset == "pixel_mini":
                self.mascot_path_lbl.setText("当前使用内置：像素迷你哈基米（动态眨眼像素风）")
            elif preset == "custom" and self.cfg.get("custom_mascot_path"):
                self.mascot_path_lbl.setText(str(self.cfg.get("custom_mascot_path")))
            else:
                self.mascot_path_lbl.setText("当前使用默认：Gemini 哈基米猫娘")

    def _export_ledger(self) -> None:
        path, _ = QFileDialog.getSaveFileName(self, "导出账本 JSON", "agy-ledger.json", "JSON (*.json)")
        if not path:
            return
        try:
            Path(path).write_text(json.dumps(load_ledger(), ensure_ascii=False, indent=2), encoding="utf-8")
            QMessageBox.information(self, "导出成功", f"已导出到：\n{path}")
        except Exception as exc:
            QMessageBox.warning(self, "导出失败", str(exc))

    # ---- Tab 2: Appearance & Follow ----
    def _build_appearance_tab(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)

        box = QGroupBox("大小与动画")
        form = QFormLayout(box)

        scale_row = QHBoxLayout()
        self.scale_slider = QSlider(Qt.Horizontal)
        self.scale_slider.setRange(60, 220)
        self.scale_slider.setValue(int(float(self.cfg.get("scale", 1.0)) * 100))
        self.scale_lbl = QLabel(f"{self.scale_slider.value() / 100:.2f}×")
        self.scale_slider.valueChanged.connect(self._on_scale_changed)
        scale_row.addWidget(self.scale_slider)
        scale_row.addWidget(self.scale_lbl)
        form.addRow("挂件缩放:", scale_row)

        self.chk_breath = QCheckBox("开启待机轻轻呼吸浮游动画")
        self.chk_breath.setChecked(bool(self.cfg.get("breath_enabled", True)))
        self.chk_breath.toggled.connect(lambda v: (self.cfg.__setitem__("breath_enabled", v), self._emit_save()))
        form.addRow("", self.chk_breath)
        lay.addWidget(box)

        fbox = QGroupBox("窗口跟随与位置")
        fform = QFormLayout(fbox)
        self.cmb_follow = QComboBox()
        self.cmb_follow.addItem("跟随 Antigravity 窗口（贴合 AGY 层级，不挡其他软件）", "antigravity")
        self.cmb_follow.addItem("独立桌面常驻模式（始终置顶，跨软件可见）", "desktop")
        cur_mode = self.cfg.get("follow_mode", "antigravity")
        idx = self.cmb_follow.findData(cur_mode)
        self.cmb_follow.setCurrentIndex(max(0, idx))
        self.cmb_follow.currentIndexChanged.connect(self._on_follow_changed)
        fform.addRow("显示模式:", self.cmb_follow)

        self.chk_patrol = QCheckBox("开启自主巡逻散步（桌面模式全屏自由漫步，跟随模式沿窗底散步）")
        self.chk_patrol.setChecked(bool(self.cfg.get("patrol_enabled", False)))
        self.chk_patrol.toggled.connect(lambda v: (self.cfg.__setitem__("patrol_enabled", v), self._emit_save()))
        fform.addRow("", self.chk_patrol)

        self.chk_music_react = QCheckBox("感知播放音乐（巡逻时凑到放歌小窗旁，未巡逻则原地听歌）")
        self.chk_music_react.setChecked(bool(self.cfg.get("music_react_enabled", True)))
        self.chk_music_react.toggled.connect(lambda v: (self.cfg.__setitem__("music_react_enabled", v), self._emit_save()))
        fform.addRow("", self.chk_music_react)

        btn_reset_pos = QPushButton("重置到右下角默认位置")
        btn_reset_pos.setObjectName("secondary")
        btn_reset_pos.clicked.connect(self.on_reset_position)
        fform.addRow("", btn_reset_pos)
        lay.addWidget(fbox)

        mbox = QGroupBox("角色皮肤 / 自定义图片 / GIF")
        mlay = QVBoxLayout(mbox)
        pform = QFormLayout()
        self.cmb_mascot_preset = QComboBox()
        self.cmb_mascot_preset.addItem("经典星芒猫娘（默认立绘）", "default")
        self.cmb_mascot_preset.addItem("像素迷你哈基米（动态像素风）", "pixel_mini")
        self.cmb_mascot_preset.addItem("自定义图片 / GIF", "custom")
        cur_preset = str(self.cfg.get("mascot_preset") or ("custom" if self.cfg.get("custom_mascot_path") else "default"))
        self.cmb_mascot_preset.setCurrentIndex(max(0, self.cmb_mascot_preset.findData(cur_preset)))
        self.cmb_mascot_preset.currentIndexChanged.connect(self._on_mascot_preset_changed)
        pform.addRow("角色预设:", self.cmb_mascot_preset)
        mlay.addLayout(pform)

        self.mascot_path_lbl = QLabel("")
        self.mascot_path_lbl.setWordWrap(True)
        mlay.addWidget(self.mascot_path_lbl)
        self.sync_mascot_controls()
        mrow = QHBoxLayout()
        btn_pick = QPushButton("选择 PNG / GIF")
        btn_pick.clicked.connect(self._pick_mascot)
        btn_default = QPushButton("恢复默认猫娘")
        btn_default.setObjectName("secondary")
        btn_default.clicked.connect(self._reset_mascot)
        mrow.addWidget(btn_pick)
        mrow.addWidget(btn_default)
        mrow.addStretch()
        mlay.addLayout(mrow)
        lay.addWidget(mbox)

        lay.addStretch()
        return w

    def _on_scale_changed(self, val: int) -> None:
        s = val / 100.0
        self.scale_lbl.setText(f"{s:.2f}×")
        self.cfg["scale"] = round(s, 2)
        self._emit_save()

    def _on_follow_changed(self) -> None:
        self.cfg["follow_mode"] = self.cmb_follow.currentData()
        self._emit_save()

    def _on_mascot_preset_changed(self) -> None:
        preset = str(self.cmb_mascot_preset.currentData() or "default")
        self.cfg["mascot_preset"] = preset
        self.sync_mascot_controls()
        self._emit_save()

    def _pick_mascot(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "选择角色图片", "", "Images (*.png *.gif *.webp *.jpg)")
        if not path:
            return
        self.cfg["custom_mascot_path"] = path
        self.cfg["mascot_preset"] = "custom"
        self.sync_mascot_controls()
        self._emit_save()

    def _reset_mascot(self) -> None:
        self.cfg["custom_mascot_path"] = ""
        self.cfg["mascot_preset"] = "default"
        self.sync_mascot_controls()
        self._emit_save()

    # ---- Tab 3: Bubble & Quotes ----
    def _build_quotes_tab(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)

        g_opt = QGroupBox("气泡开关")
        f_opt = QFormLayout(g_opt)
        self.chk_bubble = QCheckBox("启用点击对话气泡")
        self.chk_bubble.setChecked(bool(self.cfg.get("bubble_enabled", True)))
        self.chk_bubble.toggled.connect(lambda v: (self.cfg.__setitem__("bubble_enabled", v), self._emit_save()))
        f_opt.addRow("", self.chk_bubble)

        self.chk_turn_bubble = QCheckBox("每轮对话结束自动弹出消耗泡泡")
        self.chk_turn_bubble.setChecked(bool(self.cfg.get("turn_bubble_enabled", True)))
        self.chk_turn_bubble.toggled.connect(lambda v: (self.cfg.__setitem__("turn_bubble_enabled", v), self._emit_save()))
        f_opt.addRow("", self.chk_turn_bubble)

        self.spin_close = QSpinBox()
        self.spin_close.setRange(0, 60)
        self.spin_close.setValue(int(self.cfg.get("turn_bubble_close_sec", 6)))
        self.spin_close.setSuffix(" 秒（0 = 手动点击关闭）")
        self.spin_close.valueChanged.connect(lambda v: (self.cfg.__setitem__("turn_bubble_close_sec", v), self._emit_save()))
        f_opt.addRow("自动关闭时长:", self.spin_close)
        lay.addWidget(g_opt)

        g_cat = QGroupBox("Gemini 娘 / 哈基米人设语录分类")
        v_cat = QVBoxLayout(g_cat)
        enabled = set(self.cfg.get("quote_categories", list(CATEGORY_LABELS.keys())))
        self.cat_checks: dict[str, QCheckBox] = {}
        row1, row2 = QHBoxLayout(), QHBoxLayout()
        keys = [k for k in CATEGORY_LABELS if k != "custom"]
        for i, key in enumerate(keys):
            chk = QCheckBox(CATEGORY_LABELS[key])
            chk.setChecked(key in enabled)
            chk.toggled.connect(self._on_cats_changed)
            self.cat_checks[key] = chk
            (row1 if i < 3 else row2).addWidget(chk)
        v_cat.addLayout(row1)
        v_cat.addLayout(row2)
        btn_test_q = QPushButton("立即弹一条语录")
        btn_test_q.clicked.connect(self.on_show_quote)
        v_cat.addWidget(btn_test_q, alignment=Qt.AlignLeft)
        lay.addWidget(g_cat)

        g_custom = QGroupBox("自定义语录")
        v_custom = QVBoxLayout(g_custom)
        self.custom_list = QListWidget()
        quotes = read_json(CUSTOM_QUOTES_PATH, [])
        if isinstance(quotes, list):
            for q in quotes:
                if isinstance(q, str) and q.strip():
                    self.custom_list.addItem(q.strip())
        v_custom.addWidget(self.custom_list)
        add_row = QHBoxLayout()
        self.txt_new_quote = QLineEdit()
        self.txt_new_quote.setPlaceholderText("输入你的专属台词...")
        btn_add = QPushButton("添加")
        btn_add.clicked.connect(self._add_custom_quote)
        btn_del = QPushButton("删除选中")
        btn_del.setObjectName("secondary")
        btn_del.clicked.connect(self._del_custom_quote)
        add_row.addWidget(self.txt_new_quote)
        add_row.addWidget(btn_add)
        add_row.addWidget(btn_del)
        v_custom.addLayout(add_row)
        lay.addWidget(g_custom)
        return w

    def _on_cats_changed(self) -> None:
        self.cfg["quote_categories"] = [k for k, c in self.cat_checks.items() if c.isChecked()]
        self._emit_save()

    def _save_custom_quotes(self) -> None:
        items = [self.custom_list.item(i).text().strip() for i in range(self.custom_list.count())]
        write_json_atomic(CUSTOM_QUOTES_PATH, [t for t in items if t])

    def _add_custom_quote(self) -> None:
        txt = self.txt_new_quote.text().strip()
        if not txt:
            return
        self.custom_list.addItem(txt)
        self.txt_new_quote.clear()
        self._save_custom_quotes()

    def _del_custom_quote(self) -> None:
        row = self.custom_list.currentRow()
        if row >= 0:
            self.custom_list.takeItem(row)
            self._save_custom_quotes()

    # ---- Tab 4: Quota & External API ----
    def _build_quota_tab(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)

        g_agy = QGroupBox("AGY 官方账户额度 (agy usage --json)")
        f_agy = QFormLayout(g_agy)
        self.chk_agy_quota = QCheckBox("后台轮询 agy usage 额度")
        self.chk_agy_quota.setChecked(bool(self.cfg.get("agy_quota_enabled", True)))
        self.chk_agy_quota.toggled.connect(lambda v: (self.cfg.__setitem__("agy_quota_enabled", v), self._emit_save()))
        f_agy.addRow("", self.chk_agy_quota)

        self.agy_status_lbl = QLabel("未查询")
        f_agy.addRow("当前状态:", self.agy_status_lbl)

        btn_login = QPushButton("打开终端执行 agy login")
        btn_login.setObjectName("secondary")
        btn_login.clicked.connect(self._launch_agy_login)
        f_agy.addRow("", btn_login)
        lay.addWidget(g_agy)

        g_cur = QGroupBox("显示币种与参考汇率")
        f_cur = QFormLayout(g_cur)
        self.cmb_currency = QComboBox()
        self.cmb_currency.addItem("人民币 (CNY / ¥)", "CNY")
        self.cmb_currency.addItem("美元 (USD / $)", "USD")
        self.cmb_currency.setCurrentIndex(max(0, self.cmb_currency.findData(self.cfg.get("currency", "CNY"))))
        self.cmb_currency.currentIndexChanged.connect(lambda: (self.cfg.__setitem__("currency", self.cmb_currency.currentData()), self._emit_save(), self.refresh_ledger_views()))
        f_cur.addRow("显示币种:", self.cmb_currency)

        self.spin_rate = QDoubleSpinBox()
        self.spin_rate.setRange(1.0, 20.0)
        self.spin_rate.setDecimals(2)
        self.spin_rate.setValue(float(self.cfg.get("usd_cny_rate", 7.25)))
        self.spin_rate.valueChanged.connect(lambda v: (self.cfg.__setitem__("usd_cny_rate", v), self._emit_save(), self.refresh_ledger_views()))
        f_cur.addRow("USD→CNY 汇率:", self.spin_rate)
        lay.addWidget(g_cur)

        g_api = QGroupBox("可选：外部 API 余额监控（DeepSeek / OpenRouter / Kimi / 自定义）")
        f_api = QFormLayout(g_api)
        ap = self.cfg.get("api_provider", {})
        self.cmb_provider = QComboBox()
        for label, key in [
            ("关闭", "none"),
            ("DeepSeek（优先非零 CNY）", "deepseek"),
            ("OpenRouter Credits", "openrouter"),
            ("Moonshot / Kimi", "moonshot"),
            ("自定义 URL + JSON 路径", "custom"),
        ]:
            self.cmb_provider.addItem(label, key)
        self.cmb_provider.setCurrentIndex(max(0, self.cmb_provider.findData(ap.get("type", "none"))))
        self.cmb_provider.currentIndexChanged.connect(self._save_api_cfg)
        f_api.addRow("服务商:", self.cmb_provider)

        self.txt_api_key = QLineEdit(str(ap.get("api_key", "")))
        self.txt_api_key.setEchoMode(QLineEdit.Password)
        self.txt_api_key.setPlaceholderText("仅保存在本机 config.json，不会上传")
        self.txt_api_key.editingFinished.connect(self._save_api_cfg)
        f_api.addRow("API Key:", self.txt_api_key)

        self.txt_api_url = QLineEdit(str(ap.get("url", "")))
        self.txt_api_url.setPlaceholderText("自定义模式填完整 GET URL")
        self.txt_api_url.editingFinished.connect(self._save_api_cfg)
        f_api.addRow("自定义 URL:", self.txt_api_url)

        self.txt_json_path = QLineEdit(str(ap.get("json_path", "")))
        self.txt_json_path.setPlaceholderText("例如 data.balance")
        self.txt_json_path.editingFinished.connect(self._save_api_cfg)
        f_api.addRow("JSON 路径:", self.txt_json_path)

        self.api_status_lbl = QLabel("未启用")
        f_api.addRow("当前余额:", self.api_status_lbl)

        self.btn_test_api = QPushButton("测试并刷新余额")
        self.btn_test_api.clicked.connect(self._test_api_balance)
        f_api.addRow("", self.btn_test_api)
        lay.addWidget(g_api)

        lay.addStretch()
        return w

    def _save_api_cfg(self) -> None:
        self.cfg["api_provider"] = {
            **self.cfg.get("api_provider", {}),
            "type": self.cmb_provider.currentData(),
            "api_key": self.txt_api_key.text().strip(),
            "url": self.txt_api_url.text().strip(),
            "json_path": self.txt_json_path.text().strip(),
        }
        self._emit_save()

    def _test_api_balance(self) -> None:
        self._save_api_cfg()
        provider_cfg = dict(self.cfg["api_provider"])
        self.btn_test_api.setEnabled(False)
        self.api_status_lbl.setText("查询中...")

        def _worker() -> None:
            res = fetch_api_balance(provider_cfg, use_cache=False)
            self._api_test_done.emit(res)

        threading.Thread(target=_worker, daemon=True).start()

    def _on_api_test_done(self, res: dict[str, Any]) -> None:
        self.btn_test_api.setEnabled(True)
        if res.get("ok"):
            self.api_status_lbl.setText(f"✅ {res['balance']:.2f} {res['currency']}（今日下降 {res['today_drop']:.2f}）")
            self.on_refresh_all()
        else:
            self.api_status_lbl.setText(f"⚠️ {res.get('error', '失败')}")

    def _launch_agy_login(self) -> None:
        if sys.platform == "win32":
            try:
                subprocess.Popen(["cmd", "/c", "start", "cmd", "/k", "agy login"])
            except Exception as exc:
                QMessageBox.warning(self, "启动失败", str(exc))

    # ---- Tab 5: Sound ----
    def _build_sound_tab(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)

        box = QGroupBox("按压音效与提示音")
        form = QFormLayout(box)

        self.chk_sound = QCheckBox("开启音效")
        self.chk_sound.setChecked(bool(self.cfg.get("sound_enabled", True)))
        self.chk_sound.toggled.connect(lambda v: (self.cfg.__setitem__("sound_enabled", v), self._emit_save()))
        form.addRow("", self.chk_sound)

        vol_row = QHBoxLayout()
        self.vol_slider = QSlider(Qt.Horizontal)
        self.vol_slider.setRange(0, 100)
        self.vol_slider.setValue(int(float(self.cfg.get("volume", 0.6)) * 100))
        self.vol_lbl = QLabel(f"{self.vol_slider.value()}%")
        self.vol_slider.valueChanged.connect(self._on_vol_changed)
        vol_row.addWidget(self.vol_slider)
        vol_row.addWidget(self.vol_lbl)
        form.addRow("音量:", vol_row)

        self.cmb_sound = QComboBox()
        for key, label in SOUND_PRESETS.items():
            self.cmb_sound.addItem(label, key)
        self.cmb_sound.setCurrentIndex(max(0, self.cmb_sound.findData(self.cfg.get("sound_set", "meow"))))
        self.cmb_sound.currentIndexChanged.connect(lambda: (self.cfg.__setitem__("sound_set", self.cmb_sound.currentData()), self._emit_save()))
        form.addRow("音效方案:", self.cmb_sound)

        test_row = QHBoxLayout()
        for text, kind in [("试听按下", "press"), ("试听松开", "release"), ("试听完成", "turn_done")]:
            b = QPushButton(text)
            b.setObjectName("secondary")
            b.clicked.connect(lambda _=False, k=kind: self._play_test(k))
            test_row.addWidget(b)
        form.addRow("试听:", test_row)

        lay.addWidget(box)

        cbox = QGroupBox("自定义按压 / 松开 WAV")
        cf = QFormLayout(cbox)
        self.lbl_press_wav = QLabel(self.cfg.get("custom_press_wav") or "未设置")
        self.lbl_release_wav = QLabel(self.cfg.get("custom_release_wav") or "未设置")
        b_p = QPushButton("导入按下 WAV")
        b_p.setObjectName("secondary")
        b_p.clicked.connect(lambda: self._pick_wav("custom_press_wav", self.lbl_press_wav))
        b_r = QPushButton("导入松开 WAV")
        b_r.setObjectName("secondary")
        b_r.clicked.connect(lambda: self._pick_wav("custom_release_wav", self.lbl_release_wav))
        cf.addRow(b_p, self.lbl_press_wav)
        cf.addRow(b_r, self.lbl_release_wav)
        lay.addWidget(cbox)

        lay.addStretch()
        return w

    def _on_vol_changed(self, val: int) -> None:
        self.vol_lbl.setText(f"{val}%")
        self.cfg["volume"] = round(val / 100.0, 2)
        self._emit_save()

    def _play_test(self, kind: str) -> None:
        self.sound_player.play(
            kind,
            sound_set=str(self.cfg.get("sound_set", "meow")),
            volume=float(self.cfg.get("volume", 0.6)),
            enabled=True,
            custom_press=str(self.cfg.get("custom_press_wav", "")),
            custom_release=str(self.cfg.get("custom_release_wav", "")),
        )

    def _pick_wav(self, key: str, label: QLabel) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "选择 WAV 音频", "", "WAV (*.wav)")
        if not path:
            return
        self.cfg[key] = path
        self.cfg["sound_set"] = "custom"
        label.setText(path)
        self.sound_player.clear_cache()
        idx = self.cmb_sound.findData("custom")
        if idx >= 0:
            self.cmb_sound.setCurrentIndex(idx)
        self._emit_save()
