# 墨跷印坊·压印踏板节奏复核

按纸张工况拟合踏板间隔的连续概率密度，查找需台架复核的过短或过长节拍。

## 业务背景

墨跷印坊小批活字组，4 人，为课程制备凸版练习纸，由踏板动作推动压印。

压印员对照秒表在纸面记录每次踩踏。师傅按统一秒数筛出可疑节拍后，拆开连杆观察磨损。

- 换厚纸会改变正常节拍分布，所有纸种用同一秒数容易误判。
- 间隔实际右偏，均值加减相同秒数不能保持两侧稀有度一致。
- 靠师傅选出的基准缺少独立复查窗口，容易高估密度边界的可靠性。

- 上游输入为计时器输出各压机、纸厚档及两次踩踏间的秒数，登记安稳基准、独立复验与待查记录。
- 下游交付为台架师傅获得短拍和长拍的复测队列，分别检查回程与踏板阻力，复测后交还排产。

## 算法与数据口径

**按工况固定零下界的 Gamma 极大似然密度拟合**

每个压机与纸厚档组合独立在至少 30 条基准间隔上估计 Gamma 形状 a 和尺度 θ，位置固定为 0。用至少 12 条独立复验数据计算 KS 距离及所选尾界外占比。尾概率 α 对应 PPF(α) 与 PPF(1−α)，待查间隔的累计概率和生存概率分别用于短拍与长拍判定。使用 PDF 输出单位秒的概率密度。

种子文件名为 `墨跷_活字踏板计时_2026-11-25.csv`。CSV 按下表顺序提供字段，最多 5,000 行。样本编号在同一数据版本内唯一。服务用规范化行内容的 SHA-256 对导入去重并保留实际计算所用的输入版本。

| 列 | 用途 | 类型 | 范围或选项 |
|---|---|---|---|
| `sample_id` | 踩踏记录号 | text | 见业务口径 |
| `press` | 压机编号 | text | 见业务口径 |
| `stock` | 纸厚档 | text | `120g`、`260g` |
| `split` | 试验分组 | text | `基准`、`复验`、`待查` |
| `interval_s` | 脚踏间隔（秒） | number | 0.05 至 60 |

计算参数为 **单侧尾概率**，取值 0.01 至 0.2，默认 0.05。在 `POST /api/runs` 的 JSON 中使用 `parameter` 字段传入。

## 一次当班交接

1. 07:55 导入墨跷_活字踏板计时_2026-11-25.csv。
2. 08:00 每个工况检查 64 条基准、24 条独立复验和 4 条待查间隔。
3. 08:05 在两种纸厚档分别拟合 Gamma 分布，设置单侧尾概率 0.05。
4. 08:10 查验留出 KS 距离以及区间外占比。
5. 08:15 MQ-A-P01 的 0.48 秒提示回程复核，MQ-A-P03 的 6.4 秒提示阻力复核。
6. 08:20 打开每台压机的复核计划并签发当班处理样本。
7. 08:35 师傅将脚踏复测结果交给活字排产员。

## 快速启动

在本项目根目录执行。复制示例环境前先检查是否已有 `.env`。示例中的连接口令供本机演示，部署时为每个项目设置独立的 JWT 密钥和数据库口令。

```sh
test -e .env || cp .env.example .env
docker compose config --quiet
docker compose up -d --build --wait
docker compose exec -T backend python -m scripts.seed_demo
curl -fsS http://127.0.0.1:19458/healthz
```

API 使用 `http://127.0.0.1:19458`，接口定义为 `/openapi.json`。数据库端口为 `127.0.0.1:17958`。Nginx 网关、FastAPI、Python worker、PostgreSQL 16 和 Redis 组成完整服务。数据库、队列缓存和 CSV 文件使用各自的命名卷。

| 演示账号 | 权限 |
|---|---|
| `analyst@demo.local` | 读取，导入 CSV，提交计算 |
| `reviewer@demo.local` | 读取，签发或暂缓交接 |
| `viewer@demo.local` | 只读，下载结果和已签发的交接单 |

演示账号共用密码 `Yangfan-demo-2026`。关闭自动初始化可设 `SEED_DEMO=false`，也可以执行上述 seed 命令手动初始化。已有数据和账号保留原有内容。

## API 流程

| 操作 | 接口 | 要点 |
|---|---|---|
| 获取 JWT | `POST /api/auth/login` | JSON 包含 `email` 和 `password`。后续请求传 `Authorization: Bearer <token>` |
| 查看数据 | `GET /api/datasets` | 返回数据版本与校验和。附加 `/{dataset_id}/csv` 下载有效 CSV 样板 |
| 导入数据 | `POST /api/datasets` | JSON 包含 `name` 与完整 CSV 字符串 `csv` |
| 创建计算 | `POST /api/runs` | JSON 包含 `dataset_id`、`label`、`parameter`，返回计算 ID |
| 取结果 | `GET /api/runs/{run_id}` | 等待 `succeeded` 或 `failed`，完成后附加 `/csv` 下载结果 |
| 查业务交接建议 | `GET /api/domain/bench-checks/{run_id}` | 返回项目专用的工位、样本或处置摘要 |
| 签审 | `POST /api/runs/{run_id}/review` | JSON 包含 `decision`、`samples`、`note` |
| 下载交接单 | `GET /api/runs/{run_id}/handoff.csv` | 签发后可下载，包含选中样本与交接记录 |
| 查审计 | `GET /api/audit` | 最近 100 条业务变更 |

可用 Python 标准库解析登录返回的 JWT：

```sh
API=http://127.0.0.1:19458
TOKEN=$(curl -fsS "$API/api/auth/login" -H 'Content-Type: application/json' \
  -d '{"email":"analyst@demo.local","password":"Yangfan-demo-2026"}' \
  | python3 -c 'import json,sys; print(json.load(sys.stdin)["token"])')
curl -fsS "$API/api/datasets" -H "Authorization: Bearer $TOKEN"
```

## 开发与运行

- `backend/src/business` 实现本项目的输入、算法和业务交接，主要模块为 `algorithm.py`, `bench.py`, `demo.py`, `density.py`, `holdout.py`, `profile.py`, `routes.py`, `samples.py`。
- `backend/src/routes`、`controllers`、`services` 处理 HTTP、数据版本、异步执行、签审、导出和审计。
- `backend/src/models`、`schemas` 定义持久化和接口数据。角色 `analyst/reviewer/viewer`、任务状态 `queued/running/succeeded/failed`、决定 `approve/hold` 定义在 `backend/src/constants/workflow.py`，被路由、worker、请求模型和数据模型使用。
- `backend/migrations/bootstrap.py` 初始化数据库表。修改代码后可执行 `docker compose up -d --build --wait` 重新装载。
- 本地开发可以先用 Compose 单独启动 `db` 和 `redis`，再在 `backend` 中按 `requirements.txt` 安装 Python 3.11 依赖。通过 `DATABASE_URL`、`REDIS_URL`、`JWT_SECRET`、`JWT_ISSUER` 和可写的 `ARTIFACTS_DIR` 配置进程，运行 `uvicorn src.main:app --port 8000` 与 `python -m src.worker`。开发机的 Redis 可使用本地实例或为容器配置临时回环端口。
- `docker compose down` 停止本项目服务并保留数据卷。需要清空模拟数据时手动执行 `docker compose down -v --remove-orphans`。
- 业务示例均为模拟数据。模型输出供交接与现场复核。项目授权沿用工作区及交付方约定。

[验收记录](../../test-artifacts/yangfan-19-treadle-tempo/TESTING.md)
