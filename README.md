# 象棋师父（xiangqi-shifu）v3.1

手动按一下按钮 → 抓取手机画面 → 90 格识别成 FEN → 映射棋盘网页呈现 → Pikafish 主分析 + 白箱探针链（P0–P14）→ 事实包 → 大模型只把事实「翻译」成初学者听得懂的解说（带 `[S#]` 引用，并通过 E401–E413 后置校验）。

> **免责声明**
> - 本项目仅用于中国象棋的学习、复盘与技术研究。程序**不会**替用户落子、不会向游戏注入任何输入、也不会绕过或破解任何游戏保护机制；是否在某个平台上使用、是否违反其规则，由使用者自行判断并承担后果。
> - 引擎建议与解说仅供学习参考，不构成任何对局结果保证。
> - 引擎进程（Pikafish）以独立子进程 + UCI 协议调用，本项目代码不与其链接；模型调用可能产生费用，请自行控制额度。
> - 请勿将本工具用于任何违反所在平台规则或法律法规的用途。

## 它做什么

1. **识别**：对「JJ 象棋」720×1600 固定皮肤样本，按标定网格（`x0=49.0, y0=457.0, dx=77.875, dy=75.111, flip=true`）做 90 格切图、内圈判子、环带空点、`±2px` IoU 模板分类；`top1 < 0.55` 或 `margin < 0.10` 的格子一律进 `low_conf_cells`（E203）拦截，零静默错误。
2. **规则校验**：自研 7 项严格校验 + `cchess` 交叉校验；中文 ICCS 记谱；相邻帧差分与走子方递推（`start_reachability / diff_one_step / single_legal_side / default_unknown`）。
3. **主分析**：Pikafish 主会话（Threads=4、MultiPV=3、movetime 5000ms），`UCI_ShowWDL`，轨迹按 `(depth, multipv)` 去重并识别复用行。
4. **白箱探针链**：单线程探针会话（Threads=1、Clear Hash + ucinewgame）执行 P0–P14 实验（静态评估、浅算/深算对照、候选着法普查、反事实停一手、删子消融、杀棋验证、规则/意图/盲测等），每步写明「假设 → 精确 UCI 命令 → 测量值 → 判定」，命令与原始输出全部留档（R5）。
5. **事实包**：把局面、子力、将军、悬子、对方上一手、威胁、候选着法、意图候选与白名单整理成结构化事实，供解说与前端使用。
6. **解说**：LLM 只负责把事实翻译成五段（对方这一步 / 他在想什么 / 如果你不管 / 引擎建议 / 学到一招），必须引用 ≥2 步 `[S#]`，经 `guard.py` E401–E413 校验；失败降温重试一次，仍失败则降级为固定模板。
7. **前端**：Vue 3 + Vite + `xiangqiboard.js`（vendor）+ 自研 SVG 覆盖层（首选/次选/威胁/上一手/低置信格），推理链四行卡片、深度轨迹图、并排分数条、反事实橙框条幅、盲测、历史、设置、关于、导出（md / iccs / cn / pgn / chain_json）。

### 五条红线

| 红线 | 落实方式 |
|---|---|
| R1 建议只来自引擎 | 着法白名单 + `guard.py` 后置校验（首选必现、禁自创建议）+ 前端数据源隔离（解说组件不 import 覆盖层/链计算，禁用 `v-html`） |
| R2 手动触发、绝不代下 | 单次按钮 = 单次分析，并发度恒为 1；采集只支持 `replay`（离线样本）与 `screencap`（adb 截图），无任何输入注入 API |
| R3 事实与推测分离 | 每步探针有 `verdict` 与 `caveats`；意图是带 `evidence` 的「候选」；guard 校验措辞（未证实必须有限定、反事实必须标假设） |
| R4 识别归识别，显示归显示 | `/api/*` 与 WS 事件严禁图像字段/二进制/DataURI；唯一图像路由是 `/calibrate/frame`（受 token 保护）；前端不渲染任何手机截图 |
| R5 链可复现、可验证 | 探针 `Threads=1` + 固定 `depth/nodes/movetime`；每步命令与原始输出留档（`probe_logs/`、SQLite `probe_runs`）；`replay_step` 可重放比对 |

## 环境要求

