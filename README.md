# 墨跷印坊·压印踏板节奏复核

换电池后计时器走时会偏：先按每台计时器的电池周期，用同一段计时器与秒表读数估计走时比例和误差、校正基准，再按纸张工况拟合踏板间隔的连续概率密度，查找需台架复核的过短或过长节拍。

## 业务背景

墨跷印坊小批活字组，4 人，为课程制备凸版练习纸，由踏板动作推动压印。

压印员对照秒表在纸面记录每次踩踏。师傅按统一秒数筛出可疑节拍后，拆开连杆观察磨损。

- 换厚纸会改变正常节拍分布，所有纸种用同一秒数容易误判。
- 间隔实际右偏，均值加减相同秒数不能保持两侧稀有度一致。
- 靠师傅选出的基准缺少独立复查窗口，容易高估密度边界的可靠性。
- 换电池后计时器走时比例漂移，未校正的间隔会整体偏移，尾部判定失真。

- 上游输入为计时器输出各压机、电池周期、纸厚档及两次踩踏间的秒数，并登记同一段计时/秒表对照、安稳基准、独立复验与待查记录。
- 下游交付为台架师傅获得短拍和长拍的复测队列，分别检查回程与踏板阻力；缺对照无法校正的节拍以待校状态单独列出，复测后交还排产。

## 算法与数据口径

**按电池周期线性校正走时后，按工况固定零下界的 Gamma 极大似然密度拟合**

每个压机的每个电池周期，用同一段计时读数与秒表读数的配对（至少 2 对）估计走时比例 r=计时器/秒表（配对比值的均值）及比例标准误差。该周期内所有间隔按 校正值=计时值/r 还原为秒表口径，并按 计时值/(r±se) 给出校正区间。缺对照或对照不足的周期不产出校正：其基准/复验不参与拟合（校正后基准仍须至少 30 条、复验至少 12 条），其待查节拍直接标记待校。

每个压机与纸厚档组合独立在校正后的基准间隔上估计 Gamma 形状 a 和尺度 θ，位置固定为 0。用独立复验数据计算 KS 距离及所选尾界外占比。尾概率 α 对应 PPF(α) 与 PPF(1−α)。待查间隔的校正区间整体低于短拍界才判短拍、整体高于长拍界才判长拍；点值出界但区间跨过尾界的证据不足，同样标记待校。使用 PDF 输出单位秒的概率密度。

种子文件名为 `墨跷_活字踏板计时_2026-11-25.csv`。CSV 按下表顺序提供字段，最多 5,000 行。样本编号在同一数据版本内唯一。服务用规范化行内容的 SHA-256 对导入去重并保留实际计算所用的输入版本。

| 列 | 用途 | 类型 | 范围或选项 |
|---|---|---|---|
| `sample_id` | 踩踏记录号 | text | 见业务口径 |
| `press` | 压机编号 | text | 见业务口径 |
| `battery_cycle` | 电池周期号 | text | 换电池即新周期 |
| `stock` | 纸厚档 | text | `120g`、`260g`；对照记录留空 |
| `split` | 试验分组 | text | `对照`、`基准`、`复验`、`待查` |
| `interval_s` | 计时器间隔（秒） | number | 0.05 至 60 |
| `stopwatch_s` | 同段秒表读数（秒） | number | 0.05 至 60；仅对照记录填写 |

计算参数为 **单侧尾概率**，取值 0.01 至 0.2，默认 0.05。在 `POST /api/runs` 的 JSON 中使用 `parameter` 字段传入，在 `POST /api/editions/ingest` 中使用同名可选字段。

## 复核清单版本与晚到对照

补录（含晚到的秒表对照）通过 `POST /api/editions/ingest` 提交，服务在事务内串行化并发补录，按样本编号去重后全部并入累计记录：

1. 由本次新到记录的（压机, 电池周期）定位受影响工况，晚到对照只重算含该周期节拍的工况，其余工况沿用上一版片段。
2. 每个受影响工况是一个后台作业，带租约与超时回收；全部作业成功后草稿才发布，并原子切换当前版本指针。
3. 受影响工况算齐前，`GET /api/editions/current` 继续返回上一版清单，同时在 `draft` 字段暴露草稿进度；算齐后整体换版。作业连续失败的草稿标记 `failed`，当前版本指针保持不动。
4. 已发布版本不可变；补录产生新草稿版本，未发布的旧草稿被标记 `superseded`。

## 一次当班交接

1. 07:55 导入墨跷_活字踏板计时_2026-11-25.csv，含各压机两个电池周期的秒表对照。
2. 08:00 每个工况检查 64 条基准、24 条独立复验和 4 条待查间隔，并核对每个电池周期至少 2 对计时/秒表对照。
3. 08:05 按电池周期校正走时比例，在两种纸厚档分别拟合 Gamma 分布，设置单侧尾概率 0.05。
4. 08:10 查验留出 KS 距离以及区间外占比；缺对照周期的待查节拍进入待校列表。
5. 08:15 MQ-A-P01 的 0.48 秒提示回程复核，MQ-B-P03 的 8.9 秒提示阻力复核；MQ-A-P03/P04 缺对照待校。
6. 08:20 打开每台压机的复核计划并签发当班处理样本；晚到对照只重算对应周期涉及的工况，算齐前继续沿用上一版清单。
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
| 补录并生成清单版本 | `POST /api/editions/ingest` | JSON 包含完整 CSV 字符串 `csv` 与可选 `parameter`；去重并入，后台逐工况重算 |
| 查当前复核清单 | `GET /api/editions/current` | 当前发布版本、校正状态与草稿进度；附加 `/worklist` 取台架队列与待校列表 |
| 查版本历史 | `GET /api/editions` | 全部草稿、已发布、失败与被取代版本 |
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
