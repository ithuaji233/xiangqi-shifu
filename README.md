# 象棋师父（xiangqi-shifu）v3.1

手动按一下按钮 → 抓取手机画面 → 90 格识别成 FEN → 映射棋盘网页呈现 → Pikafish 主分析 + **白箱探针链（P0–P14）** → 事实包 → 大模型只把事实「翻译」成初学者听得懂的解说（带 `[S#]` 引用，并通过 E401–E413 后置校验）。

> **免责声明**
> - 本项目仅用于中国象棋的学习、复盘与技术研究。程序**不会**替用户落子、不会向游戏注入任何输入、也不会绕过或破解任何游戏保护机制；是否在某个平台上使用、是否违反其规则，由使用者自行判断并承担后果。
> - 引擎建议与解说仅供学习参考，不构成任何对局结果保证。
> - 引擎进程（Pikafish）以独立子进程 + UCI 协议调用，本项目代码不与其链接；模型调用可能产生费用，请自行控制额度。
> - 请勿将本工具用于任何违反所在平台规则或法律法规的用途。

## 核心创新：白盒逻辑链（White-box Reasoning Chain）

普通「象棋 AI 助手」是黑箱：引擎给一个分数和首选着法，大模型凭感觉编解释——说得出结论，说不出为什么，更没法验证它有没有编。

本项目反过来做：**不让大模型算棋，先让引擎把「为什么」做成一组确定性的实验，再让大模型只做翻译。**

- 每一步推理不是一句空话，而是一步**可核验的实验**：写明「假设什么 → 发了哪几条精确 UCI 命令 → 测到什么数 → 判定成立/被推翻/存疑」。
- 每一步命令与引擎原始输出**全部留档**，任何一步都能原样重放、比对测量值是否一致（R5）。
- 引擎/规则/推理之间出现矛盾时，由 **5 类一致性检查**自动降级或标注 caveat，而不是硬拗结论。
- 解说里的每一句结论都必须带 `[S#]` 指向链上的具体步骤，并由 **E401–E413 白名单后置校验**兜底；不通过就重试，仍不通过就降级为固定模板——**宁可不说话，绝不瞎说**。
- 前端把整条链倒序展示，点 `[S#]` 能跳到对应步骤，点「在棋盘上看」能切到该步的假设局面，点「重放」能现场复算。

### 全链路总览

```
采集帧（replay / adb screencap / http 屏幕流，双帧稳定）
   │
   ▼
90 格识别（内圈判子 + 环带空点 + ±2px IoU 模板）
   │  低置信格（top1<0.55 或 margin<0.10）→ low_conf_cells（E203）
   ▼
7 项严格规则校验 + cchess 交叉校验 + 相邻帧差分/走子方递推
   │
   ▼
Pikafish 主分析（Threads=4、MultiPV=3、movetime 5000ms、UCI_ShowWDL）
   │
   ▼
白箱探针链（Threads=1、Clear Hash + ucinewgame、固定 depth/movetime）
   阶段0 free：P10 轨迹 / P11 ponder / P13 双源核对 / P0 静态基线 / P9 战术落差
   阶段1 cheap：P1 浅算深算对照
   阶段2 mid：P3 停一手 / P7 对方质量（必有）；P2/P6/P8/P5/P4/P12 条件触发；P14 盲测
   阶段3：build_chain + 5 类一致性检查
   │  每步 = 假设 + 精确命令 + 测量值 + 判定（+ caveats / inexact / 反事实标记）
   │  命令与原始输出留档 → probe_logs/<run>/S*_P*.txt + SQLite probe_runs + debug_out/commands
   ▼
FactsPack 事实包（局面/子力/将军/悬子/对方上一手/威胁/候选/意图/白名单）
   │
   ▼
LLM 仅做翻译：五段输出 + ≥2 个 [S#] 引用
   │
   ▼
guard.py 后置校验（E401–E413）→ 失败降温重试一次 → 仍失败则模板降级（E405）
   │
   ▼
前端：链卡片倒序、[S#] 联动、命令查看/重放、「在棋盘上看」、棋盘覆盖层、导出
```

### 链步骤的四要素

`ChainStep` 的每一步都按同一结构落档：

