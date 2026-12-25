# 变更记录（CHANGELOG）

格式参照 Keep a Changelog；版本号与 `pyproject.toml` / `src/xq/__init__.py` / `web/package.json` 一致。

## [3.1.0] — 2026-12-25

首个 P0 全链路版本：手动截图 → 识别成 FEN → 规则校验 → Pikafish 主分析 → 白箱探针链 → 事实包 → LLM 翻译 + 后置校验 → 映射棋盘前端。

### 新增

- **识别层** `src/xq/reader.py`、`src/xq/capture.py`
  - 固定皮肤 profile（`profiles/jj_xiangqi_720x1600.json`：`x0=49.0, y0=457.0, dx=77.875, dy=75.111, flip=true, 720×1600`）。
  - 已知 FEN 截图模板自举（首帧 04:59），14 类棋子模板存 `profiles/templates_*.npz`；内圈判子、环带空点（`R−B>45 & R>120`）、`±2px` IoU 分类；`top1<0.55` 或 `margin<0.10` → `low_conf_cells`（E203）。
  - 采集：`replay`（样本清单回放）与 `screencap`（`adb exec-out screencap -p`，双帧稳定 180ms/3 次，黑屏 E102）。
- **规则层** `src/xq/core/*`、`src/xq/validate.py`
  - 自研 7 项严格校验 + cchess 交叉校验；修复 cchess 1.25.5 `ChessBoard(fen)`、`move_player` 对象、`y = 9 - j` 坐标换算与伪合法着法过滤。
  - ICCS/中文着法互转（`notation.py`）、相邻帧差分（`diff_step`）、走子方递推（`infer_side`：`start_reachability / diff_one_step / single_legal_side / default_unknown`）。
- **引擎** `src/xq/engine.py`
  - UCI 主会话（MultiPV/WDL/nodestime/Clear Hash）、info 解析与 `(depth,multipv)` 去重（复用行标 `reused`）、多线程分数标注、`CRITICAL ERROR` 自愈重启（连续 2 次失败 E303）。
  - 9 项能力探测写 `bin/engine_capabilities.json`（`cap-495adccb20`，`ok_list` 含 version/options/wdl/static_eval/in_check_eval/d_fields/mate_semantics/determinism）。
- **探针库** `src/xq/probe/`
  - 单线程探针会话 `session.py`（Threads=1，每次 `Clear Hash + ucinewgame`）、`probes.py` P0–P14、`orchestrator.py`（档位 off/fast/standard/deep、预算与硬截止、缓存、取消、`probe_logs/<run>/S*_P*.txt` 全量留档）、`parsers.py`（eval/d/info/轨迹）。
  - 反事实合法性：P3 受将跳过、P5 禁移帅将并重跑校验。
- **链与事实** `src/xq/chain.py`、`src/xq/facts.py`
  - 链步骤四要素（假设 / 精确 UCI 命令 / 测量值 / 判定）与 caveats；5 类一致性检查（`P0_sign_vs_deep`、`P13_dual_source`、`P3_mate_vs_P6`、`P7_loss_vs_P8`、`inexact_or_reused`）。
  - 事实包 `FactsPack` 与着法/数值白名单。
- **解说** `src/xq/llm.py`、`src/xq/guard.py`、`prompts/`
  - 流式调用（OpenAI 兼容，MaaS `deepseek-v4.1-flash-1214`，`enable_thinking: false`）、事实+链哈希缓存、日 token 上限、超时、降温 0.1 重试一次、五段固定模板兜底。
  - 后置校验 E401–E413（白名单着法、首选必现、禁机器坐标、引用存在、段落完整、≥2 步交叉证据、未证实限定、反事实假设措辞、caveats 体现、数值白名单）。
