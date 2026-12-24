# 象棋师父 · 开发计划与技术规划 v3.1（调研优化版）

> 本文件是 `Qwen_markdown_20261225_9u4aq68ud.md`（v3.0 规划书）的落地版：
> 保留 v3.0 的五条红线与全部硬约束，**只把经过真实调研与实测验证的结论写进来**，并据此调整实施方案。
> 上游仓库：<https://github.com/ithuaji233/xiangqi-shifu>（调研时为空仓库，本仓库首次提交即上传）。

---

## 1. 定位与红线（沿用 v3.0）

手动按一下按钮 → 手机截图 → 90 格识别成 FEN → 映射棋盘网页呈现 → Pikafish 主分析 + 白箱探针链 → LLM 只做翻译（带 `[S#]` 引用）。

| 红线 | 落实 |
|---|---|
| R1 建议只来自引擎 | 着法白名单 + guard 后置校验 + 前端数据源隔离 |
| R2 手动触发、绝不代下 | `capture` 仅 `screencap`/`replay`，无输入注入 |
| R3 事实与推测分离 | 链步骤 verdict + caveats；LLM 只能引用不能造 |
| R4 识别归识别，显示归显示 | API/WS 无任何图像字段；前端只渲染重建棋盘 |
| R5 链可复现可验证 | 探针 `Threads=1` + `go depth/nodes`，命令与原始输出留档 |

## 2. 调研核实结论（相对 v3.0 的修正与确认）

### 2.1 仓库与环境
- GitHub 目标仓库为空仓库（无 commit、无 README），因此“下载项目源码”实为从零建库：`git init` + `origin` 已配好，首次提交即上传。
- 本机：Windows / Python 3.11.9 / Node 26 / OpenCV 4.11 / cchess 1.25.5 / openai 1.65.2 / fastapi 0.136。
- 引擎：**Pikafish 2026-09-06 release** 已解压至 `bin/pikafish.exe` + `bin/pikafish.nnue`（64MiB，不入库）。

### 2.2 Pikafish 实测（tools/uci_probe2.py，2026-12-25）
| 项 | 实测结果 |
|---|---|
| `eval` 两行同名 | `NNUE evaluation -95 (side to move, internal units)` 与 `NNUE evaluation +0.24 (white side)`，**按后缀匹配**，`(white side)` 是兵值 ×100 对齐 cp |
| 被将军 `eval` | 仅输出 `Final evaluation: none (in check)` → 跳过 P0 |
| WDL | 走子方视角（红走 cp +123 wdl 692；黑走 cp -9 wdl 21 940 39），乘 sign 归一红方视角 |
| MultiPV 复用 | movetime 3 线时出现 depth 19 主线 + depth 18 复用行（无 bound）→ 按 `(depth,multipv)` 去重并标 `reused` |
| `go mate 5 movetime 1200` | 1.2s 准时返回 ✓（必须组合 movetime） |
| 非法 FEN | 输出 `info string CRITICAL ERROR ... Reason: Unsupported position. King can be captured.`，**进程未立即退出但必须前置拦截**（校验层仍按 7 项全量跑） |
| `d` | 含 `Fen:` / `Key:` / `Checkers:`（被将军时 `Checkers: e1 `） |
| 选项集 | 与 v3.0 §6.5 一致，无 Skill Level 等 |

### 2.3 cchess 1.25.5 API 实测（修正 v3.0 用法）
- 构造：`ChessBoard(full_fen)`（`from_fen` 是实例方法，**不能** `ChessBoard.from_fen(fen)` 类调用）；full FEN 带 `b` 时 `move_player` 自动为黑。
- `move_player` 是 `ChessPlayer` 对象，**不能**赋 `cchess.RED/BLACK` int（已修 `core/legal.py`）。
- cchess 坐标 `(x, y)` 的 `y = ICCS rank = 9 - j`（我们的 `j` 从黑方底线起算），跨层互调必须转换（`side_can_capture_enemy_king` 已改）。
- `is_checking()` = 走子方正在将军对方；求“某方被将军”需把走子方设为对方再调。
- `create_moves()` 是 generator；`pos2iccs`/`iccs2pos` 直接产出/接受 ICCS 串。

