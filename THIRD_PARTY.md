# 第三方组件与许可（THIRD_PARTY）

本表逐项列明本项目使用的第三方组件：版本 / 提交、用途、许可、上游地址、是否随仓库分发、是否修改。
本项目自身代码以 MIT + No Capture License（MITNC-1.1，SPDX: LicenseRef-MITNC-1.1）发布（见 [`LICENSE`](LICENSE)），以下组件均保留各自许可。

## 1. 随仓库分发的文件（vendored / assets）

| 组件 | 版本 / 提交 | 位置 | 用途 | 许可 | 上游 | 是否修改 |
|---|---|---|---|---|---|---|
| xiangqiboard.js（含 CSS） | `lengyanyu258/xiangqiboardjs` @ `c36e1046c424e7abf1405904006043f6426b8ee8`（2020-04-30） | `web/vendor/xiangqiboardjs/xiangqiboard.js`、`xiangqiboard.css`、`LICENSE.md` | 映射棋盘组件（棋盘渲染、拖拽落子、`[data-square]` 定位） | MIT（© 2013 Chris Oakman；© 2018-2020 lengyanyu258） | <https://github.com/lengyanyu258/xiangqiboardjs> | 未修改（文件与上游 `src/` 逐字节一致；`LICENSE.md` 原样拷贝） |
| jQuery | 3.5.0 | `web/vendor/jquery/jquery.min.js`、`LICENSE.txt` | xiangqiboard.js 运行依赖（仅在 `board/adapter.ts` 内使用） | MIT（© JS Foundation and other contributors） | <https://jquery.com/>（文件取自 xiangqiboardjs 的 `docs/js/jquery.min.js`） | 未修改（逐字节一致） |
| gmchess 风格木纹棋子 SVG ×14 | `Kadagaden/chess-pieces` @ `b035b0cc6a68e9fb99c872c8fe073c3ae3eba8a0`（2026-05-19） | `web/public/assets/pieces/gmchess_wood/{red,black}_{rook,knight,bishop,advisor,king,cannon,pawn}.svg`、同目录 `LICENSE.txt` | 棋盘棋子素材（`xiangqi_gmchess_style_wood/`） | **CC-BY-4.0**（© Kadagaden；全文 `LICENSE.txt`） | <https://github.com/Kadagaden/chess-pieces> | **已修改**：经 `svgo` 压缩（`multipass`、`floatPrecision: 0`，配置 `web/svgo.config.cjs`），单文件约 52–57 KB → 9–10 KB，视觉不变 |
| gmchess 风格木纹棋盘 SVG | 同上仓库 `boards/xiangqi_gmchess_wood.svg` | `web/public/assets/boards/xiangqi_gmchess_wood.svg` | 棋盘底图 | **CC-BY-4.0**（© Kadagaden） | 同上 | **已修改**：经 `svgo` 压缩（16 708 → 16 375 字节），视觉不变 |

**CC-BY-4.0 署名**（同时在 `README.md`、`web/src/components/AboutModal.vue`、本文件三处给出）：

- 作者：Kadagaden
- 素材名：「gmchess style wood piece set and board」（gmchess 棋子的 SVG 矢量重绘及其木纹棋盘）
- 来源：<https://github.com/Kadagaden/chess-pieces>（提交 `b035b0cc6a68e9fb99c872c8fe073c3ae3eba8a0`）
- 许可：CC-BY-4.0 — <https://creativecommons.org/licenses/by/4.0/>（全文见 `web/public/assets/pieces/gmchess_wood/LICENSE.txt`）
- 修改说明：棋子与棋盘 SVG 均经 svgo 压缩，未改动图形内容。

`tests/golden/jj_xiangqi_720x1600/` 中的 12 张样本截图由项目作者自行提供，仅作识别回归样本使用，不随附任何游戏资源。

## 2. 不随仓库分发的运行时组件（需自行安装 / 下载）