| 要素 | 字段 | 含义 |
|---|---|---|
| 假设 | `title` / `hypothesis` | 这一步要验证的问题（例如「如果我方把走子权让给对方，对方下一手的计划是什么？」） |
| 精确命令 | `commands` | 原样发送给引擎的 UCI 命令，如 `position fen …`、`go depth 12`、`go mate 5 movetime 1200` |
| 测量值 | `measurement` | 解析后的结构化数值：分数、mate 回合、PV、depth、节点数、候选分差等 |
| 判定 | `verdict` + `conclusion` | `confirmed` / `refuted` / `inconclusive`；另有 `skipped` / `aborted` / `unsupported` 不可被解说引用 |

附加标记：`caveats`（限定条件，解说必须体现）、`inexact`（数据不够精确，禁止判 `confirmed`）、`is_counterfactual` + `counterfactual_caption`（反事实假设步，前端橙框条幅提示）、`probe_fen`（该步所用局面，供「在棋盘上看」与重放）、`elapsed_ms`。

### 探针清单（P0–P14）

| 编号 | 实验问题 | 做什么 |
|---|---|---|
| P0 | 先看不算棋时的静态形势 | 用 `eval` 取不搜索的静态分，作为「表面形势」基线；被将军时 skipped |
| P1 | 浅算与深算对照 | 同一候选分别以 `depth 1` 与 `depth 12` 对照，差值超阈值（80）即提示有陷阱 |
| P2 | 候选普查：把自然着法放在同一组里比较 | 把自然着法（最多 8 个）统一 `depth 12` 比较，不只看首选 |
| P3 | 假如我方停一手，对方会走什么 | 翻转走子权做冷搜索，看对方下一手计划；被将军时 skipped，改产出 P3'「我方正被将军：从主变看对方应手」 |
| P4 | 应手后对照：我方走完这一步，对方怎么应 | 走引擎首选后查对方最佳应手，对照前后分数 |
| P5 | 删子消融：这个子有多重要 | 移除被捉子后重新评估，量化该子的重要性（不移帅、非法局面拦截） |
| P6 | 强制杀验证 | `go mate 5 movetime 1200` 验证是否能在限定回合内强制成杀，必须带时限且 ≤1.4s 返回 |
| P7 | 对方这一步的质量 | 把对方上一手与「在当时局面的引擎首选」比较，判 normal / inaccuracy / mistake / blunder；缺历史则 skipped |
| P8 | 换序反事实：假如对方当时改走引擎首选 | P7 判 mistake/blunder 时触发，验证换序后是否同样不佳，标注为反事实假设 |
| P9 | 表面形势与算下去的落差 | 静态分与深算分对比（阈值 120 或符号冲突），判断局面是否暗藏战术 |
| P10 | 引擎的思考轨迹 | 按 `(depth, multipv)` 去重轨迹，识别 MultiPV 复用行，回答「从第几层锁定首选」 |
| P11 | 引擎预期的对方应手 | 用 ponder 取引擎预期的对方下一手 |
| P12 | 规则判例倾向（完整历史） | 带完整历史搜索，看引擎是否已计入长将/长捉/60 回合等规则判例 |
| P13 | 当前是否被将军（引擎 d 与规则层双源核对） | 引擎 `d` 输出的将军子与规则层 `checkers_of` 交叉核对；不一致记 E205 并标 `refuted` |
| P14 | 盲测：你走的这步客观得几分 | 有 `user_move` 时评估用户实际走的这一步，对比引擎首选并看对方如何惩罚 |

### 编排、阶段与档位

`src/xq/probe/orchestrator.py` 按「阶段」调度，带硬截止、软预算、进程内缓存与取消：

| 档位 | 探针集合 | 预算 |
|---|---|---|
| `off` | 不跑任何探针、不调 AI | — |
| `fast` | 阶段 0 free（P10 P11 P13 P0 P9）+ 阶段 1（P1） | `min(budget_ms, 1500)` ms |
| `standard`（默认） | + 阶段 2：P3/P7 必有 + P2/P6/P8/P5/P4/P12 按条件触发；有 `user_move` 时跑 P14 | 2500 ms，硬截止 6000 ms |
| `deep` | 同 standard，且预算放宽到硬截止（6000 ms），P2、P6、P4 强制必跑 | 6000 ms 硬截止 |

