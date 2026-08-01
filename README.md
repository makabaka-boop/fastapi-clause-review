# 合规条款审阅记录服务

基于 FastAPI + SQLite 的结构化条款审阅记录后端。系统不产出法律结论、不处理文件上传，只管理五个核心概念：文档、条款、审阅意见、风险标签、处理记录。

## 运行命令

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
uvicorn app.main:app --port 18103
```

服务监听 `18103` 端口，交互式接口文档见 `http://127.0.0.1:18103/docs`。

运行测试：

```bash
pytest tests/ -q
```

## 数据初始化机制

- 持久化使用 SQLite，数据库文件为项目根目录下的 `clause_review.db`（通过 `app/database.py` 中的 `DATABASE_URL` 配置）。
- 应用启动时（FastAPI `lifespan` 钩子）调用 `init_db()`，执行 `Base.metadata.create_all()` 自动创建全部五张表：`documents`、`clauses`、`review_comments`、`risk_tags`、`handling_records`。无需手动建表或迁移脚本，删除数据库文件后重启即可重建。
- 测试使用独立的临时 SQLite 文件，通过依赖覆盖替换 `get_db`，与运行库完全隔离。

## 代码结构

```
app/
├── main.py          # 应用入口、/health、异常处理器注册
├── database.py      # 引擎、会话、建表
├── models.py        # SQLAlchemy 数据模型（五张表）
├── schemas.py       # Pydantic 请求/响应模型与枚举校验
├── exceptions.py    # 业务异常（404/409/422）
├── repositories.py  # 仓储层：纯数据访问
├── services.py      # 服务层：业务规则与状态流转
└── routers/         # 路由层：documents / clauses / comments / tags
tests/test_api.py    # 接口级测试
```

## 接口分组

### 文档 documents

| 方法 | 路径 | 说明 |
|---|---|---|
| POST | `/documents` | 创建文档（标题、来源部门、版本号；初始状态 `draft`） |
| PATCH | `/documents/{id}/status` | 更新文档状态（`draft`/`in_review`/`finalized`/`archived`） |
| POST | `/documents/{id}/clauses` | 批量新增条款（同一文档内 `sequence` 唯一，重复返回 409） |
| GET | `/documents/{id}/clauses` | 查看文档全部条款，每条附带最新一条审阅意见和已绑定标签 |

### 条款 clauses

| 方法 | 路径 | 说明 |
|---|---|---|
| PATCH | `/clauses/{id}/deprecate` | 废弃条款（重复废弃返回 422；已废弃条款禁止新增意见） |
| POST | `/clauses/{id}/comments` | 给条款添加审阅意见（初始处理状态 `open`） |
| POST | `/clauses/{id}/tags` | 绑定风险标签（如 `ambiguous_scope`、`missing_deadline`、`unclear_liability`；同条款同标签去重） |

### 审阅意见 comments

| 方法 | 路径 | 说明 |
|---|---|---|
| PATCH | `/comments/{id}/status` | 变更意见处理状态，同时写入一条处理记录 |
| GET | `/comments/{id}/history` | 查看该意见的全部处理历史（按时间升序） |
| GET | `/comments/open?risk_level=high` | 按风险等级查询未处理（`open`）意见 |

### 风险标签 tags

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/tags/distribution` | 按标签统计风险分布（每个标签下各风险等级的意见数量） |

### 健康检查

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/health` | 执行 `SELECT 1` 探测数据库连接，返回 `{"status":"ok","database":"connected"}`，异常时返回 503 |

### 审阅工作台 workbench

围绕单个文档的审阅推进视图，含三张额外表：`review_plans`（文档级审阅计划，每文档一条）、`clause_assignments`（条款负责人与优先级，每条款一条）、`stage_conclusions`（阶段性审阅结论）。

| 方法 | 路径 | 说明 |
|---|---|---|
| PUT | `/documents/{id}/plan` | 创建/更新文档审阅计划（负责人、目标日期、备注；upsert） |
| GET | `/documents/{id}/plan` | 查看文档审阅计划（未创建返回 404） |
| PUT | `/clauses/{id}/assignment` | 分配条款负责人、优先级（`low`/`medium`/`high`/`urgent`）、截止日期（upsert；已废弃条款返回 422） |
| POST | `/documents/{id}/conclusions` | 记录阶段性审阅结论（阶段、作者、内容） |
| GET | `/documents/{id}/conclusions` | 查看文档全部阶段结论（按时间升序） |
| GET | `/documents/{id}/dashboard` | 文档风险推进看板，聚合五张现有表：条款总量与废弃数量、各风险等级意见分布、各处理状态分布、负责人待处理条款数（名下存在 open 意见的条款数，按条款去重）、Top 5 风险标签、逾期条款清单（已分配且截止日期已过、仍有 open 意见的条款，按条款聚合，含 open 意见数与最高风险等级）、高/严重风险条款的最新意见与处理轨迹摘要 |

