# CS2 赛事订阅与提醒系统（CS2 Reminder）

基于 **FastAPI + SQLAlchemy 2.0 + MySQL 8.0 + Redis 7 + APScheduler** 构建的后端求职实战项目。用户可以注册登录、管理并订阅喜欢的 CS2 战队，系统后台定时同步赛程、扫描即将开赛的比赛，通过 **Redis 分布式锁 + MySQL 唯一约束** 双保险在开赛前自动发送邮件提醒（支持控制台模拟与真实 SMTP 双模式），并对热点读接口接入 **Redis Cache-Aside 缓存** 与 **Locust 压测复盘**。内置零构建依赖的 CS2 暗黑战术风 Web 控制台与 Swagger 交互式文档。

---

## 一、核心功能

- **用户与认证**：注册、登录（支持用户名或邮箱）、查看当前用户信息，采用 `bcrypt` 随机加盐哈希 + `PyJWT` 无状态鉴权。
- **战队管理（CRUD）**：新增、分页列表、关键词模糊搜索、详情查询、局部更新（`PATCH`）与删除。
- **战队订阅**：一键订阅/取消订阅战队，聚合查询“我订阅战队的即将开赛赛程”。
- **赛程幂等同步**：服务层解耦外部数据源（当前内置模拟数据，支持无缝切换真实 API），按 `external_id` 实现 Upsert 去重更新。
- **Redis 热点缓存**：为 `GET /matches`、`GET /teams` 接入 Cache-Aside 旁路缓存、O(1) 命名空间版本号失效、随机抖动 TTL 与异常降级。
- **定时调度与双保险防重提醒**：通过 APScheduler 定期同步赛程并扫描未来窗口内（默认 30 分钟）的未开赛比赛，经由 Redis 分布式锁 + 数据库联合唯一约束双保险防重后，自动转换北京时间（UTC+8）发送邮件（支持 `console` / `smtp` 双模式）。
- **Web 控制台**：FastAPI 直接托管原生 HTML/CSS/JS 前端界面，顶部实时展示 MySQL、Redis 与调度器状态，无需 Node 构建，随容器一键启动。

---

## 二、系统架构

```mermaid
flowchart LR
    Client["浏览器 Web 控制台 / Swagger UI"] --> API["FastAPI 应用 (Routers + JWT Auth + Static UI)"]
    API --> Services["业务服务层 (match_sync / reminder_service / email_sender)"]
    Scheduler["APScheduler 后台调度器 (lifespan 管理)"] --> Services
    API --> Redis[("Redis 7 (Cache-Aside + 分布式锁)")]
    Services --> Redis
    Scheduler --> Redis
    Services --> MySQL[("MySQL 8.0 (5 张核心表)")]
    Services --> Mail["SMTP 邮件服务器 / Console 模拟输出"]
```

---

## 三、技术栈与选型理由

| 技术 | 版本 / 选型 | 选型理由 |
| --- | --- | --- |
| **Python** | 3.13 | 现代类型标注支持完善，开发效率高 |
| **Web 框架** | FastAPI + Uvicorn | 性能优秀、原生支持 Pydantic 校验与 OpenAPI/Swagger 文档、依赖注入清晰 |
| **ORM / 驱动** | SQLAlchemy 2.0 + PyMySQL | 采用现代 `Mapped` / `mapped_column` 类型映射，支持连接池与 `pool_pre_ping` 探活 |
| **数据库** | MySQL 8.0 (`utf8mb4`) | 主流关系型数据库，利用联合索引与唯一约束保障查询性能和最终强一致 |
| **缓存 / 锁** | Redis 7 + redis-py | 承担热点读缓存、O(1) 版本号失效及 `SET NX EX` + Lua 原子分布式锁 |
| **安全认证** | bcrypt + PyJWT | 替代已停止维护的老库；bcrypt 随机加盐防彩虹表，JWT 无状态易扩展 |
| **定时调度** | APScheduler 3.x | 相比 `while True + sleep` 支持防重入 (`max_instances=1`)、异常隔离与优雅启停 |
| **测试与压测** | unittest + Locust | 自动化验证分布式锁边界条件，并进行 Redis 开关 A/B 对照压测 |
| **部署** | Docker + Docker Compose | 一键编排 API、MySQL 8.0 与 Redis 7，配置健康检查与首次启动自动建表 |
| **前端** | 原生 HTML / CSS / JS | 定位后端项目、前端从简，零构建成本，直接打进单一 Python 镜像 |