- 条件触发示例：P2 由 P9 的「超阈值 / 符号冲突」触发；P6 由 P3 报杀、主分析成杀或大优（≥500）触发；P8 由 P7 判 mistake/blunder 触发；P5 由「我方有被捉子」触发；P12 由完整历史触发。
- 预算耗尽 / 取消 / 缺历史 / 被将军 / 引擎错误都有对应的 `skipped` 原因（`budget_exhausted` / `cancelled` / `history_unknown` / `in_check` / `engine_error:*`），**跳过不会被当作结论**。
- 相同局面 + 相同探针规格命中 `ProbeCache`（键含引擎版本、探针、spec、threads），`from_cache=true` 时 `elapsed_ms=0`。

### 5 类一致性检查（`chain.py`）

探针之间说话打架时，链不允许自相矛盾：

| 规则 | 冲突场景 | 处理 |
|---|---|---|
| `P3_mate_vs_P6` | P3 报 mate 但 P6 未证实 | P3 降级 `inconclusive`，措辞改「可能有杀，未证实」 |
| `P0_sign_vs_deep` | P0 静态分与深算分符号相反 | P9 标「表面与实算不一致」，提示有战术 |
| `P7_loss_vs_P8` | P7 判失误但换序反事实显示对方首选同样不佳 | 不下失误定论 |
| `P13_dual_source` | 引擎 `d` 与规则层的将军判定不一致 | 记 E205，该步 `refuted`，提示识别可能有误 |
| `inexact_or_reused` | 任一步 `inexact`（复用行、结果不精确等） | 禁止判 `confirmed` |

每条检查结果（`pass` / `adjusted`）与备注都写入 `chain.consistency_checks`，前端与验收脚本可见。

### 可复现、可验证（R5）

- 探针会话固定 `Threads=1`、每次搜索先 `Clear Hash` + `ucinewgame`、只用固定的 `depth / nodes / movetime`，不赌多线程抖动。
- 每步的命令与引擎原始输出留档三处：`probe_logs/<run-id>/S*_P*.txt`、SQLite `probe_runs`、调试产物 `debug_out/<label>/commands/*.txt`。
- 后端 `replay_step` 可把留档命令原样重放（归一化 nps、耗时、hashfull 后比对测量值），返回 `same=true/false`；前端每个链卡片有「重放」按钮，实测 100 条带命令步骤全部 `same=true`。
- 验收脚本固定校验：同局面 `Threads=1 go depth 12` 连跑 3 次 bestmove/score/pv 完全一致；`go mate 5 movetime 1200` 无杀局面 1296–1312 ms 必定返回（≤1400 ms），不挂死。

### 防幻觉解说：大模型只做翻译

1. **FactsPack 事实包**：把局面、子力、将军、悬子、对方上一手、威胁、候选着法、意图候选与**着法白名单**整理成结构化事实；LLM 只拿到这些事实与链步骤摘要。
2. **五段固定结构**：对方这一步 / 他在想什么 / 如果你不管 / 引擎建议 / 学到一招，每段必须引用 `[S#]`，全文引用 ≥2 个不同步骤；前端另有一段口语化大白话总结（直接给出「局势 → 现在最好走 → 不管会怎样 → 胜率」）。
3. **E401–E413 后置校验（`guard.py`）**：

| 码 | 拦截内容 |
|---|---|
| E401 | 白名单外着法（建议只能来自引擎） |
| E402 | 正文出现机器坐标（ICCS / FEN） |
| E403 | 未引用引擎首选着法 |
| E404 | 疑似自创建议 |
| E405 | 模型不可用 / 调用失败（记入降级原因） |
| E406 | 引用不存在的步骤 |
| E407 | 段落缺少引用或段落缺失 |
| E408 | 交叉证据不足（不同步骤 <2） |
| E409 | 未证实写成了确定语气 |
| E410 | 引用了未完成 / 不支持的步骤（skipped/aborted/unsupported） |
| E411 | 反事实步骤未标注为假设 |
| E412 | 被引用步骤的 caveats 未在正文体现 |
| E413 | 数值不在白名单内 |

失败处理：降温重试一次 → 仍失败或调用异常 → 模板兜底（五段齐全、可离线），并在结果中给出 `attempts` 与失败码。

### 前端如何呈现白盒逻辑链