看板统计口径：条款总量与废弃数量统计全部条款；风险标签、负责人待处理、逾期项与高风险条款清单均排除已废弃条款。

## 请求示例

```bash
# 1. 创建文档
curl -X POST http://127.0.0.1:18103/documents \
  -H 'Content-Type: application/json' \
  -d '{"title":"供应商合同模板","source_department":"采购部","version":"v1.0"}'

# 2. 更新文档状态
curl -X PATCH http://127.0.0.1:18103/documents/1/status \
  -H 'Content-Type: application/json' -d '{"status":"in_review"}'

# 3. 批量新增条款
curl -X POST http://127.0.0.1:18103/documents/1/clauses \
  -H 'Content-Type: application/json' -d '{"clauses":[
    {"sequence":1,"content":"付款应在验收后合理期限内完成。","clause_type":"payment"},
    {"sequence":2,"content":"违约方承担相应责任。","clause_type":"liability","importance":"high"}
  ]}'

# 4. 添加审阅意见
curl -X POST http://127.0.0.1:18103/clauses/1/comments \
  -H 'Content-Type: application/json' \
  -d '{"reviewer":"张三","content":"付款期限表述模糊","risk_level":"high"}'

# 5. 绑定风险标签
curl -X POST http://127.0.0.1:18103/clauses/1/tags \
  -H 'Content-Type: application/json' -d '{"tag":"missing_deadline"}'

# 6. 变更意见处理状态
curl -X PATCH http://127.0.0.1:18103/comments/1/status \
  -H 'Content-Type: application/json' \
  -d '{"handler":"李四","action":"accept","note":"确认存在风险"}'

# 7. 查看处理历史
curl http://127.0.0.1:18103/comments/1/history

# 8. 查看文档全部条款及最新意见
curl http://127.0.0.1:18103/documents/1/clauses

# 9. 按风险等级查询未处理意见
curl 'http://127.0.0.1:18103/comments/open?risk_level=high'

# 10. 按标签统计风险分布
curl http://127.0.0.1:18103/tags/distribution

# 11. 废弃条款
curl -X PATCH http://127.0.0.1:18103/clauses/2/deprecate

# 12. 维护文档审阅计划
curl -X PUT http://127.0.0.1:18103/documents/1/plan \
  -H 'Content-Type: application/json' \
  -d '{"owner":"法务负责人","target_date":"2026-09-01","note":"三季度完成初审"}'

# 13. 分配条款负责人与优先级
curl -X PUT http://127.0.0.1:18103/clauses/1/assignment \
  -H 'Content-Type: application/json' \
  -d '{"assignee":"张三","priority":"urgent","due_date":"2026-08-15"}'

# 14. 记录阶段性审阅结论
curl -X POST http://127.0.0.1:18103/documents/1/conclusions \
  -H 'Content-Type: application/json' \
  -d '{"stage":"初审","author":"王五","content":"付款条款风险集中，需业务确认。"}'

# 15. 查看文档风险推进看板
curl http://127.0.0.1:18103/documents/1/dashboard
```

所有响应中的时间字段统一为 ISO 8601 字符串，例如 `"created_at": "2026-08-01T09:30:00.123456"`。

## 风险状态流转规则

风险等级（创建意见时指定，不可变更）：`low`、`medium`、`high`、`critical`，其他取值返回 422。

处理状态流转由处理动作驱动，每次变更写入一条处理记录（处理人、动作、说明、时间）：

| 当前状态 | 允许动作 | 目标状态 |
|---|---|---|
| `open` | `accept` | `accepted` |
| `open` | `reject` | `rejected` |
| `open` | `resolve` | `resolved` |
| `accepted` | `resolve` | `resolved` |
| `accepted` | `reopen` | `open` |
| `rejected` | `resolve` | `resolved` |
| `rejected` | `reopen` | `open` |
| `resolved` | `reopen` | `open` |

不在上表中的流转返回 422，例如 `accepted` 直接 `reject`。

## 验证步骤

1. `pytest tests/ -q`：10 个接口级测试覆盖健康检查、文档创建与状态更新、批量条款与序号冲突、废弃约束、意见全生命周期与非法流转、最新意见聚合、按风险等级过滤、标签分布统计。
2. 启动服务后访问 `http://127.0.0.1:18103/health`，确认返回 `database: connected`。
3. 按上文“请求示例”顺序执行 curl，逐步核对响应字段与状态码。
4. 打开 `http://127.0.0.1:18103/docs` 在 Swagger UI 中交互验证每个接口。