---

## 四、数据库设计与索引亮点

完整建表脚本见 [sql/schema.sql](sql/schema.sql)，全局约定**时间字段统一存储 UTC 时间**，展示与发信时再按用户时区（北京时间 `UTC+8`）转换，避免跨时区与夏令时问题。

| 表名 | 职责 | 关键约束 / 索引 |
| --- | --- | --- |
| `users` | 用户账号与启用状态 | `uk_users_email`、`uk_users_username` 唯一约束防止并发重复注册 |
| `teams` | CS2 战队信息 | `uk_teams_name`、`uk_teams_external_id` 支持抓取去重匹配 |
| `subscriptions` | 用户与战队多对多中间表 | `uk_user_team (user_id, team_id)` 防重复订阅；单独建 `idx_team_id` 避免按战队反查订阅人时因联合索引最左前缀原则失效 |
| `matches` | 赛事赛程表 | `uk_matches_external_id` 防重复抓取；`idx_status_start_time (status, start_time)` 复合索引加速定时任务扫描窗口内未开赛比赛 |
| `reminder_logs` | 开赛提醒发送日志 | `uk_user_match_window (user_id, match_id, remind_before_minutes)` 联合唯一约束在数据库层面兜底幂等防重 |

---

## 五、核心工程与安全亮点

1. **认证安全、权限控制与防越权**
   - 密码使用 `bcrypt` 随机加盐存储（按 UTF-8 字节限制 ≤ 72 字节防报错），`UserOut` 响应模型彻底隔离 `password_hash`；
   - 登录失败统一返回 `401` + `"用户名或密码错误"`，并在账号不存在时仍执行一次 dummy bcrypt 校验消除计时侧信道枚举；
   - 登录与注册接口接入基于 Redis Lua（及内存降级）的 IP / 账号双维度频控（超限返回 `429` + `Retry-After`）；
   - JWT 密钥启动时强制校验强度（≥ 32 字节且拒绝默认占位串），载荷仅写入 `sub`、`iat`、`exp`，邮箱统一小写归一化；
   - 订阅与提醒记录接口严禁前端传入 `user_id`，统一从 `Depends(get_current_user)` 解析当前登录用户，杜绝水平越权；
   - 战队增删改、赛程同步、提醒触发 5 个写/触发接口统一由 `ADMIN_EMAILS` 管理员白名单保护（非管理员返回 `403`），提醒窗口只读服务端配置；
   - 附加安全响应头（`X-Content-Type-Options`、`X-Frame-Options`、`Referrer-Policy`、`Content-Security-Policy`）、请求体大小限制（默认 1MB）、SMTP TLS 证书强校验、日志邮箱脱敏、健康检查报错脱敏、以及 `Dockerfile` 非 root 用户与 Docker Compose 最小权限数据库/Redis 密码。
2. **查询与事务可靠性**
   - 使用 `joinedload` 预加载战队关联，消除列表接口的 **N+1 查询**；
   - 所有列表查询强制分页 (`skip` / `limit`) 并校验参数范围；
   - 写操作捕获 `IntegrityError` 后显式 `db.rollback()` 并返回语义清晰的 `409 Conflict`；
   - 数据库引擎启用 `pool_pre_ping=True`，防止 MySQL 空闲断连引发报错。
3. **双保险防重复提醒与幂等同步**
   - 赛程同步按 `external_id` 执行 Upsert（新增/更新），多次调用结果一致；
   - 提醒扫描对同时订阅对阵双方的用户执行 `DISTINCT` 去重，确保同一场比赛只发一封邮件；
   - **第一层（入口挡并发）**：使用 **Redis 分布式锁**（单条原子命令 `SET key token NX EX ttl` 加锁，配合 **Lua 脚本**校验 token 相等后再 `DEL`，防误删他人锁），防止多实例或手动触发同时重复扫描；
   - **第二层（最终强一致兜底）**：**先占坑、再发信**——先向 `reminder_logs` 插入 `pending` 记录抢占 `uk_user_match_window` 唯一名额，发送成功更新为 `sent`，异常时记录 `error_message` 并标为 `failed`，单条失败不中断其他用户发送。即使 Redis 故障降级放行，仍能保证绝不重复发信。