| 组件 | 要求 | 说明 |
|---|---|---|
| 操作系统 | Windows 10/11（主要验证平台） | PowerShell 5 不支持 `&&`，多条命令用 `;` 分隔 |
| Python | 3.11（`pyproject.toml` 限定 `>=3.11,<3.13`） | 依赖见 `requirements.txt` |
| Node.js | 20+（仅修改前端时需要） | 仓库已带 `web/dist/` 构建产物，直接可跑 |
| 引擎 | Pikafish 2026-09-06 release | `bin/pikafish.exe` + `bin/pikafish.nnue`（不入库，自行下载） |
| 真机采集 | adb（`adb exec-out screencap -p`） | 仅 `capture.channel: screencap` 时需要 |
| 桌面窗口（可选） | `pywebview` + `pythonnet` + WebView2 Runtime | 不装也可用浏览器访问 `--serve` |
| 解说模型 | OpenAI 兼容 API | 默认阿里云 MaaS `deepseek-v4.1-flash-1214`，`enable_thinking: false` |

## 安装

```powershell
# 1) Python 依赖
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt

# 2) 放置引擎（不入库）：从官方 Release 下载 Pikafish 2026-09-06（Windows 包）
#    https://github.com/official-pikafish/Pikafish/releases
#    把 pikafish.exe 与 pikafish.nnue 放到 bin\ 目录；
#    若下载的是 7z 压缩包并放在 bin\，可执行：python tools\extract_engine.py

# 3) 本地配置（不入库）
Copy-Item config.example.yaml config.local.yaml

# 4) API Key（不入库）：在仓库根目录创建 .env
#    XQ_API_KEY=你的密钥
```

前端已构建并入库（`web/dist/`）。修改 `web/src` 后重新构建：

```powershell
cd web
npm i
npm run build      # vue-tsc --noEmit && vite build
cd ..
```

## 配置

`config.example.yaml` 是完整默认值；`config.local.yaml` 覆盖同名键（两者深合并）；`.env` 只用于注入密钥环境变量（默认名 `XQ_API_KEY`）。

| 键 | 默认 | 说明 |
|---|---|---|
| `capture.channel` | `replay` | `replay`（离线样本回放）或 `screencap`（adb USB） |
| `capture.replay_dir` | `tests/golden/jj_xiangqi_720x1600` | 离线回放清单目录（`manifest.json`） |
| `engine.path` / `engine.eval_file` | `bin/pikafish.exe` / `bin/pikafish.nnue` | 主引擎与 NNUE |
| `engine.threads/hash_mb/multipv/movetime_ms` | `4 / 512 / 3 / 5000` | 主分析（多线程分数会在链上标注） |
| `probe.level` | `standard` | `off \| fast \| standard \| deep` |
| `probe.threads` | `1` | **禁止 >1**（R5 确定性） |
| `probe.budget_ms / hard_deadline_ms` | `2500 / 6000` | 探针预算与硬截止 |
| `probe.mate_search` | `{plies: 5, movetime_ms: 1200}` | `go mate 5 movetime 1200`，必须带时限 |
| `llm.base_url / model / api_key_env` | MaaS / `deepseek-v4.1-flash-1214` / `XQ_API_KEY` | 可换任意 OpenAI 兼容端点 |
| `ui.host / port` | `0.0.0.0 / 0` | 默认监听 `0.0.0.0`（局域网可访问，REST/WS 仍需 token）；设回 `127.0.0.1` 可仅本机 |
| `ui.store_path` | `data/xq.db` | SQLite 归档路径 |

## 运行

以下命令在仓库根目录执行（PowerShell）：

```powershell
# 启动本地服务（默认模式）：打印带一次性 session token 的 URL，用浏览器打开
$env:PYTHONPATH = 'src'
python -m xq.main --serve
# 可选参数：--port 8765 固定端口；--token xxx 固定 token；--debug 打开 /docs 与开发者工具

# 桌面窗口（需要 pywebview + pythonnet + WebView2；缺失时自动回退浏览器模式）
python -m xq.main --window

# 离线全链路回放 12 张样本（真实引擎 + 真实 LLM），产物落 debug_out/<帧标签>/
python -m xq.main --debug-replay
python -m xq.main --debug-replay --frame 02:01 --no-llm      # 单帧、模板兜底
```

- 安全：服务默认监听 `0.0.0.0`（启动时同时打印本机与局域网访问 URL，可在 `config.local.yaml` 将 `ui.host` 设为 `127.0.0.1` 仅限本机）；REST 需要请求头 `X-Session-Token`（前端从 URL `?token=` 读取后带走），WS 首帧 `{type:'auth',token}` 校验；响应带固定 CSP、`X-Frame-Options: DENY`、`Cache-Control: no-store`。
- 标定页：`/calibrate?token=<token>`（手动触发抓帧、画网格、保存 profile；图像只在该路由返回，不进入任何 `/api/*`）。

### 真机使用（adb 截图）

