<img src="assets/branding/xixu-icon-v1.png" width="68" height="68" alt="汐序应用图标">

# 汐序 · Xixu Planner

[![持续集成](https://github.com/jiajunlin949-stack/xixu-planner/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/jiajunlin949-stack/xixu-planner/actions/workflows/ci.yml)

**汐序是一款本地优先的个人日程 Agent。它从通知里找出截止日期，在课表里找出空档，等你确认后再改动日程。**

[HarmonyOS 0.8.12](xixu-harmony/) · [Windows 离线版 1.3.0](desktop/README.md) · [个人知识库服务](companion/README.md) · [Agent 决策](#agent-如何决策) · [技术栈](#技术栈与源码) · [快速开始](#快速开始) · [工程验证](#工程验证)

> “明天下午两点安排小组讨论。”

明天 14:00 到 15:30 已经有实验课。汐序找到了能放下整整一小时的下一个空档 **15:30–16:30**，把原定时间、冲突和建议排在同一条时间轴上。右侧的「确认加入」由你来点。

![Windows 演示空间中，汐序将小组讨论建议到实验课结束后，并保留 17 点的实验报告截止提醒](assets/screenshots/desktop-schedule.png)

这段交互可以在 Windows 断网运行，无需模型密钥。安装 Python 3.12 后，在仓库根目录执行 `.\desktop\Start.cmd --demo`。首次从源码启动需联网安装依赖。

## 从一句话到一条日程

手机上输入「12月18日17:00提交开题作业」，汐序会提取标题、日期、时间和事项类型。你可以先改字段，再核对这次会新增什么、何时提醒。保存后，变更记录里可以查看和撤回操作。

| 今天还有什么 | 用一句话添加作业 | 确认前核对改动 |
| :---: | :---: | :---: |
| ![今天的待办和日历](assets/screenshots/mobile-today.png) | ![助手识别出开题作业和截止时间](assets/screenshots/mobile-agent.png) | ![用户核对新增日程与提醒](assets/screenshots/mobile-diff.png) |

以上为 Windows 工作台和鸿蒙应用网页层的实际界面，均使用演示数据。

## 三种使用方式

| 入口 | 适合做什么 | 数据如何处理 |
| --- | --- | --- |
| [鸿蒙应用](docs/NATIVE_BUILD.md) | 管理课表、作业、日程和图文备忘录，语音输入，多个对话分别跟进 | 手机本地处理明确指令和词汇检索，按需连接个人电脑或模型 |
| [Windows 离线工作台](desktop/README.md) | 查空档、改期、从通知提取日程、回看出处和撤销 | Python + PySide6 独立应用，使用本机 SQLite，演示空间与个人库隔离 |
| [电脑知识库服务](companion/README.md) | 在更多笔记、聊天记录、截图和 PDF 中查找依据 | 手机与 FastAPI 服务配对，按需启用向量检索、页面索引、精排和联网搜索 |

### 时间感知检索 · 两条通知，哪天才是截止日？

演示空间里，12 月 11 日的开题通知要求 **16 日 17:00** 前提交。14 日发出的新通知把期限改到了 **18 日 17:00**。在「通知原文」搜索「开题」，先选旧通知，再选新通知，就能看到助手如何处理改期。

1. **找到原文。** 桌面端用 SQLite FTS5 的 trigram 索引和 BM25 排序。遇到「开题」这样的两个字短词，改走词汇匹配。
2. **判断新旧。** 通知的发布时间和导入时间分别保存。助手按同一主题的发布时间检查更新，选到旧通知会提示查看新记录。遇到无法区分的同刻通知，先请用户核对。
3. **保留依据。** 确认后，日程通过 `event.source` 关联原文的 `note.uid`。之后仍可回到通知核对截止时间。

[时间与来源规则](desktop/xixu/agent/rules.py) · [通知检索与数据表](desktop/xixu/store.py) · [来源回归测试](desktop/tests/test_sources.py)

### 手机上的日常操作

- **调课与课表更新**　支持单次调课、整天互换和变更预览。可导入 Excel、PDF 或课表图片。深圳技术大学用户可在「设置 → 课表设置」选择教务系统导出的文件，按课程和教学周核对差异，保留手动调整。
- **语音和多轮对话**　配置 SenseVoice 后，手机通过 sherpa-onnx 在本机转写语音，结果先进入原对话草稿。不同对话分别保存草稿和上下文，日期或节次不明确时可以接着补充。
- **主动发现待办**　从已导入的资料里提取行动和时间线索，与已有安排比对。建议保留原文，用户确认事项与自己有关后再加入日程。
- **时间信箱**　为重要事项开启来信，回看真实进度，给未来的自己留一句承诺。到期后可以对照回信，留下允许下次引用的原话。
- **图文备忘录**　保留上次编辑时间，支持查看附件、删除后撤销和原件导出。完整备份包含业务快照、引用的图片和原件，密钥与设备配对凭据单独管理。

## Agent 如何决策

```mermaid
flowchart LR
    A[用户请求] --> B{本机意图识别}
    B -->|信息不足| C[追问缺失字段]
    B -->|查询| D[查日程或检索原文]
    B -->|明确操作| E[检查时间和冲突]
    D --> F[回答并展示依据]
    E --> G[预览变更]
    G -->|用户确认| H[核对版本并保存]
    G -->|放弃| I[保留原安排]
```

**查询和写入分开。** 在桌面演示中，先问「明天 14 点开会行不行」，助手只查时间。再说「那就按建议时间安排小组讨论」，助手才会沿用上轮空档生成提案。资料发生变化时，保存前会要求重新核对。

| 工程问题 | 实现方法 | 源码 |
| --- | --- | --- |
| 怎样区分询问和指令？ | 桌面端先解析疑问、否定和时间，再依次执行安全、查询、变更、排程规则。`first_fit` 扫描同日已占区间，在推荐时段内查找能容纳完整时长的空档 | [解析器](desktop/xixu/agent/language.py) · [规则链](desktop/xixu/agent/engine.py) · [空档算法](desktop/xixu/policy.py) |
| 两个窗口同时确认怎么办？ | SQLite 写事务先核对请求标识和 SHA-256 摘要。相同请求返回原回执，新请求检查版本，再一起写入日程、版本和日志 | [事务实现](desktop/xixu/store.py) · [并发验证](desktop/tools/race.py) |
| 切换对话后，回答发到哪里？ | 鸿蒙端将任务、执行批次和消息分开管理，结果以固定消息 ID 交付原会话。中断后可接续，恢复不会自动重放日程写入 | [任务引擎](xixu-harmony/web/modules/assistant-engine.js) · [调度](xixu-harmony/web/modules/assistant-runtime.js) · [结果交付](xixu-harmony/web/modules/assistant-results.js) |
| 模型能看到和修改什么？ | 手机在发送前展示资料，支持逐段核对。工具参数按 JSON Schema 校验，日程修改另行展示差异并等待确认 | [发送核对](xixu-harmony/web/modules/assistant-network.js) · [工具定义](shared/tool-schemas.json) · [保存与撤回](xixu-harmony/web/modules/assistant-core.js) |

[Agent 架构与任务生命周期](docs/SUPER_AGENT_ADAPTATION.md) · [桌面领域模型](desktop/docs/model/domain.puml) · [确认顺序图](desktop/docs/model/confirm.puml)

## 个人知识库与模型接入

**“有张截图写着出行要带什么，能帮我找出来吗？”** 同步选中的备忘录和原件后，可在电脑上建立页面索引。文档检索可以定位 PDF 原页，配置本地 Granite 视觉嵌入模型后还可以用文字描述查图片。手机点开结果即可核对来源。

- **检索增强生成（RAG）**　手机端使用中文 n-gram、词汇别名和 BM25 风格评分。电脑端可将 SQLite FTS5 与 FastEmbed 向量召回结果用 RRF 融合，再做轻量精排或本地 CrossEncoder 精排。Chroma 和 Milvus 可选，正文与原件独立保存，索引可重建。
- **模型网关**　填写基础 URL 和 API 密钥，选择自动认证、Bearer 或 `x-api-key`，即可向支持模型列表的上游获取、筛选和选择模型，也可手填模型 ID。支持 Chat Completions、Responses、Claude Messages，提供连接测试、SSE 流式回复与取消。
- **发送前核对**　支持电话、邮箱、带标签的姓名和编号以及自定义隐藏词打码。电脑端可选 GLiNER 识别人名。使用 Brave Search 或 SearXNG 时，先核对搜索词和发送目的地。
- **分段耗时**　电脑服务分别记录召回、精排、首段回复和总耗时，便于定位等待发生在哪一步。

[模型预设](shared/provider-catalog.json)包含 DeepSeek、通义千问、Kimi、豆包、OpenAI、Gemini 兼容端点与 Claude。[模型发现](xixu-harmony/web/modules/model-settings.js) · [页面检索](companion/xixu_hub/page_search.py) · [向量适配](companion/xixu_hub/vectors.py) · [精排](companion/xixu_hub/reranking.py) · [电脑扩展配置](companion/README.md)

<details>
<summary><strong>支持导入哪些资料？</strong></summary>

| 入口 | 格式与处理 |
| --- | --- |
| 手机图文备忘录 | TXT、Markdown、CSV、HTML、约定 JSON、DOCX、PDF、PNG、JPEG、WebP，扫描页可使用本机 OCR |
| 手机原件归档 | 华为 `.hdoc` 和旧版 `.doc` 按原始字节归档，支持校验和原样导出 |
| 电脑聊天导入 | QQ 标准 TXT，QQ、钉钉、微信按约定格式导出的 JSON / CSV。用户手动选文件并核对，保留会话、发言者、发送时间和消息标识 |

[原件归档](xixu-harmony/web/modules/note-archive.js) · [分块备份与校验](xixu-harmony/web/modules/archive-io.js) · [聊天解析](companion/xixu_hub/chat_exports.py)

</details>

## 技术栈与源码

| 模块 | 关键技术 | 代码入口 |
| --- | --- | --- |
| HarmonyOS | ArkTS、ArkUI、ArkWeb、JavaScript、CSS，原生桥接和后台语音解码 | [原生层](xixu-harmony/entry/src/main/ets/) · [课表比对](xixu-harmony/web/modules/school-timetable.js) · [附件查看](xixu-harmony/web/modules/attachment-viewer.js) |
| 手机 Agent | JSON Schema 工具注册、独立会话、任务队列、持久化 Outbox、HTTP / SSE | [工作台](xixu-harmony/web/modules/assistant-workbench.js) · [事项发现与时间信箱](xixu-harmony/web/modules/assistant-intelligence.js) · [本机检索](xixu-harmony/web/modules/rag.js) |
| Windows | Python 3.12、PySide6、SQLite、FTS5、BM25、PyInstaller | [领域对象](desktop/xixu/domain.py) · [接口](desktop/xixu/ports.py) · [界面](desktop/xixu/ui/) |
| 个人知识库 | FastAPI、HTTPX、SQLite、SHA-256 原件校验，按需接入 Chroma / Milvus | [同步](companion/xixu_hub/note_sync.py) · [隐私处理](companion/xixu_hub/privacy.py) · [请求耗时](companion/xixu_hub/telemetry.py) |
| 自动化验证 | Playwright、unittest、pytest、GitHub Actions | [持续集成工作流](.github/workflows/ci.yml) · [多轮对话评测](evaluation/agent-reliability/) |

## 快速开始

```powershell
git clone https://github.com/jiajunlin949-stack/xixu-planner.git
cd xixu-planner
```

以下命令均从仓库根目录开始，任选一个入口。

**Windows 离线体验**　Windows x64、Python 3.12。去掉 `--demo` 即可进入个人空间。

```powershell
.\desktop\Start.cmd --demo
```

**鸿蒙应用的网页预览**　Node.js 22。启动后打开 [本机预览](http://127.0.0.1:8767/)。原生文件选择、语音、OCR 和系统提醒通过 ArkTS、ArkUI 与 ArkWeb 桥接，见 [HarmonyOS 构建说明](docs/NATIVE_BUILD.md)。

```powershell
node work/prepare-native.cjs
node work/serve-native-preview.cjs
```

**个人知识库服务**　Python 3.12。默认仅监听本机，手机配对、向量库和页面索引见 [配置指南](companion/README.md)。

```powershell
cd companion
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m xixu_hub serve --open
```

[五分钟体验](docs/DEMO.md) · [Windows 打包与使用](desktop/README.md) · [网页层 JavaScript 模块](xixu-harmony/web/modules/)

## 工程验证

**2,000 条日程、400 条通知，如何减少重复读取？** 桌面端先查 SQLite 数据版本，版本相同就复用内存中的不可变快照，版本变化再重新读取。每个问题仍独立决策。本次本机配对测试中，单次决策 P95 从 **19.436 ms 降至 3.781 ms**，降幅 **80.5%**。每种方式测量 200 次，计时范围为本地 `PlannerAgent.advise()`。

| 验证对象 | 结果 | 验证内容 |
| --- | --- | --- |
| Windows 工作台 | 111 项测试通过 | 意图、时间、来源、事务、撤销和界面交互 |
| 网页与原生资源 | 48 个网页回归脚本和 2 个资源准备步骤通过 | 课表、资料、会话隔离、变更确认、模型配置与交互 |
| 电脑知识库服务 | 本地 44 项通过，含 Chroma 持久化 | 同步、检索、配对、隐私和模型协议 |
| 手机意图路由 | 52 / 52 条合成用例匹配 | 查询、记录、取消、调课与上下文续接 |
| 电脑检索排序 | Recall@5 **1.000**，MRR **0.9611** | 20 份合成资料、30 个问题，使用词汇召回、RRF 和轻量精排 |

[对应版本的 GitHub Actions](https://github.com/jiajunlin949-stack/xixu-planner/actions/runs/50318580236) · [实验条件与复现命令](docs/VALIDATION_STATUS.md) · [合成评测](evaluation/README.md)

## 许可与贡献

项目自有源码按 **GPL-3.0-only** 发布，见 [LICENSE](LICENSE) 与 [COPYRIGHT](COPYRIGHT)。第三方组件保留各自许可，详见 [第三方声明](THIRD_PARTY_NOTICES.md)。设计参考与适配范围见 [设计说明](docs/SUPER_AGENT_ADAPTATION.md)。

欢迎提供可复现问题和改进建议，参见 [贡献说明](CONTRIBUTING.md) 与 [安全说明](SECURITY.md)。请勿在公开 Issue、PR、日志或截图中上传私人资料、API Key 或签名材料。