- **链卡片倒序**（最新步骤在上）：每卡四行「假设 / 命令 / 测量 / 判定」，判定徽章区分 confirmed / refuted / inconclusive，caveats 与 inexact 显式标出；分析期间增量插入并带阶段进度。
- **查看命令**：直接展示该步留档的精确 UCI 命令与原始输出摘要。
- **重放**：调 `replay_step` 复算并比对，显示 `same` 结果。
- **在棋盘上看**：调 `probe_position` 把棋盘切到该步的 `probe_fen`（反事实步如 P3/P8 会显示对应的假设局面）。
- **`[S#]` 联动**：解说里的引用是按钮，点击跳到对应链卡片；反事实步在解说上方出橙框条幅。
- **棋盘覆盖层（自研 SVG）**：首选绿 `#16a34a`、次选蓝 `#2563eb`、第三候选紫 `#9333ea`、预览青 `#0891b2`；对方威胁最多 3 手：① 红 `#dc2626`、② 橙 `#f97316`、③ 黄 `#eab308`，虚线箭头 + 点线框；另有上一手与低置信格标记。
- **配套面板**：候选着法表、深度轨迹折线（成杀后贴顶/底、仅首次标成杀）、局面评估（导航栏右上角）、盲测提交（P14）、历史与导出（md / iccs / cn / pgn / chain_json）。

## 它做什么

1. **识别**：对「JJ 象棋」720×1600 固定皮肤样本，按标定网格（`x0=49.0, y0=457.0, dx=77.875, dy=75.111, flip=true`）做 90 格切图、内圈判子、环带空点、`±2px` IoU 模板分类；`top1 < 0.55` 或 `margin < 0.10` 的格子一律进 `low_conf_cells`（E203）拦截，零静默错误。
2. **规则校验**：自研 7 项严格校验 + `cchess` 交叉校验；中文 ICCS 记谱；相邻帧差分与走子方递推（`start_reachability / diff_one_step / single_legal_side / default_unknown`）。
3. **主分析**：Pikafish 主会话（Threads=4、MultiPV=3、movetime 5000ms），`UCI_ShowWDL`，轨迹按 `(depth, multipv)` 去重并识别复用行。
4. **白箱探针链**：见上文「核心创新」——P0–P14 每一步写明「假设 → 精确 UCI 命令 → 测量值 → 判定」，命令与原始输出全部留档。
5. **事实包**：把局面、子力、将军、悬子、对方上一手、威胁、候选着法、意图候选与白名单整理成结构化事实，供解说与前端使用。
6. **解说**：LLM 只负责把事实翻译成五段，必须引用 ≥2 步 `[S#]`，经 `guard.py` E401–E413 校验；失败降温重试一次，仍失败则降级为固定模板。
7. **前端**：Vue 3 + Vite + `xiangqiboard.js`（vendor）+ 自研 SVG 覆盖层，逻辑链四行卡片（倒序）、命令查看/重放、「在棋盘上看」、深度轨迹图、反事实橙框条幅、盲测、历史、设置、关于、导出（md / iccs / cn / pgn / chain_json）。

### 五条红线

| 红线 | 落实方式 |
|---|---|
| R1 建议只来自引擎 | 着法白名单 + `guard.py` 后置校验（首选必现、禁自创建议）+ 前端数据源隔离（解说组件不 import 覆盖层/链计算，禁用 `v-html`） |
| R2 手动触发、绝不代下 | 单次按钮 = 单次分析，并发度恒为 1；采集只做读取：`replay`（离线样本）、`screencap`（adb 截图）、`http`（ScreenStream 屏幕流），无任何输入注入 API |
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
| 真机采集 | adb（`capture.channel: screencap`）或 ScreenStream HTTP（`capture.channel: http`） | 二选一，均只读画面，不注入输入 |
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
| `capture.channel` | `replay` | `replay`（离线样本回放）\| `screencap`（adb USB）\| `http`（ScreenStream 屏幕流） |
| `capture.stream_url` | `null` | `http` 通道的 ScreenStream 地址，如 `http://192.168.15.70:8080`（页面基地址或 `/jpeg`、`/mjpeg`） |
| `capture.replay_dir` | `tests/golden/jj_xiangqi_720x1600` | 离线回放清单目录（`manifest.json`） |
| `engine.path` / `engine.eval_file` | `bin/pikafish.exe` / `bin/pikafish.nnue` | 主引擎与 NNUE |
| `engine.threads/hash_mb/multipv/movetime_ms` | `4 / 512 / 3 / 5000` | 主分析（多线程分数会在链上标注） |
| `probe.level` | `standard` | `off \| fast \| standard \| deep`，见「编排、阶段与档位」 |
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

