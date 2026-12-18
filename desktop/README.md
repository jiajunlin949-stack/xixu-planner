# 汐序 · Windows 日程工作台 1.3.0

XixuDesk 使用 Python、PySide6 和 SQLite，在电脑上独立完成日程查询、冲突检查和通知检索。规则引擎在本机运行，无需模型密钥或配对服务。

## 启动

Windows x64 安装 Python 3.12 和 Python 启动器后，在本目录打开 PowerShell。首次从源码启动时，脚本会创建虚拟环境并联网安装依赖。

```powershell
.\Start.cmd --demo
```

- **查空档**　问“明天14点开会行不行”，查看已有安排和可用时段。接着说“那就按建议时间安排小组讨论”，核对时间后再确认。
- **找原文**　在“通知原文”中搜索“开题”，比较两次通知的发布时间和截止日期。选择新通知提取日程，保存后可回看原文。
- **撤销**　在“变更记录”中检查最近一次操作，选择撤销并确认。

演示空间使用临时数据。运行 `.\Start.cmd` 可打开个人空间，数据库位于 `%LOCALAPPDATA%\XixuDesk\xixu.sqlite3`。使用“资料交换”中的“完整备份”迁移个人库，请妥善保管备份文件。

## 从输入到保存

[意图解析](xixu/agent/language.py) 区分提问、否定与操作请求。[决策规则](xixu/agent/rules.py) 检查通知是否已更新、时间是否冲突，给出可核对的建议。[存储层](xixu/store.py) 支持 SQLite FTS5 与 BM25 检索，保存时核对请求标识和数据版本，在同一事务中记录日程变更与日志。

[用例图](docs/model/usecase.puml) · [领域模型](docs/model/domain.puml) · [确认顺序图](docs/model/confirm.puml)

## 测试与打包

在本目录执行以下命令。构建完成后，复制完整的 `dist\Xixu` 目录即可在 Windows 上运行，保留可执行文件与运行库的相对位置。

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.\.venv\Scripts\python.exe -m unittest discover -v
.\.venv\Scripts\python.exe -m tools.build
```

[使用说明](docs/first-run.txt) · [第三方组件](licenses/NOTICE.txt) · [许可协议](LICENSE)