1. 手机开启 USB 调试并连接电脑，确认 `adb devices` 可见设备。
2. `config.local.yaml` 中设置 `capture.channel: screencap`（可选 `device.serial`）。
3. 启动 `python -m xq.main --serve`，在页面右上角打开标定页完成网格标定（或复制匹配的 profile）。
4. 点击「分析」才会抓取一帧并跑全链路；本程序不自动连续识别、不落子。

## 调试与验收工具

| 命令 | 作用 |
|---|---|
| `python tools/debug_pipeline.py` | 阶段 8 全链路验收：12 张样本逐帧跑通并检查全部门槛，写 `debug_out/<label>/` 与 `debug_out/pipeline_debug_summary.json` |
| `python tools/debug_pipeline.py --only 02:01,01:06` | 只跑指定倒计时帧（快速冒烟） |
| `python tools/debug_pipeline.py --no-llm / --no-replay / --no-aux` | 模板兜底 / 跳过命令重放 / 跳过确定性、受将、杀时限、离线兜底辅助验收 |
| `python tools/check_r4.py` | R4 静态检查：协议模型、前端源码、服务图像路由 |
| `python tools/check_r4.py --live` | 额外跑一次离线流水线，扫描真实 WS 事件与接口返回值 |
| `python tools/dev/uci_probe2.py` 等 | 调研期实测脚本（引擎行为、识别探针），保留作证据 |

`tools/debug_pipeline.py` 的验收门槛（全部通过才 `all_ok=true`，退出码 0）：

- `fen_valid` / `low_conf`：12 张 FEN 与 `expected_fen.json` 一致、7 项严格校验通过、3 个低置信格（02:01 `bR 0.51`、01:06 `bN 0.36`、00:36 `bN 0.39`）显式出现在 `low_conf_cells`，无其它问题码。
- `chain_steps` / `chain_consistency` / `chain_replay` / `commands_archive`：每帧 ≥5 步、5 类一致性规则 `pass`、留档命令重放测量一致、`commands/*.txt` 与步骤一一对应。
- `p6_timing`：`go mate 5 movetime 1200` 每帧 ≤1400ms 返回。
- `llm_live` / `llm_offline`：真实调用过 guard 或正确降级（`guard_failed` → 模板）；无 Key `no_api_key`、断网 `llm_error:*` 均模板兜底且为五段结构。
- `engine_zero_exit`：全程主引擎/探针引擎进程存活、`restarts == 0`。
- `determinism`：同一局面 `Threads=1 go depth 12` 连续 3 次 bestmove/score/pv 完全一致。
- `in_check_p0_p3`：受将局面（`IN_CHECK_FEN`）P0/P3 均 skipped `in_check`、产生 P3' 步、引擎零退出。
- `mate_timing`：`MATE_FEN` 下 `go mate 5 movetime 1200` 在时限内返回 `score mate 1`。
- `r4`：静态检查 0 命中，在线扫描事件与接口 payload 0 违规。

## 目录结构

```
xiangqi-shifu/
├── README.md  HANDOFF.md  DEVELOPMENT_PLAN.md  CHANGELOG.md
├── LICENSE  NOTICE  THIRD_PARTY.md
├── requirements.txt  pyproject.toml  config.example.yaml  glossary.yaml
├── prompts/                 # system.txt / user.j2 / version.txt（解说 Prompt 与版本）
├── profiles/                # jj_xiangqi_720x1600.json（标定）+ templates_*.npz（模板，自举生成）
├── bin/                     # 不入库：pikafish.exe / pikafish.nnue / engine_capabilities.json
├── src/xq/
│   ├── __init__.py  __main__.py  main.py  config.py  protocol.py
│   ├── capture.py           # replay / screencap（adb）+ 双帧稳定
│   ├── reader.py            # Profile、模板自举、90 格分类、屏幕网格→FEN、低置信
│   ├── validate.py          # 7 项严格校验、差分、走子方递推
│   ├── core/                # board.py / rules.py / legal.py(cchess 薄封装) / attacks.py / notation.py
│   ├── engine.py            # UCI 主会话、解析、自愈、能力探测
│   ├── probe/               # session.py（单线程探针）/ probes.py（P0–P14）/ orchestrator.py（预算·缓存·取消）/ parsers.py
│   ├── chain.py             # 链构建 + 5 类一致性检查
│   ├── facts.py             # 事实包与白名单
│   ├── llm.py               # 流式调用、缓存、重试、降级、模板兜底
│   ├── guard.py             # E401–E413 后置校验
│   ├── pipeline.py          # 识别→校验→确认→主分析→探针→链→事实→LLM→归档
│   ├── replay_ops.py        # dump_debug / replay_step / step_commands / probe_position
│   ├── server.py            # FastAPI + WS + token + CSP + 静态挂载 + /calibrate
│   ├── store.py             # SQLite（sessions/positions/analyses/probe_runs）
│   └── export.py            # md / iccs / cn / pgn / chain_json
├── web/
│   ├── vendor/              # xiangqiboardjs（源码）+ jquery 3.5.0（未修改）
│   ├── public/assets/       # boards/xiangqi_gmchess_wood.svg + pieces/gmchess_wood/14 SVG + LICENSE.txt
│   ├── src/                 # api/ board/ components/ pages(App.vue) store.ts types.ts errors.ts
│   └── dist/                # 构建产物（入库，FastAPI 直接挂载）
├── tools/
│   ├── debug_pipeline.py    # 阶段 8 全链路验收
│   ├── check_r4.py          # R4 静态 + 在线检查
│   ├── extract_engine.py    # 7z 解压引擎
│   └── dev/                 # 调研脚本（img_*.py / uci_probe*.py）
├── tests/golden/jj_xiangqi_720x1600/   # 12 张样本截图 + manifest.json + expected_fen.json
└── 运行期生成（不入库）：data/（xq.db, frontend.log）、probe_logs/、debug_out/、captures/
```

