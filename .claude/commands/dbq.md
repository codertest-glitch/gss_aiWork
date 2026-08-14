---
description: 查询 interview_db(MySQL)并可选导出 CSV/JSON 文件。用法 /dbq <自然语言或SQL>。后端需运行在 http://localhost:8000。查询走后端 REST API(复用只读校验与查询历史),不直接连库。
---

# /dbq — 查询 interview_db 并可选导出

用自然语言或 SQL 查询 `interview_db`,展示结果,然后**询问**用户是否导出为 CSV / JSON 文件(或通过 `--export` 零交互直接导出)。

## 输入

```text
$ARGUMENTS
```

解析 `$ARGUMENTS`:

- **为空** → 先问用户想查什么(自然语言)或直接贴 SQL。
- **以 `SELECT` 开头**(忽略大小写与前导空白)→ 当作 **SQL** 直接执行。
- **其它** → 当作**自然语言**,先生成 SQL 再执行。
- **末尾含 `--export csv` 或 `--export json`** → 记下该格式,跳过第 5 步的询问、直接导出(零交互一键完成)。

## 前置检查

后端必须在 `http://localhost:8000` 运行。先快速探测一次:
```powershell
(Invoke-RestMethod http://localhost:8000/health -TimeoutSec 3).status
```
若失败,告诉用户先启动后端(`cd backend; uv run uvicorn app.main:app --reload --port 8000`)再重试,然后停止。

## 工作流

### 步骤 0:编码设置(关键:绕开 PS 5.1 中文乱码坑)
PowerShell 5.1 的 `Invoke-RestMethod` 对未声明 charset 的 JSON 响应默认用 Latin-1 解码,会把后端 UTF-8 中文解成乱码(如"工程部"→"å·¥ç¨é¨")。**故步骤 1/2 的请求一律用 .NET `WebClient`(显式 UTF-8)**。导出管道再单独设一次:
```powershell
$OutputEncoding = [System.Text.UTF8Encoding]::new($false)   # 管道传给 python 时用,无 BOM 的 UTF-8
```

### 步骤 1(仅自然语言):生成 SQL
1. 拉取 schema:
   ```powershell
   $wc = New-Object System.Net.WebClient; $wc.Encoding = [System.Text.Encoding]::UTF8
   $meta = $wc.DownloadString("http://localhost:8000/api/v1/dbs/interview_db") | ConvertFrom-Json
   ```
2. 依据 `$meta.tables`(表名、各列名/类型、行数、外键关系),生成一条 **MySQL `SELECT`**:
   - 用反引号 `` ` `` 包裹标识符;
   - 给含中文或计算出的列加**英文别名**(如 `` AS dept_name ``),输出更稳;
   - 加合理的 `LIMIT`(默认 `LIMIT 100`,后端还会兜底补到 1000);
   - **只生成只读 SELECT**,禁止任何写操作。
3. 把生成的 SQL 用代码块展示给用户,然后进入步骤 2 执行。

### 步骤 2:执行查询
```powershell
$sql  = "<最终 SQL>"
$body = @{ sql = $sql } | ConvertTo-Json -Compress
$wc   = New-Object System.Net.WebClient; $wc.Encoding = [System.Text.Encoding]::UTF8
$wc.Headers["Content-Type"] = "application/json; charset=utf-8"
$json = $wc.UploadString("http://localhost:8000/api/v1/dbs/interview_db/query", "POST", $body)
$r    = $json | ConvertFrom-Json          # $r 用于展示;$json 原文留给步骤 5 导出(最忠实)
```
- `$r` 形如:`{ columns: [{name,dataType}], rows: [{...}], rowCount, executionTimeMs, sql }`,rows 以列名为键。**务必保留 `$json` 原始响应字符串**(步骤 5 导出要用)。
- 若失败(WebException,4xx/5xx):从异常的响应流读 `detail` 错误,最多修正 SQL 重试 **2 次**;仍失败则把错误告知用户并停止。

### 步骤 3:展示结果
用 Markdown 表格展示(行数多时取前 15–20 行),并注明 `rowCount`、`executionTimeMs` 与实际执行的 SQL。

### 步骤 4:询问是否导出(需求③:主动询问)
- 若 `$ARGUMENTS` 已含 `--export csv|json` → 跳过询问,直接用该格式。
- 否则用 **AskUserQuestion** 询问用户,选项:`CSV` / `JSON` / `不导出`。

### 步骤 5:导出文件
用户选定格式后(或 `--export` 指定):
```powershell
$ts  = Get-Date -Format "yyyyMMdd-HHmmss"
$fmt = "<csv 或 json>"
$out = "D:\00-test\geektime-bootcamp-ai-master\w2\db_query\exports\interview_db_$ts.$fmt"
$json | python "D:\00-test\geektime-bootcamp-ai-master\w2\db_query\backend\scripts\export_result.py" --format $fmt --output $out
```
- **直接用步骤 2 保留的 `$json` 响应原文**喂给脚本:已是 UTF-8、结构完整,免去 `ConvertTo-Json` 的深度截断与重复编码风险。
- 脚本会自动创建 `exports/` 目录,CSV 用 `utf-8-sig`(Excel 中文不乱码),JSON 保留中文。
- 用户选"不导出"则跳过本步。

### 步骤 6:汇报
总结:执行的 SQL、返回行数、耗时;若导出了,给出导出文件的**绝对路径**。

## 安全
- **只执行 SELECT**;绝不执行 INSERT/UPDATE/DELETE/DROP/ALTER/CREATE/TRUNCATE 等写操作或包含分号的多语句。后端 `sqlglot` 会兜底拦截,但 Claude 须先自检。
- 查询经后端 REST,数据库凭证只存在于后端配置,**本命令与脚本里一律不出现密码**。

## 备注
- 若返回 0 行,仍正常展示空结果并询问是否导出(导出会得到只有表头的 CSV)。
- 大结果集(接近 1000 行上限)导出前可提示一句"数据量较大"。