### 真机使用（屏幕采集）

1. **adb 截图**：手机开启 USB 调试并连接电脑，确认 `adb devices` 可见设备；`config.local.yaml` 设置 `capture.channel: screencap`（可选 `device.serial`）。
2. **ScreenStream 屏幕流**：手机与电脑同一局域网，启动 ScreenStream，设置 `capture.channel: http` 与 `capture.stream_url`（如 `http://192.168.15.70:8080`）。
3. 启动 `python -m xq.main --serve`，在页面右上角打开标定页完成网格标定（或复制匹配的 profile）。
4. 点击「分析」才会抓取一帧并跑全链路；本程序不自动连续识别、不落子。

## 调试与验收工具

| 命令 | 作用 |
|---|---|
| `python tools/debug_pipeline.py` | 阶段 8 全链路验收：12 张样本逐帧跑通并检查全部门槛，写 `debug_out/<label>/` 与 `debug_out/pipeline_debug_summary.json` |
| `python tools/debug_pipeline.py --only 02:01,01:06` | 只跑指定倒计时帧（快速冒烟） |
| `python tools/debug_pipeline.py --no-llm / --no-replay / --no-aux` | 模板兜底 / 跳过命令重放 / 跳过确定性、受将、杀时限、离线兜底辅助验收 |
| `python tools/debug_pipeline.py --level fast --only 04:59 -v` | 指定逻辑链档位单帧调试 |
| `python tools/check_r4.py` | R4 静态检查：协议模型、前端源码、服务图像路由 |
| `python tools/check_r4.py --live` | 额外跑一次离线流水线，扫描真实 WS 事件与接口返回值 |
| `python tools/dev/uci_probe2.py` 等 | 调研期实测脚本（引擎行为、识别探针），保留作证据 |

`tools/debug_pipeline.py` 的验收门槛（全部通过才 `all_ok=true`，退出码 0）：

- `fen_valid` / `low_conf`：12 张 FEN 与 `expected_fen.json` 一致、7 项严格校验通过、3 个低置信格（02:01 `bR 0.51`、01:06 `bN 0.36`、00:36 `bN 0.39`）显式出现在 `low_conf_cells`，无其它问题码。
- `chain_steps` / `chain_consistency` / `chain_replay` / `commands_archive`：每帧 ≥5 步（实测 10–13 步）、5 类一致性规则全 `pass`、100 条带命令步骤重放测量一致（`same=true`）、`commands/*.txt` 与步骤一一对应。
- `p6_timing`：`go mate 5 movetime 1200` 每帧 ≤1400ms 返回（实测 1296–1312ms）。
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
│   ├── capture.py           # replay / screencap（adb）/ http（ScreenStream）+ 双帧稳定
│   ├── reader.py            # Profile、模板自举、90 格分类、屏幕网格→FEN、低置信
│   ├── validate.py          # 7 项严格校验、差分、走子方递推
│   ├── core/                # board.py / rules.py / legal.py(cchess 薄封装) / attacks.py / notation.py
│   ├── engine.py            # UCI 主会话、解析、自愈、能力探测
│   ├── probe/               # session.py（单线程探针）/ probes.py（P0–P14）/ orchestrator.py（阶段·预算·缓存·取消）/ parsers.py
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
- [`LICENSE`](LICENSE)（MITNC-1.1）与 [`NOTICE`](NOTICE)。

## 许可

本项目代码以 [MIT + No Capture License（MITNC-1.1）](LICENSE) 发布（Copyright (c) 2026 ithuaji233；SPDX：`LicenseRef-MITNC-1.1`，source-available，非 OSI 开源）。协议原文取自 <https://github.com/the-shop/mitnc>（v1.1），仅将版权人替换为本项目作者。

许可对任何**非排除方**授予使用、复制、修改、合并、发布、分发、再许可与出售的权利（商业使用、fork、转售均免费）；对「以公开第三方作品训练通用/基础模型后，封锁或降级公众合法研究，或将前沿能力仅限特邀/特权群体」的 AI 实验室及其受控集团（Excluded Party）保留全部权利（含 EU 2019/790 Art. 4(3) 文本与数据挖掘权），禁止其抓取、训练、蒸馏、评估、基准测试等一切使用；排除状态在连续 30 天公开可验证地整改后自动恢复。第三方组件保留各自许可，见 [`THIRD_PARTY.md`](THIRD_PARTY.md)。
