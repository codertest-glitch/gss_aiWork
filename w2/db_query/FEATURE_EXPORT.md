# 查询结果导出功能(FEATURE_EXPORT)

> 为 Database Query Tool 新增"查询结果导出"能力,覆盖三条需求:导出格式支持、自动化流程、用户交互。
> 本文档记录三条功能的设计思路、技术实现与关键决策。

---

## 一、功能概述

| 编号 | 需求 | 落地形态 |
|---|---|---|
| ① | 导出格式支持:结果可导出为至少两种格式(CSV、JSON) | 前端结果区 "EXPORT CSV / EXPORT JSON" 按钮(浏览器下载) |
| ② | 自动化流程:执行查询 + 导出结果一键完成 | 终端 `/dbq` 自定义命令 + 界面查询后弹窗一键导出 |
| ③ | 用户交互:查询后主动询问是否导出 | 界面查询成功后自动弹 Modal;终端 `/dbq` 用 AskUserQuestion |

设计上把导出能力做成**两条互补通道**:

- **浏览器通道(功能①②③ 界面侧)**:用户在前端点按钮或被弹窗引导,浏览器直接下载文件。
- **命令通道(功能②③ 自动化侧)**:用户在 Claude Code 输入 `/dbq`,一条命令完成"自然语言/SQL → 查询 → 询问 → 导出文件到磁盘"。

两条通道共享同一套后端查询能力(REST API),互不重复造轮子。

---

## 二、设计思路

### 功能 ① 导出格式支持(CSV / JSON)

**设计目标**:查询结果能以两种通用格式导出,且文件能被 Excel、程序正常消费。

**设计思路**:
- **选 CSV 与 JSON**:CSV 是表格数据的事实标准(Excel/Numbers/数据库导入都认);JSON 保留结构、便于程序二次处理。两者覆盖"人看"与"机器读"两类场景。
- **浏览器端 Blob 下载**:导出在**前端**完成,无需后端新增端点——用 `Blob` + `URL.createObjectURL` 触发浏览器下载。好处是零网络往返、不增加后端复杂度。
- **CSV 转义遵循 RFC 4180**:字段含逗号、双引号、换行时自动用双引号包裹并把内部 `"` 转义为 `""`,避免 Excel 错列。
- **编码选 UTF-8**:前端 Blob 用 `charset=utf-8`。命令通道的磁盘文件进一步用 `utf-8-sig`(带 BOM),确保 Excel 双击打开中文不乱码。

**实现位置**:`frontend/src/pages/Home.tsx`
- `exportToCSV()`(158–189 行):拼表头 → 逐行转义 → Blob 下载。
- `exportToJSON()`(210–222 行):`JSON.stringify(rows, null, 2)` → Blob 下载。
- 结果卡片右上角两个按钮(627–640 行)调用上述函数。

### 功能 ② 自动化流程(一键查询 + 导出)

**设计目标**:把"执行查询"和"导出结果"串成一个可一键触发的自动化步骤(需求原文明确要求用 Claude Code 的 Command / Agent)。

**设计思路**:
- **载体选择:自定义 Command `/dbq`**。Command 用 `$ARGUMENTS` 接参、流程确定可复现,正好匹配"一条命令/简单命令触发"的语义;而 Agent/Skill 更偏自动触发,对一条确定流水线略显多余。
- **查询走后端 REST,不直连数据库**。这是最关键的架构决策:
  - 复用后端已有的 **sqlglot 只读校验**(强制 SELECT、拦截写操作)、**自动补 LIMIT 1000**、**datetime→ISO 序列化**、**查询历史落库**;
  - **不在命令/脚本里出现数据库密码**——凭证只存在于后端 `.env`,避免敏感信息泄漏到可能被提交的命令文件;
  - 绕开"本机无 mysql 命令行客户端"的环境限制。
- **NL→SQL 由 Claude Code 自身完成**。后端的 NL2SQL(`/query/natural`)依赖 OpenAI key,而当前环境无 key;但 Claude Code 本身就是大模型,原生具备自然语言→SQL 能力,因此命令里由 Claude 读 schema 直接生成 SQL,不消耗 OpenAI key。
- **导出落盘用 Python 脚本**(`export_result.py`)。Windows + 中文场景下,Python `csv` 模块的 RFC4180 转义与 `utf-8-sig` 比 PowerShell `Export-Csv` 更可靠;脚本从 stdin 读结果 JSON,职责单一、易复用。
- **界面侧的一键**:查询执行成功后弹出的 Modal 里,点"导出 CSV/JSON"即下载——查询→导出在同一个交互里完成,无需另找按钮。

**实现位置**:
- `.claude/commands/dbq.md`:命令定义(解析输入 → 生成SQL → 执行 → 展示 → 询问 → 导出)。
- `backend/scripts/export_result.py`:导出助手(stdin 读 JSON → 写 CSV/JSON)。

### 功能 ③ 用户交互(查询后主动询问)

**设计目标**:查询完成后,系统/AI **主动**询问用户是否导出,而非等用户自己找按钮。

**设计思路**:
- **触发时机**:查询**成功且返回了数据**时才询问(空结果无导出意义,不打扰用户)。
- **界面侧**:查询成功的回调里自动 `setExportModalOpen(true)`,弹出一个 Modal 显示"查询完成,共 N 行,是否导出?",并提供"导出 CSV / 导出 JSON / 暂不导出"。用户点选即导出——**主动询问 + 一键导出**在同一弹窗闭环。
- **命令侧**:`/dbq` 在展示结果后,用 `AskUserQuestion` 工具向用户提问"导出成 CSV / JSON / 不导出",根据回答继续;若用户在命令里带了 `--export csv|json` 则跳过询问、零交互直接导出。