| 组件 | 版本 | 用途 | 许可 | 上游 | 是否随包 | 是否修改 |
|---|---|---|---|---|---|---|
| Pikafish | 2026-09-06 release | 唯一引擎（主分析 + 白箱探针：`eval`/`d`/`go depth\|nodes\|mate\|searchmoves`/`MultiPV`/`UCI_ShowWDL`） | GPL-3.0 | <https://github.com/official-pikafish/Pikafish> | 否（`bin/` 被 `.gitignore` 忽略） | 未修改源码、未重新编译；以独立子进程 + UCI 调用（非链接，不传染本代码） |
| Pikafish NNUE 权重 `pikafish.nnue` | 随上述 release | 引擎评估权重 | 训练数据 Pika Xiangqi Zero 为 ODbL；商用请向上游确认 | 同上 | 否（`*.nnue` 忽略） | 未修改 |
| adb / Android platform-tools | 随 SDK 更新 | 真机 `adb exec-out screencap -p` 截图（`capture.channel: screencap`） | Google SDK 条款 | <https://developer.android.com/tools/releases/platform-tools> | 否 | — |
| scrcpy | 任意 | 仅 USB 投屏给人看，**不参与识别**，程序不调用 | Apache-2.0 | <https://github.com/Genymobile/scrcpy> | 否 | — |

> 若整包分发内含 Pikafish 二进制与 NNUE，分发者须自行附 GPL-3.0 全文与源码获取方式，并遵守 ODbL 对权重的要求；本仓库不包含它们。

## 3. Python 依赖（pip，不随包）

`requirements.txt` 约束与 2026-12-25 验证环境实际版本：

| 包 | requirements 约束 | 验证版本 | 用途 | 许可 |
|---|---|---|---|---|
| numpy | `>=1.26,<3` | 1.26.4 | 图像与数值计算 | BSD-3-Clause |
| opencv-python-headless | `>=4.9` | （本机以 opencv-python 4.11.0.86 验证，API 相同） | 切图、掩膜、模板匹配、PNG 编码 | Apache-2.0 |
| fastapi | `>=0.110` | 0.136.1 | REST + WS 服务 | MIT |
| uvicorn[standard] | `>=0.29` | 0.46.0 | ASGI 服务器（仅 bind 127.0.0.1） | BSD-3-Clause |
| websockets | `>=12` | 15.0.1 | WS 传输（uvicorn 标准依赖） | BSD-3-Clause |
| pydantic | `>=2.6` | 2.10.6 | 协议模型（`protocol.py`） | MIT |
| PyYAML | `>=6` | 6.0.3 | 读取 `config.*.yaml` / `glossary.yaml` | MIT |
| cchess | `>=0.9` | 1.25.5 | 规则交叉校验、中文着法（`core/legal.py`） | LGPL-3.0-or-later（上游元数据） |
| openai | `>=1.30` | 1.65.2 | OpenAI 兼容客户端调用解说模型 | Apache-2.0 |
| jinja2 | `>=3.1` | 3.1.5 | 渲染 `prompts/user.j2` | BSD-3-Clause |
| pywebview（可选） | 注释掉，`--window` 才需要 | 6.2.1 | 桌面窗口宿主 | BSD-3-Clause |
| pythonnet（可选） | 同上 | 3.1.0 | pywebview 在 Windows 的 .NET 桥 | MIT |
| pynput（可选） | 同上 | 1.8.2 | 全局热键预留 | LGPL-3.0 |

FastAPI / uvicorn / openai 的传递依赖（starlette、anyio、httpx、pydantic-core 等）按各自上游许可分发，以 `pip show <包>` 元数据为准。

## 4. 前端构建依赖（npm，devDependencies 不随包；Vue 运行时代码被打进 `web/dist/`）

`web/package.json` 约束与验证环境实际版本：

| 包 | 约束 | 验证版本 | 用途 | 许可 | 是否进入 dist |
|---|---|---|---|---|---|
| vue | `^3.5.13` | 3.5.48 | 前端框架 | MIT | 是（打包为 `assets/index-*.js`） |
| vite | `^6.0.7` | 6.4.6 | 构建工具 | MIT | 否 |
| @vitejs/plugin-vue | `^5.2.1` | 5.2.4 | Vue SFC 编译插件 | MIT | 否 |
| typescript | `^5.7.2` | 5.9.3 | 类型检查 | Apache-2.0 | 否 |
| vue-tsc | `^2.2.0` | 2.2.12 | `npm run build` 前类型检查 | MIT | 否 |
| svgo | `^3.3.2` | 3.3.5 | 棋子/棋盘 SVG 压缩（对 CC-BY 素材的修改即由此产生） | MIT | 否 |

## 5. 服务与模型

| 服务 | 用途 | 说明 |
|---|---|---|
| 阿里云 MaaS（`token-plan.cn-beijing.maas.aliyuncs.com/compatible-mode/v1`） | 默认解说模型 `deepseek-v4.1-flash-1214`（`enable_thinking: false`） | 可换成任意 OpenAI 兼容端点；密钥仅存本机 `.env`，不入库；未配置时解说自动降级为模板 |
