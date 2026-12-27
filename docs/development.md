# 开发指南

[返回首页](../README.md)

以下命令从仓库根目录执行，使用 Windows PowerShell。普通用户直接下载安装包即可。

## 从源码构建
以下命令用于 Windows PowerShell。准备 **Git、Python 3.12 和 Node.js 24（含 npm）**，首次安装依赖需要联网。源码包含前端、后端和桌面程序，需要按顺序构建。

### 1. 下载源码

```powershell
git clone https://github.com/Sirchen079/visual-schedule-planner.git
cd visual-schedule-planner
```

也可以下载源码 ZIP 并解压，然后在解压后的仓库根目录打开 PowerShell。根目录应能看到 `backend-v2`、`frontend-v2` 和 `electron-v2`。

### 2. 安装依赖

```powershell
python -m venv backend-v2/.venv
backend-v2/.venv/Scripts/python.exe -m pip install -r backend-v2/requirements-lock.txt
backend-v2/.venv/Scripts/python.exe -m pip install -e "./backend-v2[dev]"
npm --prefix frontend-v2/app ci
npm --prefix electron-v2 ci
```

如果系统找不到 `python`，先确认 Python 已加入 PATH，或使用 `py -3.12` 代替第一行的 `python`。这些命令直接调用虚拟环境里的 Python，无须执行激活脚本。

### 3. 构建并启动

```powershell
npm --prefix frontend-v2/app run build
backend-v2/.venv/Scripts/python.exe backend-v2/scripts/build.py
npm --prefix electron-v2 start
```

前端构建后由后端托管；后端构建脚本会启动临时实例，检查健康接口与正常退出。首次构建可能需要几分钟，等待命令成功结束后再执行下一条。完成后也可以双击根目录的 `start.bat` 启动。

### 4. 生成 Windows 安装包

完成上述构建后，在仓库根目录执行：

```powershell
npm --prefix electron-v2 run dist
backend-v2/.venv/Scripts/python.exe backend-v2/scripts/check_release.py
```

安装包输出到 `electron-v2/dist/zhishi-Setup-<版本>.exe`。构建产物、数据库和密钥不应提交到仓库。

`check_release.py` 用根目录的 `VERSION` 核对安装包名称、长度和更新清单中的 SHA-512，并逐块核对差分索引。全部通过后在同一目录生成 `SHA256SUMS.txt`。校验失败时先修正构建，重新运行校验。

将同一次构建的安装包、`.blockmap`、`latest.yml` 和 `SHA256SUMS.txt` 上传到相应的 GitHub Release 草稿，逐件比对远端摘要后再发布。自动更新从已发布的 Release 获取版本。开发预览不自动更新。

### 5. 版本号

`VERSION` 是版本号的唯一事实源；其余声明由校验脚本比对。发版时先改版本号再构建：

```powershell
$version = Read-Host '输入发布版本号（X.Y.Z）'
backend-v2/.venv/Scripts/python.exe backend-v2/scripts/check_versions.py --set $version
backend-v2/.venv/Scripts/python.exe backend-v2/scripts/export_contracts.py
node backend-v2/scripts/generate_rest_contract.mjs
```

`--set` 会写入 `backend-v2/pyproject.toml`、`backend-v2/src/zhishi/__init__.py`、`electron-v2/package.json`、`electron-v2/package-lock.json` 与三个 README 的版本号；`openapi.json` 属生成物，由 `export_contracts.py` 重新生成。完成后用下一条命令确认十处声明一致：

```powershell
backend-v2/.venv/Scripts/python.exe backend-v2/scripts/check_versions.py
```

`scripts/build.py` 在打包前会自动执行同一校验，不一致时直接失败——避免构建出与 `VERSION` 不符的安装包。测试与打包验证脚本不重复维护版本字面量：它们直接读 `VERSION` 或 `zhishi.__version__`。

## 本地开发

在第一个 PowerShell 窗口启动后端：

```powershell
cd backend-v2
.venv/Scripts/python.exe -m zhishi.server.app --port 8421
```

另开一个 PowerShell 窗口，在仓库根目录启动前端：

```powershell
npm --prefix frontend-v2/app run dev
```

打开终端显示的本地地址，通常为 `http://localhost:5173`。Vite 将接口代理到 `127.0.0.1:8421`，保留原 Host，以通过后端的同源校验。不要将开发服务器或后端暴露到公网。