4. **生命周期与多实例友好**
   - 使用 FastAPI `lifespan` 管理 APScheduler 启动与优雅停止；
   - 定时任务独立开关 `SessionLocal()` 防止连接泄露，配置 `max_instances=1` 与 `coalesce=True` 防重入叠跑；
   - 预留 `SCHEDULER_ENABLED` 环境变量开关，便于单元测试及多 Worker 部署时控制调度节点。
5. **Redis 缓存设计与优雅降级**
   - 对高频公共读接口 `GET /matches`、`GET /teams` 实施 **Cache-Aside** 旁路缓存，响应头携带 `X-Cache: HIT / MISS / BYPASS` 便于观测；
   - 写操作（赛程同步、战队增删改）通过 `INCR cache:ver:<namespace>` 实现 **O(1) 命名空间版本号失效**，避免使用会阻塞 Redis 单线程的 `KEYS *` 批量删键；
   - 写入缓存时叠加 `0 ~ ttl/4` 随机抖动 TTL，防止热点 Key 同时过期引发缓存雪崩；
   - 所有 Redis 操作配置 1 秒短超时并捕获异常，禁用或故障时自动降级回源 MySQL，保障主业务高可用。

---

## 六、快速启动

### 方式一：Docker Compose 一键部署（推荐）

确保已启动 Docker Desktop，在项目根目录执行：

```bash
docker compose up --build
```

启动完成后将同时拉起 **MySQL 8.0 + Redis 7 + FastAPI**（首次会自动执行 `sql/schema.sql` 建表）：

- **Web 控制台**：http://127.0.0.1:8000/
- **Swagger 接口文档**：http://127.0.0.1:8000/docs
- **容器 MySQL 映射端口**：`127.0.0.1:3307`（避开本机可能已占用的 `3306`）
- **容器 Redis 映射端口**：`127.0.0.1:6379`

停止服务（保留数据卷）：

```bash
docker compose down
```

### 方式二：本地开发启动

1. **创建虚拟环境并安装依赖**
   ```powershell
   python -m venv .venv
   .\.venv\Scripts\Activate.ps1
   pip install -r requirements.txt
   ```
2. **初始化配置与数据库**
   - 复制 `.env.example` 为 `.env`，修改其中的 `DATABASE_URL`（本机 MySQL 密码）、`REDIS_URL` 和 `JWT_SECRET_KEY`。
   - 在 MySQL 中创建数据库 `cs2_reminder`（`utf8mb4_unicode_ci`），执行 `sql/schema.sql`。
   - 本地若未安装 Redis，可将 `.env` 中 `REDIS_ENABLED=false`（系统会自动降级直查 MySQL）。
3. **启动服务**
   ```powershell
   uvicorn app.main:app --reload
   ```

### 切换真实 CS2 赛程数据源（PandaScore API，可选）

默认 `MATCH_DATA_SOURCE=mock` 使用模拟数据。在 https://app.pandascore.co/ 免费注册并获取 API Token 后，在 `.env` 中配置即可自动拉取全球真实 CS2 赛程与官方战队队标（支持 Upsert 去重，零额外依赖）：

```env
MATCH_DATA_SOURCE=pandascore
PANDASCORE_API_TOKEN=你的PandaScoreToken
PANDASCORE_PAGE_SIZE=50
```

### 切换真实邮件发送（可选）

默认 `EMAIL_MODE=console` 会在终端打印模拟邮件，方便零配置体验。如需发往真实邮箱，在 `.env` 中修改：

```env
EMAIL_MODE=smtp
SMTP_HOST=smtp.qq.com
SMTP_PORT=465
SMTP_USER=你的邮箱
SMTP_PASSWORD=邮箱SMTP授权码
SMTP_FROM=你的邮箱
```