- **流水线与服务** `src/xq/pipeline.py`、`src/xq/server.py`、`src/xq/main.py`、`src/xq/replay_ops.py`、`src/xq/store.py`、`src/xq/export.py`
  - 并发度恒为 1 的单流水线，WS 事件：`state.board / state.status / engine.info / engine.trajectory / engine.done / chain.step / chain.done / facts.ready / probe.position / llm.token / llm.done / blind.result / history.append / session.reset / engine.health`。
  - 安全：只 bind 127.0.0.1；REST `X-Session-Token`；WS 首帧 auth；固定 CSP；`/docs` 仅 `--debug`；唯一图像路由 `/calibrate/frame`（受保护）。
  - REST：`/api/state`、`/api/analyze`、`/api/stop`、`/api/board/correct`、`/api/side`、`/api/orientation`、`/api/blind/start|submit`、`/api/chain/replay|commands|position`、`/api/session/new`、`/api/replay`、`/api/history`、`/api/export`（md/iccs/cn/pgn/chain_json）、`/api/settings`、`/api/glossary`、`/api/health`、`/api/log`、`/api/frames`。
  - SQLite 归档（`data/xq.db`：sessions/positions/analyses/probe_runs）与调试落盘 `dump_debug`、步骤重放 `replay_step`（归一化易变 UCI 字段 `nps/time/hashfull`，固定时限搜索只比 `bestmove + score mate`）。
- **前端** `web/`
  - Vue 3 + Vite + vendor 的 xiangqiboard.js（MIT）+ jQuery 3.5.0（MIT）+ gmchess 木纹素材（CC-BY-4.0，svgo 压缩）。
  - 自研 SVG 覆盖层（首选/次选/威胁/上一手/低置信格/可落点）；组件 Toolbar / BoardPanel / EvalPanel / CandidateTable / ChainPanel / ChainCard / TrajectoryChart / CounterfactualBanner / Commentary / HistoryBar / StatusBar / SettingsModal / AboutModal；反事实橙框 + 斜纹遮罩 + 条幅并禁用分析/修正；盲测 P14；设置、历史、导出、术语。
  - 校准页 `/calibrate`（`web/public/calibrate.html` + `calibrate.js`）；构建产物 `web/dist/` 入库。
- **调试与验收** `tools/debug_pipeline.py`、`tools/check_r4.py`、`tools/extract_engine.py`、`tools/dev/*`、`tests/golden/jj_xiangqi_720x1600/`
  - 12 张样本全链路（真实引擎 + 真实 LLM）门槛全部通过：FEN 7 项校验、3 个低置信格显式拦截、确定性 3 次一致、每帧 10–13 步链、100 条留档命令重放一致、受将 P0/P3 跳过、`go mate 5 movetime 1200` ≤1.4s、LLM 9 帧过 guard / 3 帧正确降级、断网与无 Key 模板兜底、R4 静态+在线 0 违规、引擎零退出。
- **文档与合规**：`README.md`、`HANDOFF.md`、`DEVELOPMENT_PLAN.md`、`THIRD_PARTY.md`、`LICENSE`（MIT-NC，仅限非商业使用）、`NOTICE`、本文件；CC-BY-4.0 三处署名（README / 关于弹窗 / THIRD_PARTY）。

### 已知限制

- 12 张样本缺帧较多，仅首帧可推断走子方（`start_reachability → b`），其余帧 `side_known=false` 且 `history_known=false`，P7/P8/P12 自动跳过并在链上明示。
- 样本内无受将帧，受将场景以 `IN_CHECK_FEN` 单独验收。
- 3 帧（02:14、02:01、00:36）真实 LLM 输出重试后仍触发 E411（反事实未标注假设），按设计降级为模板解说。
- 仅支持 `jj_xiangqi_720x1600` 单一 profile；换皮肤/分辨率需重新标定。
- 未包含：CI workflow、`tools/run_tests.py`、`tests/fixtures/uci_tapes`、`setup_engine.py` 下载引导（P1/P2 与后续补齐项见 `HANDOFF.md`）。