桌面版后端封装了前端静态文件。改动前端后，先构建前端，再运行后端构建脚本，最后启动 Electron。只改动 Python 时，从后端构建开始。

## 代码结构

- `backend-v2/src/zhishi/domain/`：领域模型、校验和业务服务。
- `backend-v2/src/zhishi/agent/`：模型运行、工具、权限、上下文与会话保存。
- `backend-v2/src/zhishi/adapters/`：模型目录、文件解析、联网与 MCP 适配。
- `backend-v2/src/zhishi/server/`：FastAPI 应用、路由及 SSE 接口。
- `frontend-v2/app/src/`：Vue 视图、组件、Pinia 状态和 API 客户端。
- `electron-v2/`：后端进程管理、窗口、托盘、通知与系统交互。

业务数据以领域服务为入口，路由负责传输和响应校验。前端 REST 与 SSE 类型从后端定义生成。

## 运行测试

```powershell
Push-Location backend-v2
.venv/Scripts/python.exe -m pytest
Pop-Location
npm --prefix frontend-v2/app test
npm --prefix frontend-v2/app run build
npm --prefix electron-v2 test
```

后端测试使用临时数据库、合成文件和模型替身。桌面测试检查进程配置、悬浮窗与设置逻辑；后端打包脚本另含进程启动和退出检查。Electron 中的自检入口使用隔离数据目录，供本地打包诊断使用。

### 发布前的交互回归

在独立数据目录中使用合成记录，保留上一版的数据库副本用于升级测试。每轮记录源码提交、窗口尺寸、测试结果和安装包校验值。

| 场景 | 验收条件 |
| --- | --- |
| 首次启动与升级 | 空库能完成第一条待办练习。旧库启动后保留任务、日程和日记，已有用户不再收到首次引导。 |
| 手动排期 | 在今日选空档，搜索子任务或标签后安排父任务。调整首尾、改期、清空时间、移除和恢复时，核对日历、时间轴和看板。移动到已有排期的日期不能覆盖原内容。 |
| 重复日程 | 在周视图拖选时段，创建隔周系列并设提醒。用另一组首场空闲、后续重叠的会议检查预览。改期后核对新首日、总次数和提醒，导入课表保留原周次。 |
| 重复任务 | 用旧库升级，完成最后一项子任务。修改下一期后，重启、撤销并重新完成上一期，确认下一期只有一份，保留清单、标签和提醒。 |
| 截止与负载 | 在截止当分钟、下一分钟和跨午夜后核对今日、看板、时间轴与后台统计。日容量按每次排定时长扣减，时间不完整时使用预估。 |
| 日历导出 | 分别导出日程、任务与组合文件。解析 ICS 核对条数、时间和 UID，任务说明、排期备注和已完成任务不应出现。 |
| 日记草稿 | 切日期、切栏目、重启后保留未提交的正文与心情。另一来源修改日记时可对照两份内容。更新前写入失败须提示重试。 |
| 搜索与定位 | Ctrl+K 以同一关键词查十二类记录，检查翻页、重复进入、选中行与实际打开的内容。用已归档目标、同名习惯、长原文和早于首屏的日记及报告核对。 |
| 收件箱 | 在三类草稿之间切换、退回补充、并发修订、末页忽略与撤销。确认实际记录与原文双向可达，测试改期、软删除、恢复和彻底删除后编号复用。 |
| 通知 | 准备一条未读和至少 50 条时间更晚的已读记录。核对未读筛选、分页、开窗后改期、回收站跳转和桌面合并提醒。 |
| 专注与复盘 | 暂停跨午夜，重启再继续。用同名任务和休息记录核对日期归属与任务累计。修改记录后复盘更新，已保存报告不变。切到上月和跨年周检查本地和模型输入。 |
| 日记导出和恢复 | 混合正文、草稿和已删除记录，核对预览篇数与 Markdown 中的日期、心情和换行。同日另写后恢复旧版，不能覆盖新文或丢失草稿。 |
| 收支和账单 | 跨月混合币种，按分类与 #编号查询，核对页数、汇总和 Excel 全部匹配行。关联已有支出后总额不变，已用支出不能重复关联。 |
| 习惯与目标 | 按日和周核对多次打卡、撤销、跨周补记和连续周期。检查同名习惯改名、移到回收站和恢复后的关键结果。旧库升级两次，关联编号不变。 |
| 对话与审批 | 用本地模型替身分别新建、改写、拒绝和批准。手动修改审批中的记录后，旧审批不能覆盖新内容。翻看历史时流式回复不抢滚动位置。 |
| 会话历史 | 取 40 条以上消息，在页首放同一轮的多条插话，向前翻到首条。核对前后文、改名、附件名搜索与 Markdown。两个窗口切换同名会话，确认草稿、附件和待发队列各归原会话。 |
| 窗口与离线使用 | 在窄窗口和宽窗口检查深浅主题、键盘操作、设置分类和教程。未配置模型时也能手动录入，并能离线查看说明。 |
| 发布文件 | 从同一次构建取安装包、差分索引和更新清单。核对安装包大小与清单中的 SHA-512，生成 SHA256SUMS.txt，上传后比对远端摘要。 |
| 模型管理 | 用本地服务和测试密钥检查启用、停用、取消删除和确认删除。更换地址或协议后，旧密钥不能用于新服务。移除 OCR 密钥后保留地址和模型，重启后复查。 |