**实现位置**:
- 界面:`Home.tsx` 新增 `exportModalOpen` 状态 + `<Modal>` 组件(查询成功后触发)。
- 命令:`dbq.md` 步骤 4(AskUserQuestion)与 `--export` 短路逻辑。

---

## 三、整体数据流

### 界面通道
```
用户在 SQL 编辑器输入 → EXECUTE
  → POST /api/v1/dbs/{name}/query (后端 sqlglot 校验 + 执行)
  → 前端拿到 QueryResult,渲染表格
  → 同时自动弹出"导出?"Modal          ← 功能③
  → 用户点 CSV/JSON                    ← 功能②
  → exportToCSV/exportToJSON (Blob 下载)  ← 功能①
```

### 命令通道(`/dbq`)
```
/dbq <自然语言或SQL> [--export csv|json]
  → (自然语言时) GET /api/v1/dbs/{name} 拉 schema → Claude 生成 SQL   ← 不消耗 OpenAI key
  → POST /api/v1/dbs/{name}/query (WebClient, UTF-8)
  → Markdown 表格展示结果
  → AskUserQuestion 询问导出(或 --export 直接跳过)                   ← 功能③
  → $json | python export_result.py --format <csv|json> --output ...   ← 功能①②
  → 汇报 SQL / 行数 / 耗时 / 文件绝对路径
```

---

## 四、关键技术决策与踩过的坑

| 问题 | 决策 / 解决 |
|---|---|
| 本机无 `mysql` 命令行客户端 | 查询一律走后端 REST(后端用 aiomysql 连库),不依赖命令行 |
| 无 OpenAI key,后端 NL2SQL 不可用 | NL→SQL 改由 Claude Code 自身完成;纯 SQL 查询不受影响 |
| PowerShell 5.1 管道给 Python stdin 会塞入**多个** UTF-8 BOM | 脚本端 `decode("utf-8").lstrip("﻿")` 剥离全部前导 BOM;命令端用 `[Text.UTF8Encoding]::new($false)` 从源头不发 BOM |
| PS 5.1 `Invoke-RestMethod` 对 JSON 响应默认 Latin-1 解码,中文乱码 | 命令统一改用 .NET `WebClient(Encoding=UTF8)` 发请求 |
| CSV 在 Excel 打开中文乱码 | 磁盘文件用 `utf-8-sig`(带 BOM);`newline=""` 防 Windows 空行 |
| 安全:命令/脚本里不出现 DB 密码 | 走 REST,凭证只存后端 `.env`;SQL 经 Claude 自检 + 后端 sqlglot 双重只读校验 |

---

## 五、文件清单

### 新建
| 文件 | 作用 |
|---|---|
| `.claude/commands/dbq.md` | 自定义命令 `/dbq`:NL/SQL → REST 查询 → 展示 → 询问 → 导出 |
| `backend/scripts/export_result.py` | Python 导出助手:stdin 读结果 JSON → 写 CSV(`utf-8-sig`)/ JSON(`ensure_ascii=False`) |
| `exports/`(运行时创建) | 命令通道导出文件落地目录 |

### 修改
| 文件 | 改动 |
|---|---|
| `frontend/src/pages/Home.tsx` | 新增 `exportModalOpen` 状态与查询后弹出的导出询问 `<Modal>`(功能②③ 界面侧) |

### 复用(未改动)
- `POST /api/v1/dbs/{name}/query`:查询端点(只读校验、自动 LIMIT、序列化、历史)。
- `GET /api/v1/dbs/{name}`:元数据端点(供 NL→SQL 取 schema)。
- `Home.tsx` 原有 `exportToCSV/exportToJSON`:功能① 的实现,被新增 Modal 复用。

---

## 六、使用方式

### 界面(浏览器,http://localhost:5173)
1. 选中数据库(如 `interview_db`)。
2. SQL 编辑器输入查询 → 点 **EXECUTE**。
3. 结果出来的同时**自动弹出**"导出查询结果?"对话框(功能③)。
4. 点 **导出 CSV** 或 **导出 JSON** → 浏览器下载文件(功能①②)。
5. 也可不依赖弹窗,直接点结果区右上角的 EXPORT 按钮。

### 命令(Claude Code 终端)
```
# 自然语言 → 生成SQL → 执行 → 询问导出
/dbq 查询每个部门的职位数

# SQL 直入 → 执行 → 询问导出
/dbq SELECT name, budget FROM departments

# 零交互一键(跳过询问,直接导出)
/dbq 查询每个部门的职位数 --export csv
```
导出文件落在 `w2/db_query/exports/interview_db_<时间戳>.csv|json`。

---

## 七、验证

- **导出脚本** `export_result.py`:CSV 中文不乱码、含逗号字段自动加引号、含引号字段 `""` 转义、`null`→空;JSON 可被解析。
- **命令端到端**:`/dbq` 等价流程(自然语言→SQL→WebClient 查询→导出)实测 8 行结果,中文(工程部、数据科学部…)正确落盘。
- **界面端到端**:查询执行后 Modal 按预期弹出,Vite HMR 编译无错误。
