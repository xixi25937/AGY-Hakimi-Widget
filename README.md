# AGY-Hakimi-Widget（AGY 哈基米猫娘挂件）

<p align="center">
  <img src="assets/gemini-cat.png" alt="AGY Hakimi Mascot" width="200" />
</p>

仿照 [MeteorNOX/DeepSeek-Balance-Whale-Widget](https://github.com/MeteorNOX/DeepSeek-Balance-Whale-Widget)（及其桌面跟随思路 [Yang-huai406/Codex-Whale-Public](https://github.com/Yang-huai406/Codex-Whale-Public)）为 **Google Antigravity (AGY)** 打造的 Windows 桌面悬浮猫娘挂件与原生 AGY 插件。

## 主要功能

- **专属猫娘角色**：默认内置透明背景 Q 版星芒猫娘素材（边缘 BFS 泛洪抠图，完整保留瞳孔高光与耳毛），以及 **8 动作动态像素风迷你哈基米**（`assets/pixel-hakimi/` 含待机眨眼、拖拽悬空踢腿、巡逻走动、东张西望、傲娇生气、开心欢呼、害羞脸红、耳机听歌，及 `assets/pixel-hakimi.gif` 回退单图，最近邻锐利渲染）；支持一键切换、可选自主巡逻散步或导入自定义 PNG / GIF 动图。
- **烧额度狂欢模式 & 5 连戳彩蛋**：右键菜单、托盘菜单或 `POST /party` 可触发「烧额度狂欢」，根据今日真实 Token 消耗展示 5 档燃烧段位并爆出星芒/爱心/像素粒子雨；2.5 秒内连戳猫娘 5 次也会触发专属连击彩蛋。
- **拖拽四分之一区吸附 & 左吸附水平翻转**：松手自动贴边（左上 / 右上 / 左下 / 右下或自由位置），贴左边时角色自动水平镜像翻转、气泡与尾巴同步切换方向且文字保持正向。
- **跟随 Antigravity 前台窗口**：默认仅在 `Antigravity.exe` 处于前台（或操作挂件 / 设置面板）时显示，切到其他软件或最小化时自动隐藏；也可在设置里切换为“独立桌面常驻模式”。
- **真实 AGY 用量账本**：
  - 通过 Antigravity `hooks.json`（`SessionStart` / `PreInvocation` / `PostInvocation` / `Stop`）实时感知思考状态与每轮结算；
  - 增量解析 `transcript.jsonl` 中的 `input_tokens`（未缓存输入）、`cache_read_tokens`、`output_tokens`、`model`，按 `(conversation_id, step_index)` 严格去重；
  - 启动及每 60 秒自动补扫当日记录，提供按模型统计、最近轮次、近 7 天 / 365 天归档与 JSON 导出。
- **Gemini 娘 / 哈基米人设语录**：内置 6 大分类共 **54 条**中文二创语录（算力大小姐 / 傲娇哈基米 / 彩虹屁大师 / 故障极其猫 / 双子精分 / 摸鱼关怀），气泡内不暴露人设标签，采用圆润 Q 感字体；支持在设置中筛选分类与增删自定义语录。
- **AGY 额度 & 可选外部 API 余额**：
  - 后台调用官方 `agy usage --json`（CLI 未登录时会友好降级，并在设置页提供一键打开 `agy login` 按钮）；
  - 可选配置 DeepSeek（优先非零 CNY 币种）、OpenRouter、Moonshot / Kimi 或自定义 JSON 余额接口。
- **纯本地合成音效**：内置三套 WAV 音效（哈基米喵系 / 星光叮咚 / Q弹啵啵）+ 轮次完成星光琶音，支持内存音量缩放与自定义 WAV 导入。
- **DPI 自适应与屏幕安全钳制**：按 `GetDpiForWindow(hwnd) / 96.0` 自动将 Win32 物理坐标换算为 Qt 逻辑坐标，防止高分屏缩放下掉出屏幕或被任务栏遮挡。

## 快速开始

### 1. 克隆并安装依赖（Windows）

需要 **Python 3.10+**，安装 `PySide6` 与 `Pillow`（音效基于 Python 标准库 `winsound`，无需额外音频包）：

```powershell
git clone https://github.com/xixi25937/AGY-Hakimi-Widget.git
cd AGY-Hakimi-Widget
pip install -r requirements.txt
```

### 2. 作为 AGY 全局插件安装（推荐）

```powershell
powershell -ExecutionPolicy Bypass -File .\安装到AGY插件.ps1
```

插件会同步到 `%USERPROFILE%\.gemini\config\plugins\agy-gemini-widget\`，包含：
- `plugin.json`（插件元数据）
- `hooks.json`（实时思考与轮次结算钩子）
- `sidecars/gemini-widget/sidecar.json`（随 Antigravity App 自动启停）
- `skills/agy-gemini-widget/SKILL.md`（对话内控制挂件的技能）

卸载时运行 `卸载AGY插件.ps1`（会保留你的账本与配置数据）。

### 3. 手动启动 / 停止

- 双击 `启动挂件.bat` 启动
- 双击 `停止挂件.bat` 退出

## 常用交互与快捷键

| 操作 | 效果 |
| --- | --- |
| 左键点击猫娘 / 气泡 | 循环切换：`今日用量`（数字滚动）→ `最近一轮` → `额度 / API 余额` → `随机语录` → 收起（2.5 秒内连戳猫娘 5 次触发狂欢彩蛋） |
| 拖拽 / 摇晃猫娘 | 拎起拉长随手势摆动、快拖洒星光粒子；松手自动四分之一区吸附并弹跳落地（贴左缘自动镜像翻转）；左右快摇触发转晕冒星星彩蛋 |
| 悬停来回摸头 | 轻柔晃头并冒出粉色像素爱心，持续顺毛会切换到害羞表情并触发回应 |
| 双击猫娘（头 / 身分区） | 双击头部欢快原地起跳（开心表情），双击身体触发傲娇生气回应（均计入 5 连戳狂欢彩蛋） |
| 自主巡逻散步（可选） | 在设置、右键菜单或托盘勾选后，桌面模式全屏 2D 自由漫步、跟随模式沿窗底散步 |
| 放歌小窗听音乐 | 自动通过 Windows 媒体控制（SMTC）感知播放状态；开启巡逻且检测到画中画/迷你播放器小窗时会凑过去朝向小窗戴耳机听歌并飘像素音符，未开启巡逻或无小窗时原地听歌（可在设置中关闭） |
| 滚轮 / `Ctrl + 滚轮` | 气泡打开时滚轮前后切换卡片，收起时在猫娘上轻跳；`Ctrl + 滚轮` 快速缩放（0.6×–2.2×） |
| 悬停右上角 `⋯` 或右键菜单 | 打开 5 页设置与账本面板 |
| `Alt + Shift + G` | 全局显示 / 隐藏挂件 |
| 系统托盘图标 | 显示/隐藏、弹语录、切换跟随模式、重置位置、立即刷新、退出 |

## 重建角色抠图与音效（可选）

仓库已内置成品素材（`assets/gemini-cat.png`、`assets/logo.png`、`assets/sounds/*.wav`）。如需替换为自己的原图并重新合成音效：

```powershell
python scripts/prepare_assets.py <你的原图路径.png>
python scripts/draw_pixel_hakimi.py <你的像素源图>
python scripts/build_pixel_states.py --ref <源图> --idle-blink <眨眼图> --drag-pair <拖拽双帧> --move-pair <走路双帧> --turn-pair <张望双帧> --click-tsundere <傲娇图> --click-happy <开心图> --click-shy <害羞图>
```

（`prepare_assets.py` 也支持通过环境变量 `MASCOT_SRC` 指定源图，不传参数时仅重新合成音效；`draw_pixel_hakimi.py` 用于重建单图版 `assets/pixel-hakimi.png` / `.gif`，`build_pixel_states.py` 用于构建 7 动作 GIF 状态包 `assets/pixel-hakimi/`。）

## 运行测试

```powershell
python -m unittest discover -s tests -v
```

## 数据目录与隐私说明

- 持久化数据位于 `%USERPROFILE%\.gemini\antigravity\agy-gemini-widget\`（`config.json`、`ledger.json`、`cursors.json`、`custom_quotes.json`）。
- 仅使用官方文档化的 `hooks.json`、`transcript.jsonl` 与 `agy usage --json`，不探测未公开接口，也不会修改 Antigravity 的 `config.json`。
- 估算金额基于内置参考单价计算，**非官方账单**，仅供参考。
- 外部 API Key 仅保存在本机 `config.json` 中，不会上传。

## 致谢与许可

- 灵感与核心交互参考：[MeteorNOX/DeepSeek-Balance-Whale-Widget](https://github.com/MeteorNOX/DeepSeek-Balance-Whale-Widget)（MIT）及 [Yang-huai406/Codex-Whale-Public](https://github.com/Yang-huai406/Codex-Whale-Public)（MIT）。
- 本项目采用 [MIT License](LICENSE) 开源。