---

## 七、API 接口一览

| 模块 | 方法 | 路径 | 需登录 | 说明 |
| --- | --- | --- | --- | --- |
| **系统** | `GET` | `/health` | 否 | 服务存活检查 |
| **系统** | `GET` | `/health/db` | 否 | MySQL 连通性检查 |
| **系统** | `GET` | `/health/redis` | 否 | Redis 启用与连通状态检查 |
| **系统** | `GET` | `/health/scheduler` | 否 | 定时调度器状态与下次执行时间 |
| **认证** | `POST` | `/auth/register` | 否 | 用户注册 |
| **认证** | `POST` | `/auth/login` | 否 | 登录获取 JWT Token（OAuth2 表单） |
| **认证** | `GET` | `/auth/me` | 是 | 获取当前登录用户信息 |
| **战队** | `POST` | `/teams` | 管理员 | 新增战队（失效 `teams` 缓存，禁换行与非法 URL） |
| **战队** | `GET` | `/teams` | 否 | 战队列表（支持搜索、分页与 Redis 缓存） |
| **战队** | `GET` | `/teams/{team_id}` | 否 | 单支战队详情 |
| **战队** | `PATCH` | `/teams/{team_id}` | 管理员 | 局部更新战队（失效 `teams`/`matches` 缓存） |
| **战队** | `DELETE` | `/teams/{team_id}` | 管理员 | 删除战队（失效 `teams` 缓存） |
| **订阅** | `POST` | `/subscriptions` | 是 | 订阅战队 |
| **订阅** | `GET` | `/subscriptions` | 是 | 查看我订阅的战队列表 |
| **订阅** | `DELETE` | `/subscriptions/{team_id}` | 是 | 取消订阅指定战队 |
| **赛程** | `POST` | `/matches/sync` | 管理员 | 手动触发赛程同步（Upsert + 失效缓存） |
| **赛程** | `GET` | `/matches` | 否 | 赛程列表（支持筛选、分页与 Redis 缓存） |
| **赛程** | `GET` | `/matches/mine` | 是 | 查看我订阅战队的赛程 |
| **赛程** | `GET` | `/matches/{match_id}` | 否 | 单场比赛详情 |
| **提醒** | `POST` | `/reminders/run` | 管理员 | 后台异步触发开赛提醒扫描（`202 Accepted` + 分布式锁） |
| **提醒** | `GET` | `/reminders/logs` | 是 | 查看我的提醒发送记录 |

---

## 八、单元测试与 Locust 压测结果

### 1. 单元测试

覆盖 Redis 分布式锁（互斥、释放重入、Lua 防误删、故障降级）以及安全加固（强密钥校验、管理员 RBAC、限流、恒定耗时校验、SMTP SSL、健康检查脱敏、异步触发、字节长度/URL 协议校验、安全响应头与请求体上限）共 **19 项**单元测试：

```powershell
python -m unittest discover -s tests -v
```

### 2. Locust A/B 对照压测

压测环境：本机 Docker Desktop（单进程 Uvicorn API 容器 + MySQL 8.0 + Redis 7），`50` 并发用户、`30s` 持续压测，混合读流量为 **70% `GET /matches?status=upcoming` + 30% `GET /teams`**：

```powershell
locust -f tests/locustfile.py --headless -u 50 -r 10 -t 30s --host http://127.0.0.1:8000
```

| 指标（Aggregated） | A 组：关闭 Redis (`REDIS_ENABLED=false`) | B 组：开启 Redis (`REDIS_ENABLED=true`) | 变化幅度 |
| --- | --- | --- | --- |
| 总请求数 | 11,298 | 11,568 | +2.4% |
| 失败率 | 0.00% | 0.00% | 零失败 |
| 吞吐量 (RPS/QPS) | 387.29 req/s | 396.38 req/s | +2.3% |
| 平均响应时间 (Avg) | 82 ms | 80 ms | -2.4% |
| P90 延迟 | 120 ms | 100 ms | **-16.7%** |
| P95 延迟 | 140 ms | 110 ms | **-21.4%** |
| P99 延迟 | 180 ms | 150 ms | **-16.7%** |