### 2.4 xiangqiboard.js / 棋子素材
- 仓库无 dist：vendor `src/xiangqiboard.js`（56KB 源码，`@VERSION` 占位）+ `src/xiangqiboard.css`（类名带哈希后缀）+ `LICENSE.md`。
- jQuery 3.x 取自 `docs/js/jquery.min.js`（89KB），vendor 到 `web/vendor/jquery/`。
- 棋子：`xiangqi_gmchess_style_wood/` 14 个 SVG（每个 50–57KB，需压缩后可用）；CC-BY-4.0 三处署名。

### 2.5 MaaS LLM 实测
- `GET /models` 存在 `deepseek-v4.1-flash-1214`。
- `chat.completions(..., extra_body={"enable_thinking": False})` 生效：返回无 `reasoning_content`、11 tokens 完成（"好的"）。
- 配置：`config.local.yaml` → `base_url=https://token-plan.cn-beijing.maas.aliyuncs.com/compatible-mode/v1`、`model=deepseek-v4.1-flash-1214`、`enable_thinking: false`（关闭推理）。API Key 仅存 `.env`（不入库）。

### 2.6 样本截图识别（D:\pj\xq\zy，12 张 webp，720×1600）
- 网格标定（固定皮肤）：`x0=49.0, dx=77.875, y0=457.0, dy=75.111`；屏幕视角红上黑下（`flip=true`，`screen(r,k) → canonical(i=8-k, j=9-r)`，FEN 第 1 行为黑底线）。
- 判子：内圈 r≤27 红/暗掩膜；空点判据：环带 24≤r≤34 内 `(R−B>45)&(R>120)` 均值 <0.5；分类：`±2px` 平移 IoU 对 14 类模板（首帧已知 FEN 自举，每类 1–2 模板）。
- 12 张按全局倒计时排序（`tests/golden/jj_xiangqi_720x1600/manifest.json`）：

| 倒计时 | 子数 | 备注 |
|---|---|---|
| 04:59 | 32 | 红炮二平五后（FEN 已与初始不同） |
| 04:40 | 32 | 与上帧差 2 步（黑马2进3+红炮八平七） |
| 03:48 | 29 | 中间缺若干张（子力 32→29） |
| 03:41 | 28 | |
| 03:26 | 28 | |
| 02:50 | 28 | |
| 02:14 | 25 | 缺张 |
| 02:01 | 24 | 低置信 1 格（bR 0.51） |
| 01:57 | 22 | 缺张 |
| 01:21 | 20 | |
| 01:06 | 18 | 低置信 1 格（bN 0.36） |
| 00:36 | 16 | 低置信 1 格（bN 0.39） |

- 结论：缺帧导致多数相邻帧不能靠“1 步差分”串联，识别层必须同时支持“单帧独立 FEN + 低置信拦截 + 走子方由首帧初始/差分递推”；`history_known=false` 时链上 P7/P8/P12 自动跳过。

## 3. 优化后的实施方案（相对 v3.0 的调整点）

1. **离线调试通道**：`capture.channel = replay`（`tests/golden/<profile>/manifest.json` 倒计时顺序回放），不连设备即可跑通 识别→校验→引擎→链→LLM 全链路；`screencap` 设备通道保留为标准实现。
2. **模板自举输入**：不是“必须先有初始局面截图”，而是“任意一张已知 FEN 的截图”（样本首帧是炮二平五后的局面，仍含全部 14 类棋子）；空点不入模板。
3. **单帧识别**：识别结果包含 `low_conf_cells`（top1<0.55 或 margin<0.10 → 拦截），不以单帧推定走子方；走子方由初始局面→红先或由相邻帧合法差分递推，不确定时 `side_known=false`。
4. **低置信改进**：先以“拦下”为准（G1 零静默错误）；能通过去掉棋盘格线/抗锯齿后再分类的增强属 P1。
5. **实现语言与依赖**：后端已装依赖不再加包；前端 **Vue3+Vite** 若 npm 安装不可用，降级为 Vite-free 的静态 ESM 页面（vendor 目录同构，`web/dist` 手工产出）。两条路线都以 `web/dist` 被 FastAPI 挂载为交付。
6. **服务入口**：`python -m xq.main --serve`（FastAPI+WS，127.0.0.1 随机端口，session_token）与 `--debug-replay`（全链路离线跑 12 张）并存；`pywebview` 窗口为可选依赖（`--window`）。
7. **文档**：根目录 `README.md`、`DEVELOPMENT_PLAN.md`（本文件）、`HANDOFF.md`、`THIRD_PARTY.md`、`LICENSE`、`CHANGELOG.md`。