### 会话与搜索

- 列表用 `GET /ai/conversations?limit=31&offset=0`，最后一行判断是否有下一页。指定 `ids` 只取相应会话。正文用 `GET /ai/conversations/{cid}?limit=40&before=...`，不带分页参数仍支持旧调用。插话写入顺序晚于助手行，翻页取本页最小编号，同轮插话随助手行一起返回。
- 工作区恢复先读状态、再加载消息与文件夹。状态中的 `message_count` 是会话总量。空闲同步复用已读消息，流式更新只合并最新页。页间没有重叠时重新从最新页查看。
- `POST /api/search` 仅在 `scope=chat` 时查消息、问答和附件名。指定 `conversation_id` 限定为单一会话的消息。标题与消息用会话编号和可选的 `message_id` 区分。阅读窗口按消息编号取前后文，查找词不进入路由。
- 问题卡按会话和运行编号归到所属回复。检索、前后文和 Markdown 共用 `question_text`，只包含题干、状态或已提交的答案。输入框草稿在对应窗口本地筛选。回归测试见 `test_conversation_history.py`、`conversation-history.test.ts`、`ConversationList.test.ts` 和 `ConversationReader.test.ts`。

### 排期和重复规则

- `POST /api/schedule/tasks` 同一事务写入任务和首次排期。手动新增用 `POST /api/schedule/entries?create_only=true`，同日重复返回 409。不带参数的旧调用保留原行为。PATCH 省略时间表示保留，传 `null` 表示清除。
- 日历、提醒和 13 周冲突预览共用 `occurrence_dates`。预览的 `anchor` 表示系列首日，`start` 表示查看起点。预览只返回相关日期和已有时段。调整时刻在前端重新求交集。
- 任务按完成操作生成下一期。旧库启动时添加可空的 `tasks.next_task_id`，保留历史记录，避免按同名推断关联。永久删除下一期会解除关联。重复任务的清单重置，排期保留在原任务。
- 七天冲突检查在一个日期窗口内读取日程和任务排期，两次查询的回归测试位于 `backend-v2/tests/domain/schedule/test_conflicts.py`。

### 本机搜索与历史记录

- `POST /api/inbox/search` 按关键词、类型和核对条件统计所有状态的数量，按选中状态分页。列表用批量查询补回来源、实际标题、日期和删除状态。修改和落实都携带版本号。原文与已落实草稿保持不变。
- `POST /api/notifications/search` 返回匹配总数及全局未读数。`GET /api/notifications/pending?after_id=…` 按新增编号汇总，补发的较早提醒也能被发现。桌面通知与面板共用 `POST /api/notifications/{id}/open`，重新定位后仅将这一条标为已读。

- `POST /api/search` 的查询词放在请求体内。按来源返回总数和片段，单类可翻页。路由仅带日期和记录编号。日记草稿由日记本本地合并，文件正文检索沿用资料库索引。
- `GET /api/journal/history` 以 `before` 指定不含当日的日期上界，目录只读开头 80 个字符。日记正文按日期加载。旧的全文列表仍可用。编辑器删除通过 `POST /api/journal/{day}/trash` 核对版本。回收站按删除记录编号恢复，`selection` 和 `export` 共用筛选逻辑。
- `POST /api/ledger/report` 和 `POST /api/ledger/export` 共用过滤条件，报表分页，Excel 返回整组记录。账单的候选支出按日期、金额、币种和账户匹配，排除已删除或已关联的支出。
- 习惯打卡按本地日期计算。旧库首次添加 `key_results.habit_id` 时对同名习惯沿用原先最小的有效编号。目标统计按起止日期包含首尾两天，以实际打卡和任务完成时间计算。

