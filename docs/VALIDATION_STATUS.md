# 工程验证与复现

以下结果对应 [源码 0d029a8](https://github.com/jiajunlin949-stack/xixu-planner/tree/0d029a8ef6a6900efea7ed99c7aaf64bd36c23fd)。使用临时目录、合成资料和测试接口。可在 [GitHub Actions](https://github.com/jiajunlin949-stack/xixu-planner/actions/runs/50318580236) 查看本次三个任务的日志。

## 持续集成

| 任务 | 结果 | 主要检查 |
| --- | --- | --- |
| [Windows 工作台](https://github.com/jiajunlin949-stack/xixu-planner/actions/runs/50318580236/job/155215090703) | 111 项通过 | 意图、上下文、日期边界、来源、检索、事务和界面 |
| [网页与 Agent](https://github.com/jiajunlin949-stack/xixu-planner/actions/runs/50318580236/job/155215090284) | 50 个步骤通过 | 生成离线资源和测试数据各 1 步，另有 48 个浏览器回归脚本 |
| [电脑知识库服务](https://github.com/jiajunlin949-stack/xixu-planner/actions/runs/50318580236/job/155215090582) | 43 项通过，1 项按依赖跳过 | 配对与同步、聊天解析、原件归档、模型协议、隐私和页面检索 |

电脑服务的基础 CI 环境未安装可选的 Chroma。本地安装 Chroma 后，同一套测试 **44 项通过**，包括真实持久化与删除用例。两次运行的数量分别统计。

网页任务还单独执行 4 组 Agent 与归档契约、52 条合成路由用例，以及 4 个中文多轮场景的提示与评分器自检。网页回归运行在 Chromium，HarmonyOS 原生构建及签名见[构建说明](NATIVE_BUILD.md)。

## Windows 桌面端的快照复用

每次决策都要读取日程与通知。`SQLiteStore.snapshot()` 先查询数据版本。版本匹配时复用不可变的 `Snapshot`，否则重建。`PlannerAgent.advise()` 仍针对本轮输入运行规则。写入时再校验版本，避免用过期提案覆盖新安排。

| 合成日程 | 通知原文 | 每次重建 P95 | 复用快照 P95 |
| ---: | ---: | ---: | ---: |
| 50 | 10 | 2.640 ms | 2.241 ms |
| 500 | 100 | 6.963 ms | 2.622 ms |
| 2,000 | 400 | 19.436 ms | 3.781 ms |

**实验条件**　Windows 11、Python 3.12.10、SQLite 3.49.1。两组读取同一份数据库，使用相同问题并交替执行。每组预热 10 次、正式计时 200 次，每次清除上轮对话上下文。每对请求均比对决策码、操作、事件起始时刻和证据。数据集以历史日程为主，测量期间不写入新事项。

**计算方法**　取每组耗时升序第 190 个值作为 P95。2,000 条日程时，耗时降幅为 `(19.436 − 3.781) / 19.436 ≈ 80.5%`。计时只包含本机建议生成，不含界面绘制、用户确认或保存。结果随电脑和负载变化。

[原始配对数据 CSV](../evaluation/desktop/latency.csv) · [测试脚本](../desktop/tools/evaluate.py) · [快照实现](../desktop/xixu/store.py) · [不可变数据结构](../desktop/xixu/domain.py)

在仓库根目录打开 PowerShell 后运行以下命令。脚本还会输出高密度日程、混合读写、搜索与保存回读的独立结果。

```powershell
cd desktop
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m unittest discover -v
.\.venv\Scripts\python.exe -m tools.evaluate --n 200 --out build/results
```

## 网页回归与 Agent 契约

在仓库根目录使用 Node.js 22 和 PowerShell。

```powershell
npm ci
npx playwright install chromium
npm run ci
node work/verify-agent-engine.cjs --run
node work/verify-agent-ui-state.cjs --run
node work/verify-conversation-context.cjs --run
node work/verify-archive-streaming.cjs
node evaluation/evaluate-routing.cjs --run
node evaluation/agent-reliability/check.cjs
```

网页回归汇总写入 `outputs/ci/summary.json`。路由评测检查意图标签，52 条全部匹配。多轮场景自检同时使用正确答案和错误答案验证评分规则。

## 电脑知识库与检索评测

从仓库根目录运行，需要 Python 3.12。可选向量库安装方式见[服务说明](../companion/README.md)。

```powershell
cd companion
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.\.venv\Scripts\python.exe -m pytest tests -q -ra
cd ..
.\companion\.venv\Scripts\python.exe evaluation/evaluate_retrieval.py --run
```

固定 20 份合成资料和 30 个问题，使用词汇召回、RRF 与轻量精排，关闭语义模型。Recall@5 为 **1.000**，MRR 为 **0.9611**，来源版本与片段一致性为 **1.000**。这些指标衡量检索与引用定位，生成回答的引用支持率独立记录。详见[评测说明](../evaluation/README.md)。