### 3. 性能瓶颈复盘（工程分析）

- **尾延迟显著收敛**：开启 Redis 缓存后，**P90 / P95 / P99 分别下降 16.7% / 21.4% / 16.7%**，有效消除了 MySQL 连接池排队与双表 `LEFT OUTER JOIN` 造成的长尾抖动，30 秒高并发下保持 **0.00% 失败率**。
- **为什么小表场景下 QPS 仅提升 2.3%？** 当前仅 4 条模拟赛程数据，MySQL InnoDB Buffer Pool 已将热页常驻内存，数据库查询本身很快；此时吞吐瓶颈主要落在**单进程 Uvicorn 的线程调度、Windows Docker Desktop 端口转发开销**，以及**命中缓存后 `json.loads` + Pydantic 二次校验序列化**的固定 CPU 成本上。
- **后续可落地的进一步优化**：① 命中缓存时直接返回原始 JSON 字节（`Response(content=raw, media_type="application/json")`，跳过二次反序列化与 Pydantic 校验）；② 生产环境部署多 Worker（`uvicorn --workers N` / Gunicorn）；③ 灌入万级赛程数据后复测缓存收益。

---

## 九、项目目录结构

```text
.
├── app/
│   ├── core/
│   │   ├── deps.py               # OAuth2 Bearer 提取与 get_current_user 依赖
│   │   ├── redis_client.py       # Redis 连接池、Cache-Aside、版本号失效与分布式锁
│   │   ├── scheduler.py          # APScheduler 后台调度器
│   │   └── security.py           # bcrypt 密码哈希与 PyJWT 签发/解析
│   ├── models/                   # SQLAlchemy 2.0 ORM 模型（5 张表）
│   │   ├── user.py
│   │   ├── team.py
│   │   ├── subscription.py
│   │   ├── match.py
│   │   └── reminder_log.py
│   ├── routers/                  # FastAPI 路由层
│   │   ├── auth.py
│   │   ├── teams.py
│   │   ├── subscription.py
│   │   ├── matches.py
│   │   └── reminders.py
│   ├── schemas/                  # Pydantic 入参校验与出参序列化模型
│   │   ├── user.py
│   │   ├── team.py
│   │   ├── subscription.py
│   │   ├── match.py
│   │   └── reminder.py
│   ├── services/                 # 核心业务逻辑层
│   │   ├── match_sync.py         # 赛程抓取（模拟）与 Upsert 同步
│   │   ├── email_sender.py       # Console / SMTP 双模式邮件发送
│   │   └── reminder_service.py   # 分布式锁、窗口扫描、订阅去重、占坑防重与状态回写
│   ├── static/                   # 内置 Web 控制台（零构建）
│   │   ├── index.html
│   │   ├── styles.css
│   │   └── app.js
│   ├── database.py               # SQLAlchemy 引擎、连接池与会话依赖
│   └── main.py                   # 应用入口、lifespan、路由与静态资源挂载
├── sql/
│   └── schema.sql                # MySQL 8.0 初始化建表脚本
├── tests/
│   ├── locustfile.py             # Locust A/B 对照压测脚本
│   └── test_distributed_lock.py  # Redis 分布式锁单元测试
├── .dockerignore
├── .env.example
├── .gitignore
├── docker-compose.yml
├── Dockerfile
├── README.md
└── requirements.txt
```

---

## 十、完成进度（Roadmap）

- [x] 数据库建模、联合索引与唯一约束防重
- [x] RESTful CRUD、bcrypt + JWT 认证与防越权
- [x] 赛程幂等 Upsert 同步、APScheduler 定时调度、双模式邮件提醒
- [x] Docker Compose 一键编排与 Web 控制台
- [x] **Redis 缓存**：缓存热点赛程与战队列表，O(1) 版本号主动失效、TTL 随机抖动与异常降级
- [x] **防重复提醒升级**：Redis 分布式锁（`SET NX EX` + Lua 原子安全解锁）+ 数据库唯一约束双保险
- [x] **性能压测**：使用 Locust 完成关闭/开启 Redis 缓存的 A/B 对照压测并输出瓶颈复盘报告
