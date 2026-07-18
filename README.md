# TrainSeek 火车路线查询网站

更新时间：2026-07-15

TrainSeek 是一个基于 Flask、PostgreSQL、React、Vite 和 CSS 的火车路线查询网站。网站支持直达与同站换乘路线、同车别名、完整运行路线图、12306 实时余票与票价、登录系统和登录后的 AI 自然语言二级筛选。

## 源码目录

```text
D:\my_agent\train_route_web\02_网页开发_agent\website_source\
```

## 本地运行

```powershell
Set-Location D:\my_agent\train_route_web\02_网页开发_agent\website_source
npm --prefix frontend install
npm --prefix frontend run build
python app.py
```

默认地址：

```text
http://127.0.0.1:5056
```

## 运行依赖

```powershell
python -m pip install -r requirements.txt
```

主要后端依赖：Flask、Gunicorn、psycopg2-binary、Requests。前端依赖在 `frontend/package.json` 中维护。

## 核心文件

```text
app.py                    Flask 应用、认证、路线算法和 API
ai_assistant.py           DeepSeek 接入和确定性 AI 筛选规则
db_index_maintenance.py   每日车次表和车站表索引维护
ticket_service.py         12306 实时余票、票价和可售车次适配器
wsgi.py                   线上 WSGI 入口
frontend/src/             React 页面、组件和入口
frontend/vite.config.js   React 构建配置
templates/react_app.html  Flask 注入 React 启动数据的页面容器
templates/_*.html         结果列表和路线详情的局部响应模板
static/react/             Vite 生成的 React 浏览器资源
static/styles.css         全站样式
static/trainseek.js       与现有 DOM 协议兼容的查询交互和局部刷新
```

## 数据库

网站使用三个相互独立的 PostgreSQL 数据库：

```text
train_station_base.stations_55
train_schedule.trains_YYYYMMDD
train_schedule.train_stops_YYYYMMDD
trainseek_manage.users
```

- `train_station_base`：车站名称、城市和拼音目录。
- `train_schedule`：每日车次、同车分组和完整停靠时刻。
- `trainseek_manage`：用户、管理员和登录状态，禁止放入程序部署包。

本地 PostgreSQL 服务和三个数据库已存在时，可直接从 `data_base` 导入今天及未来日期：

```powershell
python scripts\bootstrap_database.py --replace
```

脚本会从 12306 官方车站目录建立 `stations_55`，流式导入配对的 `trains_YYYYMMDD.csv` 与
`train_stops_YYYYMMDD.csv`，创建查询索引并初始化 `trainseek_manage.users`。需要导入历史日期时增加
`--all-dates`。

路线中转目前只支持同一车站内换乘，不生成同城跨站换乘。

## 页面

```text
GET /             一级查询首页
GET /results      二级查询结果页
GET /login        登录页
GET /register     注册页
GET /admin/users  管理员用户页
```

结果页采用局部刷新：日期、筛选或出发地/目的地交换后只更新路线结果区域。后端每次先提供 40 组候选路线骨架，浏览器分批核验实时余票，只释放全程每段均有票的路线；首屏显示 10 条，后台准备下一批 10 条，用户点击“展开更多”后追加。路线完整停靠明细在用户点击“详情”后才加载。

## API

```text
GET  /api/dates
GET  /api/stations?q=南京
GET  /api/search
GET  /api/search_fragment
GET  /api/search_more
POST /api/route_detail
POST /api/tickets
POST /api/assistant
```

`/api/search` 主要参数：

```text
start, end, date, earliest
max_transfers, min_transfer, max_transfer, max_total_hours
start_station_filter, end_station_filter
limit, offset, ai_prompt
```

## 路线与同车分组

后端使用 `same_train_group_key`、`same_train_primary_code`、`same_train_group_size` 和 `same_train_match_rule` 识别同一实际列车，页面继续展示 `G1202/G1203` 形式的同车别名。

同一列车组合、相同实际起终点和时刻，但换乘站不同的方案会合并为一组路线；精确上下车站与等待时间保留在详情中的购票方案列表。

票务查询不能直接使用字典序主号。后端通过 `train_no`、出行日期和实际上下车站匹配 12306 返回结果，并使用其 `station_train_code` 作为实际可售车次号。

## 实时余票与票价