## 第三方组件与署名

完整清单（版本、来源、许可、是否随包、是否修改）见 [`THIRD_PARTY.md`](THIRD_PARTY.md)，汇总声明见 [`NOTICE`](NOTICE)。

**棋子与棋盘 SVG（CC-BY-4.0，必须署名）**

- 作者：**Kadagaden**（GitHub：<https://github.com/Kadagaden/chess-pieces>，取用提交 `b035b0cc6a68e9fb99c872c8fe073c3ae3eba8a0`）
- 素材：「gmchess style wood piece set and board」（`xiangqi_gmchess_style_wood/` 14 个棋子 SVG 与 `boards/xiangqi_gmchess_wood.svg`；原为 gmchess 低分辨率 PNG 的矢量重绘）
- 许可：**CC-BY-4.0** — <https://creativecommons.org/licenses/by/4.0/>（全文见 `web/public/assets/pieces/gmchess_wood/LICENSE.txt`）
- 修改：棋子与棋盘 SVG 均经 `svgo` 压缩（`multipass`，`floatPrecision: 0`），视觉不变；未改动图形内容。

**其它主要组件**

| 组件 | 许可 | 随包 | 说明 |
|---|---|---|---|
| Pikafish 2026-09-06 | GPL-3.0 | 否 | 独立进程 + UCI，不链接、不改源码；自行下载 |
| xiangqiboard.js（`c36e104`） | MIT | 是（`web/vendor/xiangqiboardjs/`） | 未修改 |
| jQuery 3.5.0 | MIT | 是（`web/vendor/jquery/`） | 未修改，来自 xiangqiboardjs `docs/js` |
| Vue 3 / Vite 6 / TypeScript / svgo | MIT / MIT / Apache-2.0 / MIT | 构建工具 | 不随包，见 `web/package.json` |
| FastAPI / uvicorn / pydantic / websockets / PyYAML | MIT / BSD-3-Clause / MIT / BSD-3-Clause / MIT | 否（pip） | 后端服务 |
| OpenCV / numpy / openai / Jinja2 | Apache-2.0 / BSD-3-Clause / Apache-2.0 / BSD-3-Clause | 否（pip） | 识别、LLM 客户端、模板 |
| cchess 1.25.5 | LGPL-3.0-or-later | 否（pip） | 规则交叉校验、中文着法 |
| pywebview / pythonnet / pynput | BSD-3-Clause / MIT / LGPL-3.0 | 否（可选 pip） | 仅 `--window` 与热键 |

## 文档索引

- [`HANDOFF.md`](HANDOFF.md) — 交接文档：目录地图、标定参数、实测坑表、调试命令、验收证据、未完成项与 P1/P2 清单、规划书 §13 原文。
- [`DEVELOPMENT_PLAN.md`](DEVELOPMENT_PLAN.md) — v3.1 落地规划（调研核实结论 + 实施方案 + 模块/验收清单）。
- [`THIRD_PARTY.md`](THIRD_PARTY.md) — 第三方组件逐项许可与来源。
- [`CHANGELOG.md`](CHANGELOG.md) — 版本变更记录。
- [`LICENSE`](LICENSE)（MIT-NC）与 [`NOTICE`](NOTICE)。

## 许可

本项目代码以 [MIT-NC（MIT Non-Commercial License）](LICENSE) 发布（Copyright © 2026 ithuaji233），仅限非商业用途；商业使用须事先取得版权持有人的书面许可。第三方组件保留各自许可，见 [`THIRD_PARTY.md`](THIRD_PARTY.md)。