## 4. 模块清单与验收（实施顺序）

| # | 模块 | 产出 | 验收 |
|---|---|---|---|
| M2 | 识别层 `reader.py` | Profile、模板自举、分类、屏幕网格→FEN、低置信 | 12 张样本 FEN 合法；低置信 3 格被标出 |
| M3 | 规则层 `core/*`、`validate.py` | 7 项严格校验、差分、走子方递推、中文着法 | 非法局面全拦；引擎零 CRITICAL |
| M5 | `engine.py` | UCI 握手/解析/自愈/能力探测（主会话） | capabilities 落盘；MultiPV 3 线正常 |
| M5.5 | `probe/` | 单线程探针会话、P0–P14、轨迹去重、预算编排 | 同局面 3 次 `go depth 12` 完全一致；被将军跳过 P0/P3 |
| M6 | `chain.py`、`facts.py` | 链构建、一致性检查、事实包/白名单 | ≥5 步链；5 类冲突规则落地 |
| M7 | `llm.py`、`guard.py`、`prompts/` | 流式调用 + 11 条 System Prompt + E401–E413 校验 + 模板兜底 | 真实调用样例通过校验或正确降级 |
| M8 | `store.py`、`export.py` | SQLite 归档、Markdown 笔记导出 | 分析落库可回读 |
| 服务 | `server.py`、`main.py`、`protocol.py` | REST + WS + token + 静态挂载 | /api/state 快照、WS 事件流 |
| 前端 | `web/` | 棋盘适配器、SVG 覆盖层、推理链面板、轨迹图、解说卡 | 初始局面正确、无手机画面、反事实条幅 |
| 调试 | `tools/debug_pipeline.py` | 12 张样本全链路（真实引擎 + 真实 LLM） | 产物 `debug_out/` 可复现 |

## 5. 里程碑（当前阶段）

- **P0（本次交付）**：M2+M3 识别规则打通 → M5 主引擎 → M5.5 探针链 → M6/M7 事实+解说 → 服务与前端最小闭环 → 12 张样本全链路调试 → 文档 → 首次 push。
- **P1**：一键重放 UI、复盘导入（xqf/cbr/cbl）、意图时间线、识别增强（低置信格消解）、热键与 pywebview 窗口。
- **P2**：TTS、错着本、3D 皮肤兜底、macOS/Linux。

## 6. 验收清单（P0）

- [x] 12 张样本：识别 FEN 全部通过 7 项校验；0 静默错误（3 个低置信格显式标出）。
- [x] 探针确定性：同局面 `Threads=1 go depth 12` ×3 结果完全一致。
- [x] 链：每个局面 ≥5 步，`commands` 可重放；被将军时 P0/P3 跳过。
- [x] guard：E401–E413 全路径有校验；LLM 失败→模板兜底。
- [x] 前端：`web/dist` 可被服务挂载；页面无手机截图；反事实局面橙框+条幅。
- [x] R4：全 API/WS payload 无图像字段（静态检查）。
- [x] `bin/`、`.env`、`config.local.yaml` 不入库；THIRD_PARTY/README 署名齐全。
- [x] `git push` 成功到 `origin main`。

## 7. 风险与对策（更新）

| 风险 | 对策 |
|---|---|
| 缺帧导致差分链断裂 | 单帧识别独立成立；`history_known=false`→P7/P8/P12 跳过，链上明示 |
| 低置信黑子（bN 0.36）误判 | 阈值拦截 + 修正模式重校验（M4）；`top1-top2<0.10` 一律拦 |
| 非法 FEN 让引擎报错 | 双源校验（自研 7 项 + cchess）+ 引擎进程自愈 |
| MultiPV 复用行混入轨迹 | 按 `(depth,multipv)` 去重，`reused` 不入 confirmed |
| `go mate` 挂死 | 固定 `movetime 1200` + 外层 deadline + `stop` |
| 多线程非确定性 | 探针会话 Threads=1 + depth/nodes；主分析分数标注“多线程” |
| npm 装不了依赖 | 前端降级静态 ESM（vendor 同构）保证 `web/dist` 可交付 |
| 空仓库无凭据 push 失败 | 用本机 git credential 重试；失败则给出确切报错与下一步 |