### 计时与复盘

- `time_logs.pauses_json` 存放暂停区间。旧库和 2.32 备份缺少该列时，按空数组处理。计时结束或修改后重新计算区间内的有效分钟。跨午夜按两端累计完整分钟之差分配，日合计与整段用时一致。任务编号是统计依据，标题保留计时时的文本。
- `/api/focus/logs` 与 `/api/focus/stats` 的 `through` 是最后一天，默认取本地今天。补记和修改使用半开区间，不能相互覆盖。暂停或结束请求带当前编号。悬浮窗通过同源 BroadcastChannel 通知主窗口重新查询，消息不含任务内容。
- `GET /ai/review` 和日报、周报共用 `domain/review.py`。周一到周日为一周，任务清单取前 20 项，数量与时间汇总不截断。`POST /ai/reports/{daily|weekly}` 传 `local: true` 时只生成本地 Markdown，相同内容复用最近一份本地记录。
- `POST /ai/reports/search` 使用字面关键词，`before_id` 是不包含该编号的上界。正文定位在经清理的 Markdown 文本节点上创建 Range，复制与下载使用原始正文。回归用例见 `test_focus_calendar.py`、`test_period_review.py`、`FocusBar.test.ts` 和 `ReportsView.test.ts`。

### 手动备份与切换数据

- 桌面主窗口通过 `zhishiBackup` 调用本机选择器。备份路径由主进程传给 `zhishi-backend.exe --backup-to 目录`，恢复使用 `--restore-copy 备份.zip`。命令行只执行这一项操作，结果写入标准输出。HTTP 接口不接受备份路径或数据库导入。
- 备份持有同一个 SQLite 只读事务。ZIP 的 `manifest.json` 记录格式版本、创建时间、表行数和附件 SHA-256。每个表按列名和 JSON 行存储，二进制技能包用 Base64。恢复用当前应用的表定义和绑定参数新建数据库，核对外键和文件后才公布副本。变更表结构时同步更新 `infra/backup.py` 和往返测试，保留已发布格式的读入能力。
- 安装版默认以 `%APPDATA%\ZhishiV2\data` 为根。原库位于 `v2`，副本位于同级 `恢复副本-日期-时间-编号\v2`。`current-data.txt` 记录当前目录标识。首次启动沿用原始数据。最近一次导出信息随各自的数据目录保存。
- 回归使用 `backend-v2/tests/infra/test_backup.py`、`electron-v2/scripts/desktop-backup.test.js` 和前端的 `BackupSettings.test.ts`。打包后的 `--smoke-quit --backup-selftest` 只用于全新的临时目录。将 `ZHISHI_BACKUP_QA` 设为临时目录绝对路径，`ZHISHI_SHELL_USER_DATA_DIR` 和 `ZHISHI_SHELL_DATA_DIR` 分别设为该目录下的 `user` 和 `data`。在临时目录写入内容为 `seed` 的 `stage` 文件，无换行。程序模拟文件选择和重启确认，实际重启三次，校验原库、副本、双窗口草稿和附件。最后一轮 `checks.log` 出现 `BACKUP_SWITCH_PASS`，并由桌面冒烟检查进程退出。

## 更新接口类型

改动响应模型或 SSE 事件定义后，重新导出并提交生成文件：

```powershell
Push-Location backend-v2
.venv/Scripts/python.exe scripts/export_contracts.py
Pop-Location
Copy-Item backend-v2/docs/contracts/events.d.ts frontend-v2/app/src/api/contracts/events.d.ts
node backend-v2/scripts/generate_rest_contract.mjs
npm --prefix frontend-v2/app run build
```

OpenAPI、事件 JSON Schema 和事件 TypeScript 定义位于 `backend-v2/docs/contracts/`。生成文件中的说明来自后端模型，修改说明时也应重新生成，避免两端不一致。

## 提交约定

只提交源码、必要的用户与开发文档、依赖锁和可复用测试。不要提交真实数据库、附件、日志、备份、凭据、个人路径、会话记录或临时实验产物。复现问题使用合成数据，注释说明行为、边界和原因。

当前源码不提供 1.x 数据导入工具；数据库启动时的补列逻辑仅处理当前数据模型的结构升级。
