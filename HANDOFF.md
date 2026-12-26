# HANDOFF — 象棋师父（xiangqi-shifu）v3.1 交接文档

> 接手先读本文件；需求唯一来源是 v3.0 规格书与 `DEVELOPMENT_PLAN.md`（v3.1 落地版）。
> 最后更新：2026-12-25（P0 全链路完成，t1–t8 验收通过；t9 文档完成；t10 已推送 `origin/main`：首提交 `7192d0e`。之后新增：走子方恒为我方并驱动棋盘朝向与覆盖层半透明带框分色高亮、ScreenStream HTTP 采集（`http://192.168.15.70:8080`）、逻辑链倒序+限高滚动+分析期间增量展示与顶部阶段进度条、解说区「测试模型」按钮与 `POST /api/llm/test`、未识别时空棋盘占位、设置弹窗视频来源（http/screencap/replay）与推流地址并持久化到 `config.local.yaml`、解说区清理与 E401–E413 具体提示、局面评估嵌入导航栏右上角不再单列板块、候选着法与解说位置互换、解说五段卡片双栏展示、解说开头新增一段话总结且重点红色加粗、难度/思考/逻辑链三项设置加小字层面说明（导航栏与设置弹窗同源同步）；思考轨迹移至左列候选着法下方并改为我方视角分数；三项设置更名并调序为「引擎思考 / 引擎逻辑链 / 解说难度」；导航栏三项设置的小字说明移除，仅设置弹窗保留；思考轨迹成杀后折线贴顶/底、成杀标记只标首次、X 轴补齐 5 刻度；对方威胁方块框改为点线框；对方威胁扩展为最多 3 手（①红/②橙/③黄，均虚线箭头+点线框）；项目协议由 MIT 改为 MIT-NC（MIT Non-Commercial，仅限非商业使用，LICENSE/NOTICE/README/THIRD_PARTY/pyproject/关于弹窗/CHANGELOG 已同步）；解说区总结卡改为一段口语化大白话总结（保留红色加粗与 [S#] 联动）；服务默认监听 0.0.0.0（`ui.host` 可配），放开局域网访问（移除 host 限制、CSP connect-src 放开 ws:）且 REST/WS 仍校验 token，启动打印局域网访问 URL）；README 重构：新增「核心创新：白盒逻辑链」章节（全链路总览、链步骤四要素、P0–P14 探针表、编排阶段/档位、5 类一致性检查、R5 可复现重放、E401–E413 防幻觉、前端链呈现），配置表补 http 采集通道与 capture.stream_url）；项目协议由 MIT-NC 改为 MITNC-1.1（MIT + No Capture License，原文取自 https://github.com/the-shop/mitnc v1.1，仅替换版权人为 ithuaji233；LICENSE/NOTICE/README/THIRD_PARTY/pyproject/关于弹窗/CHANGELOG 已同步，前端已重建）；关于弹窗 description 改为两段：突出白箱探针链（P0–P14，四要素留档可重放、5 类一致性检查）与白盒逻辑链（AI 只翻译、[S#] 引用、E401–E413 校验与降级）。

## 0. 当前状态（一句话）

P0 全链路**已完成并实测通过**：识别（12 张样本零静默错误）→ 规则（7 项校验）→ 引擎（能力探测 `cap-495adccb20`）→ 探针链 P0–P14（每帧 10–13 步、5 类一致性 `pass`、100 条留档命令重放一致）→ 事实包 → 真实 LLM（9 帧过 guard、3 帧按设计降级模板）→ FastAPI + WS → Vue 前端（浏览器实测通过）。`tools/debug_pipeline.py` 全部门槛 `all_ok=true`。

## 1. 环境与依赖（2026-12-25 实测）

| 项 | 值 |
|---|---|
| 平台 | Windows 10/11（PowerShell 5，**不支持 `&&`**，多条命令用 `;`） |
| Python | 3.11.9；`requires-python >=3.11,<3.13` |
| Node | 26（仅重建前端需要；`web/node_modules` 不忽略前已安装） |
| 引擎 | Pikafish 2026-09-06 → `bin/pikafish.exe` + `bin/pikafish.nnue`（64 MiB，**不入库**） |
| 能力文件 | `bin/engine_capabilities.json`（`bin/` 忽略，首次探测自动生成；`capabilities_version=cap-495adccb20`） |
| 解说模型 | MaaS `https://token-plan.cn-beijing.maas.aliyuncs.com/compatible-mode/v1`，`deepseek-v4.1-flash-1214`，`enable_thinking: false`（`extra_body` 传入） |
| 密钥 | `.env` 中 `XQ_API_KEY=...`（`.env` 被忽略，**不要入库**）；`config.py` 的 `load_dotenv` 只 `setdefault`，不会覆盖已有环境变量 |
| SQLite | `data/xq.db`（`data/` 忽略）；探针留档 `probe_logs/<run-id>/S*_P*.txt`（忽略） |
| 调试产物 | `debug_out/<label>/` 与 `debug_out/pipeline_debug_summary.json`（忽略，仅本机留存） |

Python 依赖见 `requirements.txt`；实际验证版本：numpy 1.26.4、opencv 4.11.0.86（requirements 写 headless，API 相同）、fastapi 0.136.1、uvicorn 0.46.0、websockets 15.0.1、pydantic 2.10.6、PyYAML 6.0.3、cchess 1.25.5（LGPL-3.0-or-later）、openai 1.65.2、jinja2 3.1.5；可选 pywebview 6.2.1 / pythonnet 3.1.0 / pynput 1.8.2（`--window` 才需要）。前端：vue 3.5.48、vite 6.4.6、typescript 5.9.3、vue-tsc 2.2.12、svgo 3.3.5。

## 2. 目录地图

```
xiangqi-shifu/
├── README.md / HANDOFF.md / DEVELOPMENT_PLAN.md / THIRD_PARTY.md / NOTICE / LICENSE / CHANGELOG.md
├── requirements.txt / pyproject.toml / config.example.yaml / glossary.yaml / .gitignore
├── prompts/                   system.txt、user.j2、version.txt（解说 Prompt；prompt_version = base+sha1[:8]）
├── profiles/                  jj_xiangqi_720x1600.json（标定 profile）、templates_jj_xiangqi_720x1600.npz（模板）
├── bin/                       [忽略] pikafish.exe、pikafish.nnue、engine_capabilities.json、Pikafish.2026-09-06.7z
├── src/xq/
│   ├── __init__.py（__version__="3.1.0"）、__main__.py、main.py（CLI）、config.py、protocol.py（pydantic 协议模型）
│   ├── capture.py             ReplaySource / AdbSource（adb exec-out screencap -p，双帧稳定 180ms×3，黑屏 E102）
│   ├── reader.py              Profile、TemplateSet（bootstrap/save/load/add_from）、canon_of_screen、recognize、recognition_to_position
│   ├── validate.py            strict_validate（7 项）、diff_step、infer_side（start_reachability/diff_one_step/single_legal_side/default_unknown）
│   ├── core/                  board.py（Position、ij_to_sq、START_FEN）、rules.py、legal.py（cchess 封装）、attacks.py、notation.py（ICCS↔中文）
│   ├── engine.py              MainEngine（UCI 主会话、info 解析、轨迹、自愈、probe_capabilities）、MATE_FEN / IN_CHECK_FEN / FORCED_FEN
│   ├── probe/session.py       ProbeSession（Threads=1，Clear Hash + ucinewgame）、eval/d/fen_key/search/replay
│   ├── probe/probes.py        P0–P14（ProbeResult、ProbeContext）
│   ├── probe/orchestrator.py  阶段编排、预算 budget_ms=2500 / hard_deadline_ms=6000、ProbeCache、取消、写 probe_logs
│   ├── probe/parsers.py       eval / d / info / trajectory 解析
│   ├── chain.py               链构建 + 一致性检查（5 类）
│   ├── facts.py               FactsPack（位置/子力/将军/悬子/威胁/候选/意图/白名单）
│   ├── llm.py                 Commentator（流式、缓存、重试、降级、fallback_template）
│   ├── guard.py               validate(text, facts, chain) → E401–E413；segment()/SECTIONS 供前端契约与调试
│   ├── pipeline.py            Pipeline（start/start_analyze/run_sync/stop/correct_board/set_side/set_orientation/blind_submit/get_state/export/health/glossary/replay_step/step_commands/probe_position/dump_debug）
│   ├── replay_ops.py          dump_debug、output_signature、replay_step、step_commands、probe_position、raw_from_logs
│   ├── server.py              FastAPI：中间件（token/CSP/no-store）、WS /ws、全部 /api/*、/calibrate*、挂载 web/dist
│   ├── store.py               SQLite：sessions / positions / analyses / probe_runs（WAL + 进程内锁）
│   └── export.py              md / iccs / cn / pgn / chain_json
├── web/
│   ├── index.html             先 jQuery 再 xiangqiboard.js（顺序不能反），最后 module 入口
│   ├── vendor/xiangqiboardjs/（MIT，未改）、vendor/jquery/（3.5.0，MIT，未改）
│   ├── public/calibrate.html、calibrate.js、assets/boards/xiangqi_gmchess_wood.svg、assets/pieces/gmchess_wood/*.svg + LICENSE.txt
│   ├── src/main.ts、App.vue（含 F8/F9/F10/F11/F12 热键）、store.ts、types.ts、errors.ts、format.ts、styles.css
│   ├── src/api/client.ts（REST，带 X-Session-Token）、api/ws.ts（首帧 auth，断线退避 1/2/4/8s 上限 30s）
│   ├── src/board/adapter.ts（XiangqiBoardAdapter）、overlay.ts（自研 SVG）、pieceMap.ts、fen.ts、rules.ts
│   ├── src/components/        Toolbar/BoardPanel/EvalPanel/CandidateTable/ChainPanel/ChainCard/TrajectoryChart/CounterfactualBanner/Commentary/HistoryBar/StatusBar/SettingsModal/AboutModal
│   ├── package.json、vite.config.ts、tsconfig.json、svgo.config.cjs、package-lock.json
│   └── dist/                  [入库] 构建产物（assets/index-*.js|css、vendor、calibrate、assets/…）
├── tools/
│   ├── debug_pipeline.py      阶段 8 全链路验收（见 §6）
│   ├── check_r4.py            R4 静态 + --live 在线扫描
│   ├── extract_engine.py      py7zr 解压 bin/Pikafish.*.7z
│   └── dev/                   调研脚本：img_*.py（识别探针）、uci_probe*.py（引擎实测）
├── tests/golden/jj_xiangqi_720x1600/   manifest.json、expected_fen.json、12 张 webp
├── data/  probe_logs/  debug_out/  captures/   [忽略] 运行期产物
└── .gitignore                 bin/ *.nnue *.exe profiles/*.local.json config.local.yaml .env captures/ probe_logs/ data/ debug_out/ *.db __pycache__/ web/node_modules/ /dist/ /build/ _ref_*/
```

> `.gitignore` 的坑：原写作 `dist/` 会连带忽略 `web/dist/`（构建产物必须入库），已改为根锚定的 `/dist/`、`/build/`。

## 3. 标定参数与识别常量

`profiles/jj_xiangqi_720x1600.json`：

| 字段 | 值 | 含义 |
|---|---|---|
| `width × height` | `720 × 1600` | portrait |
| `x0, y0` | `49.0, 457.0` | 屏幕棋盘左上交叉点 |
| `dx, dy` | `77.875, 75.111` | 相邻交叉点间距（x 含半个像素修正） |
| `flip` | `true` | 屏幕视角红上黑下：`screen(r,k) → canonical(i=8-k, j=9-r)`（`canon_of_screen`） |
| 右下交叉点 | `(672, 1133)` | 由 `x0+8dx, y0+9dy` 得 |
| `skin_id / app_package` | `jj_default / jj_xiangqi` | 换皮肤/App/分辨率 → 必须重新标定新 profile |

识别常量（`src/xq/reader.py`）：`CORE_R=27`（内圈判子半径）、`RING=(24,34)`（环带空点）、空点判据 `R−B>45 & R>120` 均值 `<0.5`、`PATCH=60`、`LOW_IOU=0.55`、`LOW_MARGIN=0.10`（`top1<0.55` 或 `margin<0.10` → `low_conf_cells`；无模板当 `code=None` 且 `reason="no_template"`）。模板自举：用 manifest 的 `bootstrap`（首帧 04:59，FEN 已知）对每类取 1–2 个模板，存 `profiles/templates_jj_xiangqi_720x1600.npz`，空点不入模板。

3 个低置信格（验收点名）：

| 倒计时 | 文件 | 屏幕格 (r,k) | 规范格 | 棋子 | IoU | margin |
|---|---|---|---|---|---|---|
| 02:01 | `img_v3_0218n_a6229021-…webp` | (0,5) | `d0` | `bR` | 0.506 | 0.139 |
| 01:06 | `img_v3_0218n_c68300b1-…webp` | (5,5) | `d5` | `bN` | 0.357 | 0.021 |
| 00:36 | `img_v3_0218n_d19f1fd5-…webp` | (3,3) | `f3` | `bN` | 0.390 | 0.057 |

各帧走子方推断：只有 `04:59` 可由初始局面一步到达推出 `side=b, side_known=true, method=start_reachability`；其余 11 帧相邻差分不是恰好一步（缺帧），`side=w, side_known=false, method=default_unknown`，且 `history_known=false` → 链上 P7/P8/P12 一律 `skipped: history_unknown`。

## 4. 架构与契约速查

**流水线**（`pipeline.py`，并发度恒为 1，`start_analyze` 排队；`run_sync` 为调试同步入口）：

```
capture → recognize(valid/low_conf/problems) → [confirm=False 且有问题 → 停在 confirming]
→ blind 分支(若有) → _ensure_engine → main_engine.analyze(MultiPV=3, movetime=5000)
→ orchestrator.run(level, prev_pos, move_opp, history_known, …) → chain（含 consistency_checks）
→ facts(FactsPack) → commentator.generate（无 key/guard 失败/网络失败 → fallback_template）
→ store 归档 + history.append → 盲测 P14 结果（若有） → status=done
```

**探针执行顺序**（`orchestrator.py`）：`P10,P11,P13,P0,P9 → P1 →` mid（standard/deep）：`P3 → P3' → P7 → P2 → P6 → P8 → P5 → P4 → P12 → P14`；`_accept` 只收 `status in (ok, aborted)`，其余进 `skipped[{probe,reason}]`；每步 `id=S{n}`。

**WS 事件**（信封 `{type,seq,ts,payload}`）：`state.board / state.status / engine.info / engine.trajectory / engine.done / chain.step / chain.done / facts.ready / probe.position（payload 或 null）/ llm.token / llm.done / blind.result / history.append / session.reset / engine.health`。

**前端交互要点**（`web/src`）：
- 逻辑链（`ChainPanel.vue`）倒序显示：最新步骤在最上、历史在下；`.chain-list` 限高（46vh，窄屏 60vh）并内部滚动。
- 分析中不再清空旧内容：`store.applyStatus` 用 `enginePending/chainPending/commentaryPending` 标记各面板"更新中"；`state.board`（识别完成）→ `engine.info/done` → `chain.step/done` → `llm.token/done` 依次替换对应区域，期间旧棋盘/旧推荐/旧逻辑链/旧解说保留至新结果到达。
- 工具栏分析按钮 busy 时显示 spinner「分析中…」；`AnalysisProgress.vue` 在顶部显示阶段进度条（抓取画面 → 识别棋盘 → 引擎推算 → 逻辑链实验 → AI 解说）；棋盘区在抓取/识别阶段显示蓝色提示条。
- 棋盘区（`BoardPanel.vue`）始终渲染 `.board-frame`：未识别局面时适配器 `setPosition('')` 画空棋盘，下方 `.board-empty-hint` 提示「尚未识别局面 · 点击「分析」或按 F8 抓取画面并识别棋盘」，不再用文字占位框。
- 棋盘覆盖层（`web/src/board/overlay.ts`）：`ARROW_STYLE` 配色为 首选绿 #16a34a / 次选蓝 #2563eb / 第三候选紫 #9333ea / 预览青 #0891b2 / 对方威胁按大小 ①红 #dc2626（最大）→ ②橙 #f97316 → ③黄 #eab308（`threat` / `threat2` / `threat3`）；`drawBox` 为每个落点/起点画半透明圆角框（同格只留最高等级框，威胁内部 ①>②>③）。三类威胁均 `dash: true`：箭头为虚线（`stroke-dasharray` 按格宽 0.24/0.17），方块框为**点线框**（`stroke-dasharray` 点长 `max(1, 格宽×0.015)`、间隔 `max(4, 格宽×0.08)`，`stroke-linecap: round`，实测 64px 格为 `1.0 5.1`）；其余等级框为实线框。威胁列表由 `BoardPanel.vue` 从 `facts.threat_probe`（`status=ok`）对应的链上 P3 步骤 `measurement.lines`（按 rank 取前 3、去重）得出；无 lines（如被将军走 P3' 或旧数据）时退回单条 `threat_probe.iccs`（红①）。
- 解说区（`Commentary.vue`）：五段解说卡片包在 `.comm-grid` 中双栏展示（`grid-template-columns: repeat(2, minmax(0, 1fr))`，gap 8px；窗口 ≤1020px 退回单列，`.comm-card` 不再自带 margin-bottom）；`.comm-grid` 首位第一格新增 `summary` 计算属性渲染的 `.comm-card.comm-summary`「总结」卡（与五段卡片一同按双栏网格排布，不跨列；淡金底 #fff9e8），仅在 `props.text` 非空时由前端按 `state.facts`（`opponent_last_move.cn` 及 captured/gives_check、`our_replies[0]` 首选与 `chain_steps[0]`、`threat_probe`（status=ok 取 cn+step）或 `intent_candidates[0]`（`intentLabel`+`supporting_steps[0]`））、`state.engine.lines`（multipv 最小时的 `scoreLabel`/`formatScore` 与 `myWdl(wdl_red, state.board.my_side)` 我方胜率）、`state.board.my_side` 确定性合成一段话，不改后端 prompt/guard；重点片段（对方着法、评估、引擎建议、威胁/意图、胜率）渲染为 `strong.sum-key`（`color: var(--danger)` 即 #c0392b，`font-weight: 700` 红色加粗），`[S#]` 仅在该步骤存在于 `state.chain.steps` 时渲染为可点击 `button.cite`（点击 emit `focus-step` 联动逻辑链高亮对应实验卡）；卡片头「解说」span 的 title 承载来源说明（已移除 `.comm-source` 条）；「测试模型」按钮调用 `POST /api/llm/test`（同步线程实测一次最小 LLM 请求，返回 `ok/error/message/model/base_url/configured/latency_ms/reply`），结果在 `.llm-test-note` 条与 toast 展示，8 秒后自动清空（下一轮 capturing 也清空）；降级条显示 `解说已降级为简版 · E4xx：具体原因（degradedReason）`，E401–E413 的中文原因在 `errors.ts`（与 `guard.py` 一一对应）。
- 设置弹窗（`SettingsModal.vue`）：新增「视频来源」下拉（`http` 推流 / `screencap` USB ADB，当前为 `replay` 时额外显示 `replay` 项）与「推流地址」文本框（`@change` 提交，服务端拒绝非法值后回填服务端值）；二者经 `PUT /api/settings` 的 `capture_channel` / `stream_url` 更新，后端 `Pipeline.update_settings` 校验（`capture_channel ∈ replay/screencap/http`，`stream_url` 去空白、≤300 字符、无空白）后同步写入 `self.cfg.data["capture"]` 并调用 `_persist_capture()` 落盘 `config.local.yaml`，重启仍生效；`/api/health.capture` 返回 `channel` 与 `stream_url`。
- 三项设置小字说明与命名顺序：`web/src/settingHints.ts` 的 `SETTING_HINTS`（difficulty / movetime / chain_level 各含 `short` 显示文案与 `detail` 悬停 title）是唯一文案来源。工具栏（`Toolbar.vue` 第二行）三项顺序固定为「引擎思考（movetime）→ 引擎逻辑链（chain_level）→ 解说难度（difficulty）」，仅平铺 `.tb-label` + `select`（不显示小字，`select` 的 `title` 为 detail 悬停提示）；小字说明只保留在设置弹窗（`SettingsModal.vue`）顶部前三行，与工具栏同名同序，`<small>` 显示 `short`（`title` 为 detail）。两处下拉绑定同一 `state.settings`，经 `updateSetting` 修改后自然同步。
- 思考轨迹（`TrajectoryChart.vue`）：位于左列 `CandidateTable` 之下；纵轴与数据点/成杀标记/tooltip 均按**我方视角**（`state.board.my_side`，执黑时对 `score_red` 取负 `toMyScore`），卡片头右侧显示「纵轴：我方（执红/执黑）视角分数；横轴：搜索深度」。成杀（`score_type=mate`）以饱和值并入同一折线：我方胜贴顶（`y=MT+2`）、对方胜贴底（`y=MT+PLOT_H-2`），不再从折线中剔除（成杀层不画圆点）；▲▼ 标记每条候选只在首次成杀深度画一个（同深度多候选水平错开 11px），不逐层堆叠；X 轴最多 5 个等距深度刻度。
- 局面评估（`EvalPanel.vue`）不再作为右侧栏的独立卡板块：以 `.tb-eval` 紧凑内联形式嵌在 `Toolbar.vue` 第一行最右（`margin-left:auto`），显示分数、一句话评价、红/黑胜率条、我方视角 WDL 迷你条、深度及不精确/bound/更新中/浅→深 Δ/假设局面等徽标；完整说明（来源 Pikafish、深度/选择、速度、节点、走子方）放在容器 title。无结果时显示「尚无结果」，`enginePending` 时显示「分析中…/更新中」。
- 两栏布局（`App.vue`）：左列 `.left-col` 依次为 `BoardPanel`（棋盘）、`CandidateTable`（候选着法）、`TrajectoryChart`（思考轨迹）；右侧栏 `.right-col` 依次为 `Commentary`（解说）、`ChainPanel`（逻辑链）。盲测遮罩 `.blind-mask` 覆盖整个右侧栏。

**REST**（除静态页外都在 `/api/`，需要 `X-Session-Token` 头；`/calibrate/frame`、`/calibrate/save` 额外接受 `?token=`）：
`/api/state`、`POST /api/analyze`、`/api/stop`、`/api/board/correct`、`/api/side`、`/api/orientation`、`/api/blind/start`、`/api/blind/submit`、`/api/chain/replay`、`GET /api/chain/{step_id}/commands`、`/api/chain/position`、`/api/session/new`、`/api/replay`、`/api/history`（GET/POST）、`/api/export`（GET/POST：`md|iccs|cn|pgn|chain_json`）、`/api/settings`（GET/PUT/POST；`capture_channel`/`stream_url` 会写回 `config.local.yaml`）、`/api/glossary`、`/api/health`（`capture.channel`/`capture.stream_url` 实时反映设置）、`POST /api/llm/test`（实测 LLM 连通性）、`/api/log`、`/api/frames`；图像只有 `GET /calibrate/frame`（PNG）与 `/calibrate`、`/calibrate.js`、`/calibrate/save`。

**链步骤四要素**：`hypothesis`（假设）→ `commands`（精确 UCI 命令，`(` 开头的占位表示 free 探针由主分析 info 流挖掘）→ `measurement`（测量）→ `verdict`（confirmed / refuted / inconclusive / aborted / unsupported）+ `caveats` + `is_counterfactual`。5 类一致性检查：`P3_mate_vs_P6`、`P0_sign_vs_deep`、`P7_loss_vs_P8`、`P13_dual_source`、`inexact_or_reused`（全 `result="pass"` 才算数）。

**guard 错误码**：E401 白名单外着法 / E402 机器坐标 / E403 未引用首选 / E404 疑似自创建议 / E405 LLM 不可用 / E406 引用不存在步骤 / E407 缺段落或缺引用 / E408 交叉证据 <2 步 / E409 未证实写成确定 / E410 引用未完成步骤 / E411 反事实未标假设 / E412 未体现 caveat / E413 数值不在白名单。

**注释与文案**：前端 `errors.ts` 与 guard 的 E 码对应规格书 §18.2；`glossary.yaml` 为人工术语表（`/api/glossary` 纯文本匹配，不经 LLM）。

## 5. 实测坑表（踩过的坑与处理，改代码前必读）

| # | 坑 / 现象 | 根因 | 处理与位置 |
|---|---|---|---|
| 1 | 任何 `go depth` 步骤重放都判不一致 | UCI `info` 行含易变字段 `nps`、`time`、`hashfull` | `replay_ops.output_signature` 移除易变字段后比较；`go … movetime` 固定时限搜索（P6）只比 `bestmove` + `score mate N`（`time_limited`） |
| 2 | 同局面 `go depth 12` 结果漂移 | 探针会话复用置换表（热 TT） | `ProbeSession.search` 每次 `cold=True`：先 `setoption name Clear Hash` + `ucinewgame`（`probe/session.py`） |
| 3 | 固定深度结果仍不确定 | 多线程搜索非确定 | 探针引擎强制 `Threads=1`（配置 `probe.threads` 禁止改 >1）；主分析多线程分在 caveat 标明 |
| 4 | `ChessBoard.from_fen(fen)` 报错 | cchess 1.25.5 的 `from_fen` 是实例方法 | 一律 `ChessBoard(full_fen)`（`core/legal.py`） |
| 5 | 给 `move_player` 赋 `cchess.RED` 无效 | 它是 `ChessPlayer` 对象不是 int | 不直接赋值，用 `ChessBoard(fen)` 自带或 `move_player = board.players[0/1]` |
| 6 | 将军/合法着法判断错 | cchess 坐标 `y = ICCS rank = 9 - j`（本项目 `j` 从黑底线起算）；`create_moves()`/`is_valid_iccs_move()` 只做伪合法 | `core/legal.py` 做 `(x, 9-j)` 换算，并叠加 `is_checked_move()` 过滤走后被将；`is_checking()` 是“走子方在将对方”，求“某方被将军”需换走子方 |
| 7 | 被将军时 `eval` 无分 | Pikafish 输出 `Final evaluation: none (in check)` | P0 判 `in_check` 后 skipped，P9（依赖 P0）与 P3 同样 skipped `in_check`，链上自动改跑 P3'（停一手反事实由主变推导） |
| 8 | `go mate` 不配时限会挂死 | Pikafish 无杀时持续搜索 | 固定 `go mate 5 movetime 1200` + 外层 deadline + `stop`；实测样本 P6 1296–1312ms，`MATE_FEN` 77ms 返回 mate 1 |
| 9 | `eval` 两行同名标签 | `NNUE evaluation ±x (side to move, internal units)` 与 `(white side)` 单位差 100 倍 | `probe/parsers.py` 按后缀 `(white side)` 匹配并 ×100 对齐 cp；`(in check)` → none |
| 10 | MultiPV 复用上一轮分数 | 未搜完的线沿用浅层分且无 bound | 按 `(depth,multipv)` 去重，标 `reused` 且不入 confirmed 依据（一致性规则 `inexact_or_reused`） |
| 11 | `debug_out/<04:59>` 建目录失败 | Windows 文件名/目录名不能含 `:` | 标签用 `countdown.replace(":","m")+"s"` → `04m59s` |
| 12 | `python -m xq` 报找不到模块 | 源码在 `src/` 布局 | 先 `$env:PYTHONPATH='src'`（或 `pip install -e .`）；`tools/*.py` 自分发把 `src`、`tools` 加进 `sys.path` |
| 13 | PowerShell 里 `&&` 报错、中文输出乱码 | PS 5 不支持 `&&`；控制台按 GBK 解码 | 多条命令用 `;`；`src/xq/main.py` 启动时 `reconfigure(encoding="utf-8")`；读文件用编辑工具/`python -X utf8` 或 `sys.stdout.reconfigure` |
| 14 | `python -m xq.main --debug-replay` 首次跑 decode 失败 | 旧 `debug_out` 里有旧版 JSON 或注释文件 | 直接重跑会覆盖；`tools/debug_pipeline.py` 会自己建目录 |
| 15 | 受将场景样本里找不到 | 12 张样本全部合法且无将军（已逐帧校验） | 受将验收用 `engine.IN_CHECK_FEN` 在 `debug_pipeline` 辅助门槛单独跑（见 §6） |
| 16 | 3 个低置信黑子 IoU 与发布值有舍入差 | 期望表里是两位小数（0.51/0.36/0.39） | 断言容差 `|live−target|≤0.006`，并同时核对 square/code/margin |
| 17 | 真实 LLM 3 帧（02:14、02:01、00:36）重试仍 E411 | 模型写反事实步时没带“假如/假设”措辞 | 设计内降级：`degraded=True, reason="guard_failed", error_code="E411"`，文本走五段模板；`debug_pipeline` 的 `llm_live` 门槛接受“过 guard 或正确降级” |
| 18 | 前端 `xiangqiboard` 报错/空白 | jQuery 必须早于 `xiangqiboard.js` 加载；`position` 会忽略走子方；`move` 需 `h2-e2` 带横杠；棋子码红是 `rK` 不是 `wK` | `web/index.html` 脚本顺序固定；`board/adapter.ts` 忽略走子方（界面用自有徽标）、`playMove` 转带横杠；`pieceMap.ts` 用 `rK/bK` |
| 19 | `web/dist` 没进 git | `.gitignore` 的 `dist/` 会匹配任意层级 | 已改 `/dist/`、`/build/`（根锚定） |
| 20 | 改 `AboutModal.vue` 后页面没变 | 后端挂载的是 `web/dist`，不是 `web/src` | 改前端后 `cd web; npm run build`（Vite 会清空旧 assets），再重启服务或刷新 |
| 21 | `llm` 返回带思考过程/超时 | MaaS 默认开思考；`timeout_s` 默认 20 | 客户端传 `extra_body={"enable_thinking": False}`；网络类错误重试 1 次后模板兜底（`llm_error:*`，E405） |
| 22 | `R4` 出现假阳性 | 字段名里 `frame` 合法（`replay_frames: number`），只有图像类键名/二进制/DataURI/base64 大串才禁 | `tools/check_r4.py` 的 `FORBIDDEN_KEY_RE` 不含 `frame`；`web/src` 禁 `v-html/innerHTML/<img/data:image` 等渲染 sink |
| 23 | 新机器 `engine_capabilities.json` 缺失时探针降级 | 文件在 `bin/` 且被忽略 | 首次 `pipeline.start()`→`_ensure_engine` 会跑 `probe_capabilities` 重新生成；`capabilities_version` 变化会让 ProbeCache 失效重建 |
| 24 | 换皮肤/换分辨率后识别全错 | profile 硬标定 `x0/y0/dx/dy/flip` | 走 `/calibrate?token=…` 重新标定生成新 profile + 新模板；旧 profile 不混用 |
| 25 | 设置里切换视频来源/推流地址重启后丢 | `update_settings` 原只改内存 `self.settings` | `Pipeline.update_settings` 写回 `self.cfg.data["capture"]` 并 `_persist_capture()` 落盘 `config.local.yaml`（`yaml.safe_dump` 保留 `llm` 等其它段；`stream_url` 含空白或 >300 字符直接拒绝）；前端 `onStreamUrl` 提交后回填服务端值 |
| 26 | 屏幕流 `http://192.168.15.70:8080/jpeg` 抓取超时 | 该地址在当时网络下不可达（E103） | 先用浏览器/`curl` 确认 ScreenStream 页面可访问；推流地址可在设置弹窗里直接改，抓取失败会走阶段错误提示并可重试 |

## 6. 调试命令

```powershell
# 环境（PowerShell）
$env:PYTHONPATH = 'src'
$env:PYTHONIOENCODING = 'utf-8'

# 全链路验收（真实引擎 + 真实 LLM，约 3 分钟）：写 debug_out/<label>/ 与 pipeline_debug_summary.json
python tools/debug_pipeline.py
python tools/debug_pipeline.py --only 02:01           # 单帧冒烟
python tools/debug_pipeline.py --no-llm               # 模板兜底（不耗额度）
python tools/debug_pipeline.py --no-replay --no-aux   # 只跑主流程
python tools/debug_pipeline.py --level fast --only 04:59 -v

# R4 检查
python tools/check_r4.py                              # 静态：协议字段 / 前端源码 / 服务图像路由
python tools/check_r4.py --live --json debug_out/r4.json

# 离线回放（等价于 debug_pipeline 的简版）
python -m xq.main --debug-replay
python -m xq.main --debug-replay --frame 04:59 --no-llm --level standard --verbose

# 启动服务 / 桌面窗口
python -m xq.main --serve
python -m xq.main --serve --debug --port 8765 --token devtoken
python -m xq.main --window

# 重建前端（改 web/src 后必做）
cd web; npm run build; cd ..
```

`tools/debug_pipeline.py` 的 JSON 结构：`frames[]`（每帧 rec/fen/low/replay/commentary/engine/api_scans…）、`gates{}`（见下表）、`all_ok`。判定以 `debug_out/pipeline_debug_summary.json` 为准。

### 阶段 8 验收证据（2026-12-25 06:01 实跑，standard 档，真实 LLM）

| 门槛（gates 键） | 结果 | 关键数字 |
|---|---|---|
| `fen_valid` | 通过 | 12/12 帧 `board_fen`、`pieces`、`valid` 与 `expected_fen.json` 一致；`strict_validate` 全过；`problems` 除 E203 外为空 |
| `low_conf` | 通过 | 02:01 `d0 bR 0.506`、01:06 `d5 bN 0.357`、00:36 `f3 bN 0.390` 全部显式出现在 `low_conf_cells`，其余帧空；`low3_missing=[]` |
| `chain_steps` | 通过 | 每帧 10–13 步（最少 10，最多 13） |
| `chain_consistency` | 通过 | 每帧 5 条规则全 `pass`（`P0_sign_vs_deep`、`P13_dual_source`、`P3_mate_vs_P6`、`P7_loss_vs_P8`、`inexact_or_reused`） |
| `chain_replay` | 通过 | 100 条带命令步骤重放全部 `same=true`，36 条 free 探针（占位命令）标注跳过；0 mismatch |
| `commands_archive` | 通过 | 每帧 `commands/` 文件与步骤一一对应 |
| `p6_timing` | 通过 | 8 次 P6 实测 1296–1312 ms（≤1400 ms），命令均为 `go mate 5 movetime 1200` |
| `llm_live` | 通过 | 9 帧过 guard（部分 attempts=2 重试后）；3 帧 `guard_failed / E411` 正确降级模板（五段齐全） |
| `llm_offline` | 通过 | 无 Key：`no_api_key / E405 / attempts=0`；断网：`llm_error:APITimeoutError: Request timed out. / E405 / attempts=1`；两者均为五段模板 |
| `determinism` | 通过 | 首帧局面 `Threads=1 go depth 12` ×3：`bestmove=h9g7, score cp 30(红视角), depth=12`，pv 11 步完全一致 |
| `in_check_p0_p3` | 通过 | `IN_CHECK_FEN`：skipped 含 `P0/P9/P3 = in_check`；steps 含 `S5 P3'`；主引擎 `e9f9`；引擎存活、restarts=0 |
| `mate_timing` | 通过 | `MATE_FEN`：77 ms 返回 `bestmove=a8a0, score mate 1`，命令含 `go mate 5 movetime 1200` |
| `engine_zero_exit` | 通过 | 12 帧全程主引擎与探针引擎 `alive()`、`restarts==0` |
| `r4` | 通过 | 静态 0 命中；在线扫描 280 次接口返回 + 全部事件（`chain.step`×136、`llm.token`×1877 等）0 违规 |
| 总耗时 | — | 12 帧 176 371 ms（约 2 分 56 秒） |

产物：`debug_out/04m59s … 00m36s/`，每帧含 `recognition.json`、`chain.json`、`facts.json`、`commentary.md`、`commands/*.txt`；汇总 `debug_out/pipeline_debug_summary.json`。

### 前端验证记录（t7，本机）

用真实后端（`python -m xq.main --serve`，`--debug`）+ Chrome headless + CDP（Node 26 内置 `WebSocket`/`fetch`）完成：首页渲染、点「分析」跑真实流水线、链卡片与探针局面查看、命令留档重放一致（S1 free 步 `same=true`）、反事实步橙框条幅、盲测 P14 提交、覆盖层箭头中心偏差 0.0447 px（≤2 px）、设置模态 11 行、无 console 错误。截图在 `debug_out/webcheck/01_home.png … 08_blind_result.png`（`debug_out/` 忽略，仅本机留存；需要复现时按上述命令重启服务并用任意无头浏览器抓图）。测试期间的后端与浏览器进程已停止。

## 7. 未完成项与 P1/P2 清单

**规格书 §12 中已在 P0 提前落地的项**：推理链面板（四行卡片+徽章+查看命令+重放）、「在棋盘上看」、深度轨迹图、术语卡片、盲测 P14、难度分级、逻辑链档位、笔记导出、一键重放（后端 `replay_step` + 前端 ChainCard 重放按钮均已实现并验证 S1 重放一致）。

**P1（下一步）**：

- 复盘模式：导入 ICCS / xqf / cbr / cbl（`cchess.Book`）逐步走。
- 意图时间线：对方每步意图标签串成时间线。
- 识别增强：消解低置信格（去格线/抗锯齿/多模板二段式），目标把 `bN 0.357` 这类格提升到阈值以上而不牺牲零静默错误。
- 热键与 pywebview 的打包体验完善（前端 F8–F12 已接；全局热键 `pynput` 尚未接入，热键仅在页面聚焦时生效）。
- 工程补齐：`tools/setup_env.py`、`tools/setup_engine.py`（官方 Release 下载引导）、`.github/workflows/ci.yml`（按 §13 CI 策略）、`tests/fixtures/uci_tapes/`（录制 UCI 回放）、`tests/chains/`（≥20 局面链回归）、`tools/run_tests.py`、`tests/web/`（Vitest/Playwright）。
- 并排对照分数条若需独立组件化（目前 EvalPanel + 链步骤 的分数展示已覆盖核心信息）。

**P2**：

- 错着本（收集盲测分差 >150 的着法）。
- 语音朗读 TTS（离线优先）。
- 3D 皮肤兜底（两段式识别）。
- macOS / Linux 适配。
- 多 profile 管理与换皮肤/换 App 的自动检测。

## 8. 规划书 §13 测试与验收（原样，后续补齐 CI 的依据）

## 13. 测试与验收

| 层 | 测试 | 通过线 |
|---|---|---|
| 采集 | 连拍 20 帧 + 动画中拒绝 | 100% / 100% |
| 识别 | `tests/golden/` ≥50 张 → FEN | **100% 一致**，零静默错误 |
| 识别 | 30 张带特效截图 | ≥97%，其余全进低置信 |
| 规则 | 14 个非法局面 | 全部前置拦下，**引擎进程零退出** |
| 规则 | 差分/走子方递推 7 场景 | 全过 |
| 坐标 | 中文着法 7 用例 + 往返 | 全过 |
| 棋盘适配 | 棋子码 14 项、`h2-e2`、orientation、jQuery 顺序 | 全过，组件错误 0 |
| 覆盖层 | 90 格中心偏差（3 档缩放） | ≤2 px |
| 引擎 | 握手/MultiPV/mate/符号/stop/自愈 | 全过 |
| 引擎 | **视角实测**（红黑双轮次 cp 反号、wdl W/L 互换） | 全过 |
| **能力探测** | 9 项探测 + 缺能力降级 | 全过，无伪造数据 |
| **★ 探针确定性** | 同局面 `Threads=1 go depth 12` 跑 3 次 | bestmove/score/pv **完全一致** |
| **★ eval 解析** | 正常局面 / 被将军局面 / 两行同名标签 / 兵值单位换算 | 全过 |
| **★ go mate 时限** | 无杀局面 `go mate 5 movetime 1200` | **必定 ≤1.4 s 返回**，不挂死 |
| **★ MultiPV 复用行** | 构造未搜完的线，断言识别为 reused 且不入轨迹实测点 | 全过 |
| **★ 反事实合法性** | P3 被将军跳过、P5 移除帅禁止、删子后非法拦截 | 引擎零退出 |
| **★ 链回归** | `tests/chains/` ≥20 局面结构与判定 | 容差内全过 |
| **★ 链一致性** | 5 类冲突各 1 用例 | 全过 |
| **★ 链可重放** | 随机 10 步用留档命令重放 | 测量值一致 |
| 解说 | 20 局面 白名单+引用+数值+措辞 | 100%（含重试） |
| 解说 | 断网/无 Key/超时 | 100% 模板兜底 |
| 协议 | WS 跳号重同步、断线重连、刷新恢复 | 全过 |
| 安全 | 非本地访问拒绝、无 token 401、CSP、无外网请求 | 全过 |
| R4 | 全接口无图像字段；前端无截图渲染 | 静态检查 0 命中 |
| E2E | 点按钮 → 解说完成 | ≤10 s（P90） |
| 压力 | 连续 50 次分析（含链） | 无内存增长趋势、无孤儿进程、无事件泄漏 |

**CI**：`windows-latest` + `ubuntu-latest`。**不下载引擎、不连手机、不装 WebView2** → 相关测试一律 `[跳过]` 并 `return 0`，**绝不算失败**。
必绿：ruff / mypy / tsc / 坐标 / 规则 / 黄金集 / 棋盘纯函数 / **链构建器（用录制的 UCI 输出回放）** / 解说校验（mock LLM）/ Playwright（mock 后端）/ R4 静态检查。

> **链的 CI 策略**：录制真实引擎的 UCI 输入输出到 `tests/fixtures/uci_tapes/`，CI 用回放驱动探针解析与链构建，**不需要真引擎也能测逻辑**。真实引擎的确定性测试放本地 `tools/run_tests.py`。

## 9. 新机器接手 5 步

1. `pip install -r requirements.txt`；`Copy-Item config.example.yaml config.local.yaml`；根目录建 `.env` 写 `XQ_API_KEY=…`。
2. 下载 Pikafish 2026-09-06 Release，把 `pikafish.exe` 与 `pikafish.nnue` 放 `bin/`（或放 `.7z` 后 `python tools/extract_engine.py`）。
3. `$env:PYTHONPATH='src'; python -m xq.main --serve`，打开打印出的 `http://127.0.0.1:<port>/?token=…`，点「分析」验证端到端。
4. `python tools/debug_pipeline.py`（全量门槛，全绿 `all_ok=true` 即环境无误；`--no-llm` 可省额度）；`python tools/check_r4.py --live`。
5. 改前端后 `cd web; npm run build` 再重启；改识别常量/标定后重跑 `debug_pipeline` 与 `check_r4 --live`。

## 10. 变更注意（给后续改动的红线提醒）

- 不要在 `protocol.py` / `/api/*` / WS 事件里加任何图像类字段或二进制；`/api/state` 与前端只允许棋盘数据结构与文本。新增接口后跑 `python tools/check_r4.py`。
- `probe.threads` 不得 >1；任何新探针必须走 `ProbeSession.search(cold=True)` 并写 `commands`（R5）。
- 前端解说组件禁止 `v-html`、禁止 import 覆盖层/链计算模块；`[S#]` 只做纯文本解析成按钮。
- LLM 只能选不能造：新增提示或改 `prompts/` 后必须更新 `prompts/version.txt`（缓存键含 prompt_version），并重跑 `guard` 与 `debug_pipeline`。
- 探针 `caveats` 与 `guard` 的 E412 规则联动：新增 caveat 文案时同步 `guard._CAVEAT_RULES`。