- 路线搜索先完成，不等待外部票务请求。
- 候选路线卡片在实时票务核验完成前保持隐藏，无票、部分无票、候补、未开售和票务未知路线不会进入结果列表。
- 接口允许每批最多 10 个精确乘车方案、20 个乘车区间；浏览器按复杂度自适应组批，实际每批最多 10 个方案且不超过 8 个乘车区间。
- 首批凑满 10 条全程有票路线后显示；等待超过 5 秒时先显示已经确认可购的路线，并在后台继续准备下一批。
- 直达和中转均按每段实际日期、上车站、下车站查询。
- 同一列车组合存在多个换乘方案时，只要至少一个方案全程有票就显示一张卡片；卡片价格取全部可购方案中的最低价。
- 卡片右侧显示最低总价和全程状态，底部按最低价方案显示实际可售车次、推荐席别和余票；详情按价格从低到高展示同组全部可购方案、路线、换乘等待、席别、票价和余票。
- 购买模式会先判断整条方案是否每段有票，只为全程有票的方案继续查询价格，减少无效票价请求。
- 同一 Python 进程内的并发用户查询相同日期、区间或票价时，通过 singleflight 共享同一个正在执行的外部请求；完成后立即释放，不缓存余票结果。
- 余票与票价不进入业务缓存，只复用 HTTP 连接和 12306 基础会话 Cookie。
- 外部票务服务故障时结果区明确提示“实时余票服务暂不可用”，时刻表搜索接口仍保持独立可用。
- 单个浏览器票务批次超过 20 秒会终止等待并提示重新查询，避免页面无限加载。
- `/api/tickets` 使用 `Cache-Control: no-store`，并限制为每客户端每分钟 30 个批次。

票务数据来自中国铁路 12306 查询结果，仅用于信息展示，最终余票、票价和可购状态以用户提交订单时的 12306 结果为准。TrainSeek 当前不代售车票。

## AI 助手

未登录用户可以普通查询，登录后可以使用 AI 助手。AI 只把自然语言转换为结构化规则，Python 后端负责真实筛选。

筛选界面是一级硬条件，AI 只能进一步缩小结果，不能放宽表单条件。票价和余票虽已按可见路线实时展示，但不会进入 AI 路线筛选，避免用不同查询时刻的数据误删方案。

## 性能设计

- PostgreSQL 复合索引加速每日车次表查询。
- 网站只读查询复用数据库连接，不缓存票价或余票数据。
- 首屏异步加载路线，页面结构不随筛选重复刷新。
- 路线卡片每次追加 10 条可购结果，详情按需加载。
- 票务使用 10 个精确方案的批次串行核验，并只预取下一页；后端访问 12306 的实际并发仍由 `TICKET_PROVIDER_MAX_CONCURRENCY` 控制，默认 4。
- `Server-Timing` 响应头提供后端分阶段耗时。
- `search_id` 只保存本次已计算的候选路线骨架，供短时间内继续寻找可购路线使用，不包含余票或票价。

导入新日期车次表后运行：

```powershell
python db_index_maintenance.py --date 20260724
```

或维护今天及未来所有日期：

```powershell
python db_index_maintenance.py
```

## 环境变量

只允许通过服务器环境或 `.env` 提供真实配置。程序包只能携带 `.env.example`。

```text
PGHOST, PGPORT, PGUSER, PGPASSWORD
TRAIN55_BASE_DB_NAME, TRAIN55_SCHEDULE_DB_NAME
TRAINSEEK_MANAGE_DB_NAME
TRAINSEEK_ADMIN_USERNAME, TRAINSEEK_ADMIN_PASSWORD
DEEPSEEK_API_KEY, DEEPSEEK_MODEL, DEEPSEEK_API_URL
SECRET_KEY, PORT
TRAINSEEK_DB_POOL_MAX
TRAINSEEK_TRUSTED_PROXY_IPS
TICKET_PROVIDER_BASE_URL, TICKET_PROVIDER_TIMEOUT_SECONDS
TICKET_PROVIDER_MAX_CONCURRENCY, TICKET_PROVIDER_SALE_HORIZON_DAYS
TICKET_RATE_LIMIT_PER_MINUTE
```

`TRAINSEEK_DB_POOL_MAX` 默认是 8，只控制可复用数据库连接数量，不保存业务数据。

## 最低检查

```powershell
python -m py_compile app.py ai_assistant.py wsgi.py db_index_maintenance.py ticket_service.py
node --check static\trainseek.js
npm --prefix frontend test
npm --prefix frontend run build
```

还应检查：`/`、`/results`、`/api/dates`、`/api/stations`、一个已知路线查询、日期切换、加载更多、路线详情、`/api/tickets` 直达/中转/跨日结果和票务故障降级。
