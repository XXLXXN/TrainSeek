import os
import re
import time
import uuid
from collections import OrderedDict
from contextlib import contextmanager
from datetime import datetime, timedelta
from threading import Lock
from zoneinfo import ZoneInfo

import psycopg2
import psycopg2.extras
from psycopg2.pool import ThreadedConnectionPool
from flask import Flask, abort, jsonify, redirect, render_template, request, session, url_for
from werkzeug.security import check_password_hash, generate_password_hash
import click


def load_local_env():
    env_path = os.path.join(os.path.dirname(__file__), ".env")
    if not os.path.exists(env_path):
        return
    with open(env_path, "r", encoding="utf-8") as file:
        for line in file:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            os.environ.setdefault(key.lstrip("\ufeff").strip(), value.strip().strip('"').strip("'"))


load_local_env()

from ai_assistant import (  # noqa: E402
    ai_filter_plan_from_deepseek,
    apply_filter_plan,
    default_ai_filter_plan,
    has_today_departure_request,
)
from ticket_service import TicketProviderError, query_ticket_routes  # noqa: E402


APP_TITLE = "路线车次查询"
STATIONS_TABLE = "stations_55"

BASE_DB_CONFIG = {
    "dbname": os.getenv("TRAIN55_BASE_DB_NAME", "train_station_base"),
    "user": os.getenv("PGUSER", "postgres"),
    "password": os.getenv("PGPASSWORD") or os.getenv("DB_PASSWORD") or "",
    "host": os.getenv("PGHOST", "localhost"),
    "port": os.getenv("PGPORT", "5432"),
}

SCHEDULE_DB_CONFIG = {
    **BASE_DB_CONFIG,
    "dbname": os.getenv("TRAIN55_SCHEDULE_DB_NAME", "train_schedule"),
}

MANAGE_DB_NAME = os.getenv("TRAINSEEK_MANAGE_DB_NAME", "trainseek_manage")
MANAGE_DB_CONFIG = {
    **BASE_DB_CONFIG,
    "dbname": MANAGE_DB_NAME,
}
ADMIN_USERNAME = os.getenv("TRAINSEEK_ADMIN_USERNAME", "cxz04")
ADMIN_PASSWORD = os.getenv("TRAINSEEK_ADMIN_PASSWORD", "")

DEFAULT_MAX_TRANSFERS = 2
DEFAULT_MIN_TRANSFER_MINUTES = 20
DEFAULT_MAX_TRANSFER_MINUTES = 240
DEFAULT_LIMIT = 40
DEFAULT_BEAM_PER_STATION = 8
DEFAULT_MAX_STATES_PER_LAYER = 2500
DEFAULT_MAX_TOTAL_HOURS = 48
MAX_LIMIT = 3000
MAX_RAW_ROUTE_CAP = 3000
MIN_RAW_ROUTE_CAP = 300
SEARCH_CACHE_TTL_SECONDS = 300
SEARCH_CACHE_MAX_ENTRIES = 100

SEGMENT_CACHE = {}
STOP_DETAIL_CACHE = {}
SEARCH_RESULT_CACHE = OrderedDict()
TICKET_RATE_LIMIT_BUCKETS = {}
TICKET_RATE_LIMIT_LOCK = Lock()
TICKET_RATE_LIMIT_PER_MINUTE = max(
    1,
    min(600, int(os.getenv("TICKET_RATE_LIMIT_PER_MINUTE", "30"))),
)
TICKET_TRUSTED_PROXY_IPS = {
    item.strip()
    for item in os.getenv("TRAINSEEK_TRUSTED_PROXY_IPS", "127.0.0.1,::1").split(",")
    if item.strip()
}
SHANGHAI_TIMEZONE = ZoneInfo("Asia/Shanghai")

# PostgreSQL connection reuse module:
# Reuses idle read connections for the schedule and station databases so a route
# search does not pay the TCP/authentication setup cost on every request.
# It intentionally stores no timetable, ticket, price, or availability data.
DB_POOL_MAX_CONNECTIONS = max(2, int(os.getenv("TRAINSEEK_DB_POOL_MAX", "8")))
DB_CONNECTION_POOLS = {}
DB_POOL_INIT_LOCK = Lock()

app = Flask(__name__)
app.secret_key = os.getenv("SECRET_KEY") or os.getenv("FLASK_SECRET_KEY") or "trainseek-local-dev-secret"
app.config.update(
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
)

MANAGE_SCHEMA_READY = False


@app.template_filter("to_date_weekday")
def to_date_weekday(date_text):
    try:
        return datetime.strptime(str(date_text), "%Y-%m-%d").weekday()
    except (TypeError, ValueError):
        return 0


def connect_base_db():
    return psycopg2.connect(**BASE_DB_CONFIG)


def connect_schedule_db():
    return psycopg2.connect(**SCHEDULE_DB_CONFIG)


def get_db_connection_pool(pool_name, config):
    # Branch: create the pool only when its database is first used. Command-line
    # index maintenance keeps using direct one-off connections as before.
    pool = DB_CONNECTION_POOLS.get(pool_name)
    if pool is None:
        with DB_POOL_INIT_LOCK:
            pool = DB_CONNECTION_POOLS.get(pool_name)
            if pool is None:
                pool = ThreadedConnectionPool(1, DB_POOL_MAX_CONNECTIONS, **config)
                DB_CONNECTION_POOLS[pool_name] = pool
    return pool


@contextmanager
def pooled_read_db_connection(pool_name, config):
    # Branch: return each borrowed connection in a clean transaction state so
    # request state cannot leak to the next user.
    pool = get_db_connection_pool(pool_name, config)
    conn = pool.getconn()
    try:
        yield conn
    except Exception:
        try:
            conn.rollback()
        except psycopg2.Error:
            pass
        raise
    else:
        conn.rollback()
    finally:
        pool.putconn(conn, close=bool(conn.closed))


def schedule_read_connection():
    return pooled_read_db_connection("schedule", SCHEDULE_DB_CONFIG)


def base_read_connection():
    return pooled_read_db_connection("base", BASE_DB_CONFIG)


# 认证与管理库模块：
# 负责 trainseek_manage 数据库、users 表、登录 session、管理员用户管理。
# 主要分支：
# - 数据库不存在：自动创建 trainseek_manage。
# - users 表不存在：自动建表。
# - 配置了管理员密码：初始化或提升管理员账号。
# - session 用户失效/被禁用：自动清空登录状态。
def connect_postgres_db():
    config = {**BASE_DB_CONFIG, "dbname": "postgres"}
    return psycopg2.connect(**config)


def connect_manage_db():
    ensure_manage_schema()
    return psycopg2.connect(**MANAGE_DB_CONFIG)


def ensure_manage_database():
    conn = connect_postgres_db()
    try:
        conn.autocommit = True
        with conn.cursor() as cur:
            cur.execute("SELECT 1 FROM pg_database WHERE datname = %s", (MANAGE_DB_NAME,))
            # 分支：管理库不存在时，首次启动自动创建。
            if not cur.fetchone():
                cur.execute(f"CREATE DATABASE {safe_identifier(MANAGE_DB_NAME)}")
    finally:
        conn.close()


def ensure_manage_schema():
    global MANAGE_SCHEMA_READY
    # 分支：进程内已初始化过，避免每次请求重复检查建表。
    if MANAGE_SCHEMA_READY:
        return
    ensure_manage_database()
    with psycopg2.connect(**MANAGE_DB_CONFIG) as conn:
        with conn.cursor() as cur:
            # 分支：users 表不存在时创建；存在时保持原有用户数据。
            cur.execute(
                """
                CREATE TABLE IF NOT EXISTS users (
                    id SERIAL PRIMARY KEY,
                    username VARCHAR(64) NOT NULL UNIQUE,
                    password_hash TEXT NOT NULL,
                    role VARCHAR(20) NOT NULL DEFAULT 'user',
                    is_active BOOLEAN NOT NULL DEFAULT TRUE,
                    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                    last_login_at TIMESTAMPTZ
                )
                """
            )
            # 分支：线上/本地配置了管理员密码时，自动确保管理员账号可用。
            if ADMIN_PASSWORD:
                cur.execute(
                    """
                    INSERT INTO users (username, password_hash, role, is_active)
                    VALUES (%s, %s, 'admin', TRUE)
                    ON CONFLICT (username) DO UPDATE
                    SET role = 'admin',
                        is_active = TRUE
                    """,
                    (ADMIN_USERNAME, generate_password_hash(ADMIN_PASSWORD)),
                )
    MANAGE_SCHEMA_READY = True


def current_user():
    user_id = session.get("user_id")
    # 分支：未登录请求没有 user_id，直接返回匿名状态。
    if not user_id:
        return None
    try:
        with connect_manage_db() as conn:
            with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
                cur.execute(
                    """
                    SELECT id, username, role, is_active, created_at, last_login_at
                    FROM users
                    WHERE id = %s
                    """,
                    (user_id,),
                )
                user = cur.fetchone()
    except psycopg2.Error:
        # 分支：管理库暂时不可用时，不阻断普通路线查询，只视为未登录。
        return None
    # 分支：用户被删除或禁用后，清空旧 session，防止继续使用 AI/后台。
    if not user or not user["is_active"]:
        session.clear()
        return None
    return dict(user)


def is_admin_user(user):
    return bool(user and user.get("role") == "admin")


def login_user(user):
    session.clear()
    session["user_id"] = user["id"]
    session["username"] = user["username"]
    session["role"] = user["role"]


def get_user_by_username(username):
    with connect_manage_db() as conn:
        with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
            cur.execute(
                """
                SELECT id, username, password_hash, role, is_active, created_at, last_login_at
                FROM users
                WHERE username = %s
                """,
                (username,),
            )
            row = cur.fetchone()
            return dict(row) if row else None


def update_last_login(user_id):
    with connect_manage_db() as conn:
        with conn.cursor() as cur:
            cur.execute("UPDATE users SET last_login_at = NOW() WHERE id = %s", (user_id,))


def create_user(username, password):
    password_hash = generate_password_hash(password)
    with connect_manage_db() as conn:
        with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
            try:
                # 分支：账号名唯一时创建普通用户，密码只保存哈希。
                cur.execute(
                    """
                    INSERT INTO users (username, password_hash, role, is_active)
                    VALUES (%s, %s, 'user', TRUE)
                    RETURNING id, username, role, is_active, created_at, last_login_at
                    """,
                    (username, password_hash),
                )
            except psycopg2.errors.UniqueViolation:
                # 分支：账号名重复时给前端明确提示。
                conn.rollback()
                return None, "账户名称已存在重新输入新账号名称"
            return dict(cur.fetchone()), None


def list_manage_users():
    with connect_manage_db() as conn:
        with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
            cur.execute(
                """
                SELECT id, username, role, is_active, created_at, last_login_at
                FROM users
                ORDER BY id ASC
                """
            )
            return [dict(row) for row in cur.fetchall()]


def toggle_user_active(user_id, admin_user_id):
    with connect_manage_db() as conn:
        with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
            cur.execute("SELECT id, role, is_active FROM users WHERE id = %s", (user_id,))
            user = cur.fetchone()
            # 分支：目标用户不存在，后台显示失败原因。
            if not user:
                return False, "用户不存在。"
            # 分支：管理员账号不允许被禁用，避免后台锁死。
            if user["id"] == admin_user_id or user["role"] == "admin":
                return False, "不能禁用管理员账号。"
            cur.execute(
                "UPDATE users SET is_active = NOT is_active WHERE id = %s RETURNING is_active",
                (user_id,),
            )
            return True, "用户状态已更新。"


def safe_identifier(name):
    if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", name):
        raise ValueError(f"Unsafe SQL identifier: {name}")
    return name


def date_suffix(value):
    if isinstance(value, str):
        return datetime.strptime(value, "%Y-%m-%d").strftime("%Y%m%d")
    return value.strftime("%Y%m%d")


def schedule_table_names(depart_date):
    suffix = date_suffix(depart_date)
    return f"trains_{suffix}", f"train_stops_{suffix}"


def canonical_code(code):
    code = str(code or "").strip().upper()
    return code


def choose_primary_train_code(codes):
    cleaned = sorted({canonical_code(code) for code in (codes or []) if canonical_code(code)})
    if not cleaned:
        return ""
    return cleaned[0]


def train_identity(same_train_group_key, primary_code, train_code):
    group_key = str(same_train_group_key or "").strip()
    if group_key:
        return group_key
    primary = canonical_code(primary_code)
    return primary or canonical_code(train_code)


def train_code_alias_text(codes, primary_code=None):
    cleaned = sorted({canonical_code(code) for code in (codes or []) if canonical_code(code)})
    primary = canonical_code(primary_code)
    if primary and primary in cleaned:
        cleaned = [primary] + [code for code in cleaned if code != primary]
    return "/".join(cleaned)


def parse_hhmm(value):
    if not value or value in ("--", "----"):
        return None
    try:
        hour, minute = value.split(":", 1)
        hour = int(hour)
        minute = int(minute)
    except (TypeError, ValueError):
        return None
    if hour < 0 or hour > 23 or minute < 0 or minute > 59:
        return None
    return hour * 60 + minute


def minutes_to_text(minutes):
    minutes = int(minutes)
    hours, remain = divmod(minutes, 60)
    if hours:
        return f"{hours}小时{remain}分钟"
    return f"{remain}分钟"


def clock_text(abs_minutes):
    abs_minutes = int(abs_minutes)
    day, minute = divmod(abs_minutes, 1440)
    hour, minute = divmod(minute, 60)
    suffix = f"+{day}天" if day else ""
    return f"{hour:02d}:{minute:02d}{suffix}"


def clock_parts(abs_minutes):
    abs_minutes = int(abs_minutes)
    day, minute = divmod(abs_minutes, 1440)
    hour, minute = divmod(minute, 60)
    return {
        "time": f"{hour:02d}:{minute:02d}",
        "day": f"+{day}天" if day else "",
    }


def display_time(value):
    if not value or value in ("--", "----"):
        return ""
    return str(value)


def stop_duration_text(arrive_time, start_time):
    arrive = parse_hhmm(arrive_time)
    depart = parse_hhmm(start_time)
    if arrive is None or depart is None:
        return ""
    duration = depart - arrive
    while duration < 0:
        duration += 1440
    if duration <= 0:
        return ""
    return minutes_to_text(duration)


def absolute_minutes(time_text, day_diff):
    minute = parse_hhmm(time_text)
    if minute is None:
        return None
    return int(day_diff or 0) * 1440 + minute


def wait_minutes(current_abs, depart_abs):
    wait = int(depart_abs) - int(current_abs)
    while wait < 0:
        wait += 1440
    return wait


def clamp_int(value, default, minimum, maximum):
    try:
        parsed = int(value)
    except (TypeError, ValueError):
        return default
    return max(minimum, min(maximum, parsed))


def normalize_route_limit(value):
    if str(value or "").strip().lower() == "all":
        return MAX_LIMIT
    return clamp_int(value, DEFAULT_LIMIT, 1, MAX_LIMIT)


def normalize_route_offset(value):
    return clamp_int(value, 0, 0, MAX_LIMIT)


def cleanup_search_cache():
    now = time.time()
    expired = [key for key, item in SEARCH_RESULT_CACHE.items() if item["expires_at"] <= now]
    for key in expired:
        SEARCH_RESULT_CACHE.pop(key, None)
    while len(SEARCH_RESULT_CACHE) > SEARCH_CACHE_MAX_ENTRIES:
        SEARCH_RESULT_CACHE.popitem(last=False)


def store_search_cache(payload):
    all_routes = payload.get("_all_routes") or []
    if not all_routes:
        return ""
    cleanup_search_cache()
    search_id = uuid.uuid4().hex
    metadata = {
        key: value
        for key, value in payload.items()
        if key not in ("routes", "_all_routes", "batch_count", "returned_count", "offset", "has_more")
    }
    SEARCH_RESULT_CACHE[search_id] = {
        "expires_at": time.time() + SEARCH_CACHE_TTL_SECONDS,
        "metadata": metadata,
        "routes": all_routes,
    }
    cleanup_search_cache()
    return search_id


def load_search_cache(search_id):
    cleanup_search_cache()
    item = SEARCH_RESULT_CACHE.get(str(search_id or "").strip())
    if not item:
        return None
    SEARCH_RESULT_CACHE.move_to_end(str(search_id).strip())
    return item


def build_cached_search_payload(search_id, args):
    cache_item = load_search_cache(search_id)
    if not cache_item:
        return None
    offset = args.get("offset", 0)
    limit = args["limit"]
    all_routes = cache_item["routes"]
    routes = all_routes[offset: offset + limit]
    for route in routes:
        route["detail_payload"] = route_detail_payload(route)
    payload = dict(cache_item["metadata"])
    payload.update(
        {
            "routes": routes,
            "returned_count": offset + len(routes),
            "batch_count": len(routes),
            "offset": offset,
            "page_size": limit,
            "total_found": len(all_routes),
            "has_more": offset + len(routes) < len(all_routes),
            "search_id": str(search_id or "").strip(),
        }
    )
    return payload


def public_search_payload(payload):
    return {key: value for key, value in payload.items() if not key.startswith("_")}


def attach_server_timing(response, payload):
    # 性能观测辅助：把路线查询分阶段耗时写入标准 Server-Timing 响应头。
    timings = (payload or {}).get("performance_timings_ms") or {}
    labels = {
        "validation": "validation",
        "database_context": "context",
        "candidate_search": "search",
        "direct_search": "direct",
        "transfer_search": "transfer",
        "directed_finalize": "finalize",
        "graph_load": "graphload",
        "graph_search": "graph",
        "graph_merge": "graphmerge",
        "ai_filter": "ai",
        "display_grouping": "group",
        "payload_assembly": "payload",
        "total": "total",
    }
    parts = []
    for key, label in labels.items():
        value = timings.get(key)
        if value is not None:
            parts.append(f"{label};dur={float(value):.1f}")
    if parts:
        response.headers["Server-Timing"] = ", ".join(parts)
    return response


def get_available_schedule_dates(cur):
    cur.execute(
        """
        SELECT table_name
          FROM information_schema.tables
         WHERE table_schema = 'public'
           AND table_name LIKE 'train_stops\\_%' ESCAPE '\\'
         ORDER BY table_name
        """
    )
    dates = []
    for row in cur.fetchall():
        table_name = row["table_name"] if isinstance(row, dict) else row[0]
        match = re.fullmatch(r"train_stops_(\d{8})", table_name)
        if not match:
            continue
        safe_table = safe_identifier(table_name)
        cur.execute(f"SELECT 1 FROM {safe_table} LIMIT 1")
        if cur.fetchone():
            dates.append(datetime.strptime(match.group(1), "%Y%m%d").date().isoformat())
    return dates


def filter_future_schedule_dates(dates):
    today = datetime.now().date().isoformat()
    return [date for date in dates if date >= today]


def schedule_date_has_rows(cur, depart_date):
    # 指定日期查询快捷校验：只检查用户选中的每日时刻表，避免每次搜索扫描所有日期表。
    _, stops_table = schedule_table_names(depart_date)
    cur.execute("SELECT to_regclass(%s) AS table_ref", (f"public.{stops_table}",))
    row = cur.fetchone()
    table_ref = row.get("table_ref") if isinstance(row, dict) else row[0]
    if not table_ref:
        return False
    cur.execute(f"SELECT EXISTS (SELECT 1 FROM {safe_identifier(stops_table)}) AS has_rows")
    row = cur.fetchone()
    return bool(row.get("has_rows") if isinstance(row, dict) else row[0])


def get_station_matches(cur, keyword, limit=None):
    keyword = (keyword or "").strip()
    if not keyword:
        return []
    sql = f"""
        SELECT DISTINCT station_name
          FROM {STATIONS_TABLE}
         WHERE city_name LIKE %s OR station_name LIKE %s
         ORDER BY station_name
    """
    params = [f"%{keyword}%", f"%{keyword}%"]
    if limit:
        sql += " LIMIT %s"
        params.append(limit)
    cur.execute(sql, params)
    return [row["station_name"] if isinstance(row, dict) else row[0] for row in cur.fetchall()]


def get_station_match_items(cur, keyword, limit=20):
    keyword = (keyword or "").strip()
    if not keyword:
        return []
    cur.execute(
        f"""
        SELECT station_name,
               COALESCE(station_pinyin, '') AS station_pinyin,
               COALESCE(station_short_pinyin, '') AS station_short_pinyin,
               COALESCE(city_name, '') AS city_name,
               COALESCE(province, '') AS province
         FROM {STATIONS_TABLE}
         WHERE station_name LIKE %s
            OR station_pinyin LIKE %s
            OR station_short_pinyin LIKE %s
         ORDER BY
              CASE
                  WHEN station_name = %s THEN 0
                  WHEN station_name LIKE %s THEN 1
                  ELSE 3
              END,
              station_index NULLS LAST,
              station_name
         LIMIT %s
        """,
        (
            f"{keyword}%",
            f"{keyword.lower()}%",
            f"{keyword.lower()}%",
            keyword,
            f"{keyword}%",
            limit,
        ),
    )
    return [dict(row) for row in cur.fetchall()]


def get_hot_station_cities(cur):
    hot_city_names = [
        "北京", "上海", "天津", "重庆", "长沙", "长春",
        "成都", "福州", "广州", "贵阳", "呼和浩特", "哈尔滨",
        "合肥", "杭州", "海口", "济南", "昆明", "拉萨",
        "兰州", "南宁", "南京", "南昌", "沈阳", "石家庄",
        "太原", "乌鲁木齐", "武汉", "西宁", "西安", "银川",
        "郑州", "深圳", "厦门",
    ]
    cur.execute(
        f"""
        SELECT DISTINCT
               regexp_replace(COALESCE(city_name, station_name), '(市|地区|盟|自治州)$', '') AS city_name,
               COALESCE(station_pinyin, '') AS station_pinyin
          FROM {STATIONS_TABLE}
         WHERE regexp_replace(COALESCE(city_name, station_name), '(市|地区|盟|自治州)$', '') = ANY(%s)
         ORDER BY city_name
        """,
        (hot_city_names,),
    )
    seen = set()
    rows = []
    for row in cur.fetchall():
        city_name = row["city_name"]
        if not city_name or city_name in seen:
            continue
        seen.add(city_name)
        rows.append({"city_name": city_name, "station_pinyin": row["station_pinyin"]})
    rows.sort(key=lambda item: hot_city_names.index(item["city_name"]) if item["city_name"] in hot_city_names else 999)
    return rows


def get_station_directory(cur):
    cur.execute(
        f"""
        SELECT station_name,
               COALESCE(station_pinyin, '') AS station_pinyin
          FROM {STATIONS_TABLE}
         WHERE station_name IS NOT NULL
           AND station_name <> ''
         ORDER BY station_pinyin NULLS LAST, station_index NULLS LAST, station_name
        """
    )
    groups = {letter: [] for letter in "ABCDEFGHIJKLMNOPQRSTUVWXYZ"}
    seen = set()
    for row in cur.fetchall():
        name = row["station_name"]
        pinyin = (row["station_pinyin"] or "").strip().lower()
        if not name or name in seen:
            continue
        first = pinyin[:1].upper()
        if first not in groups:
            first = "Z"
        groups[first].append({"station_name": name, "station_pinyin": pinyin})
        seen.add(name)
    return groups


def load_segments(cur, depart_date):
    cache_key = str(depart_date)
    if cache_key in SEGMENT_CACHE:
        return SEGMENT_CACHE[cache_key]

    trains_table, schedule_table = schedule_table_names(depart_date)
    trains_table = safe_identifier(trains_table)
    schedule_table = safe_identifier(schedule_table)
    cur.execute(
        f"""
        SELECT s1.train_code,
               t.same_train_group_key,
               t.same_train_primary_code,
               t.same_train_group_size,
               t.same_train_match_rule,
               s1.station_name AS from_station,
               s1.start_time AS depart_time,
               COALESCE(s1.arrive_day_diff, 0) AS depart_day,
               s1.station_no AS from_no,
               s2.station_name AS to_station,
               s2.arrive_time AS arrive_time,
               COALESCE(s2.arrive_day_diff, 0) AS arrive_day,
               s2.station_no AS to_no
          FROM {schedule_table} s1
          JOIN {schedule_table} s2
            ON s1.train_code = s2.train_code
           AND s1.depart_date = s2.depart_date
           AND s1.station_no < s2.station_no
          LEFT JOIN {trains_table} t
            ON t.train_code = s1.train_code
         WHERE s1.depart_date = %s
           AND s1.start_time NOT IN ('--', '----')
           AND s2.arrive_time NOT IN ('--', '----')
         ORDER BY s1.station_name, s1.start_time, s1.train_code, s2.station_no
        """,
        (depart_date,),
    )

    by_station = {}
    count = 0
    for row in cur.fetchall():
        depart_abs = absolute_minutes(row["depart_time"], row["depart_day"])
        arrive_abs = absolute_minutes(row["arrive_time"], row["arrive_day"])
        if depart_abs is None or arrive_abs is None:
            continue
        while arrive_abs < depart_abs:
            arrive_abs += 1440

        segment = {
            "train_code": row["train_code"],
            "same_train_group_key": row.get("same_train_group_key"),
            "same_train_primary_code": row.get("same_train_primary_code"),
            "same_train_group_size": row.get("same_train_group_size"),
            "same_train_match_rule": row.get("same_train_match_rule"),
            "train_identity": train_identity(row.get("same_train_group_key"), row.get("same_train_primary_code"), row["train_code"]),
            "display_train_code": canonical_code(row.get("same_train_primary_code") or row["train_code"]),
            "train_code_aliases": [canonical_code(row["train_code"])],
            "from_station": row["from_station"],
            "to_station": row["to_station"],
            "depart_time": row["depart_time"],
            "arrive_time": row["arrive_time"],
            "depart_abs": int(depart_abs),
            "arrive_abs": int(arrive_abs),
            "travel": int(arrive_abs - depart_abs),
            "from_no": int(row["from_no"]),
            "to_no": int(row["to_no"]),
        }
        by_station.setdefault(segment["from_station"], []).append(segment)
        count += 1

    for segments in by_station.values():
        segments.sort(key=lambda item: (item["depart_abs"], item["arrive_abs"], item["train_code"]))

    SEGMENT_CACHE[cache_key] = (by_station, count)
    return SEGMENT_CACHE[cache_key]


def route_signature(route):
    return tuple(
        (
            leg.get("train_identity") or leg["train_code"],
            leg["from_station"],
            leg["depart_time"],
            leg["to_station"],
            leg["arrive_time"],
        )
        for leg in route
    )


def route_total(route):
    return int(route[-1]["arrive_abs_real"] - route[0]["depart_abs_real"])


def merge_route_aliases(base_route, incoming_route):
    merged = []
    for base_leg, incoming_leg in zip(base_route, incoming_route):
        combined = dict(base_leg)
        aliases = set(base_leg.get("train_code_aliases") or [base_leg.get("train_code")])
        aliases.update(incoming_leg.get("train_code_aliases") or [incoming_leg.get("train_code")])
        aliases = sorted({canonical_code(code) for code in aliases if canonical_code(code)})
        primary = canonical_code(
            base_leg.get("same_train_primary_code")
            or incoming_leg.get("same_train_primary_code")
            or base_leg.get("display_train_code")
        )
        if primary and primary not in aliases:
            aliases.append(primary)
        combined["train_code_aliases"] = aliases
        combined["display_train_code"] = primary or choose_primary_train_code(aliases)
        combined["same_train_primary_code"] = primary or combined.get("same_train_primary_code")
        merged.append(combined)
    return merged


def prune_states(states, beam_per_station, max_states_per_layer):
    states.sort(key=lambda item: (item["total"], item["current_abs"], len(item["route"])))
    kept = []
    per_station = {}
    for state in states:
        key = (state["station"], len(state["route"]))
        count = per_station.get(key, 0)
        if count >= beam_per_station:
            continue
        kept.append(state)
        per_station[key] = count + 1
        if len(kept) >= max_states_per_layer:
            break
    return kept


def serialize_route(route):
    legs = []
    for leg in route:
        serialized = dict(leg)
        serialized["travel_text"] = minutes_to_text(serialized["travel"])
        serialized["wait_text"] = minutes_to_text(serialized["wait"]) if serialized["wait"] else ""
        serialized["depart_clock"] = clock_text(serialized["depart_abs_real"])
        serialized["arrive_clock"] = clock_text(serialized["arrive_abs_real"])
        aliases = serialized.get("train_code_aliases") or [serialized.get("train_code")]
        primary_code = serialized.get("display_train_code") or serialized.get("same_train_primary_code")
        serialized["train_code_alias_text"] = train_code_alias_text(aliases, primary_code)
        serialized["primary_train_code"] = canonical_code(primary_code) or choose_primary_train_code(aliases)
        legs.append(serialized)
    total = route_total(route)
    transfer_summary = []
    for leg in legs[1:]:
        transfer_summary.append(
            {
                "station": leg.get("from_station"),
                "wait_text": leg.get("wait_text") or "",
                "train_code": leg.get("train_code_alias_text") or leg.get("train_code"),
            }
        )
    depart_parts = clock_parts(route[0]["depart_abs_real"])
    arrive_parts = clock_parts(route[-1]["arrive_abs_real"])
    return {
        "legs": legs,
        "transfers": max(len(route) - 1, 0),
        "transfer_summary": transfer_summary,
        "depart_abs": int(route[0]["depart_abs_real"]),
        "arrive_abs": int(route[-1]["arrive_abs_real"]),
        "depart_text": clock_text(route[0]["depart_abs_real"]),
        "arrive_text": clock_text(route[-1]["arrive_abs_real"]),
        "depart_time_main": depart_parts["time"],
        "depart_day_text": depart_parts["day"],
        "arrive_time_main": arrive_parts["time"],
        "arrive_day_text": arrive_parts["day"],
        "total_minutes": total,
        "total_text": minutes_to_text(total),
    }


def load_leg_stop_details(cur, depart_date, leg):
    train_code = canonical_code(leg.get("train_code"))
    from_no = leg.get("from_no")
    to_no = leg.get("to_no")
    if not train_code or from_no is None or to_no is None:
        return []

    try:
        from_no = int(from_no)
        to_no = int(to_no)
    except (TypeError, ValueError):
        return []

    cache_key = (str(depart_date), train_code, from_no, to_no)
    if cache_key in STOP_DETAIL_CACHE:
        return STOP_DETAIL_CACHE[cache_key]

    _, stops_table = schedule_table_names(depart_date)
    stops_table = safe_identifier(stops_table)
    cur.execute(
        f"""
        SELECT station_no,
               station_name,
               arrive_time,
               start_time,
               COALESCE(arrive_day_diff, 0) AS arrive_day
          FROM {stops_table}
         WHERE depart_date = %s
           AND train_code = %s
           AND station_no BETWEEN %s AND %s
         ORDER BY station_no
        """,
        (depart_date, train_code, from_no, to_no),
    )
    rows = list(cur.fetchall())
    details = []
    previous_depart_abs = None
    for index, row in enumerate(rows):
        station_no = int(row["station_no"])
        is_board = station_no == from_no
        is_alight = station_no == to_no
        arrive_abs = absolute_minutes(row["arrive_time"], row.get("arrive_day", 0))
        depart_abs = absolute_minutes(row["start_time"], row.get("arrive_day", 0))
        if depart_abs is None:
            depart_abs = arrive_abs
        if arrive_abs is None:
            arrive_abs = depart_abs
        if previous_depart_abs is not None and arrive_abs is not None:
            while arrive_abs < previous_depart_abs:
                arrive_abs += 1440
        if previous_depart_abs is not None and depart_abs is not None:
            while depart_abs < previous_depart_abs:
                depart_abs += 1440

        run_from_previous = ""
        if index > 0 and previous_depart_abs is not None and arrive_abs is not None:
            run_from_previous = minutes_to_text(arrive_abs - previous_depart_abs)

        details.append(
            {
                "station_no": station_no,
                "station_name": row["station_name"],
                "arrive_time": display_time(row["arrive_time"]),
                "start_time": display_time(row["start_time"]),
                "stop_text": stop_duration_text(row["arrive_time"], row["start_time"]),
                "run_from_previous_text": run_from_previous,
                "is_board": is_board,
                "is_alight": is_alight,
                "is_first": index == 0,
                "is_last": index == len(rows) - 1,
            }
        )
        if depart_abs is not None:
            previous_depart_abs = depart_abs
        elif arrive_abs is not None:
            previous_depart_abs = arrive_abs

    STOP_DETAIL_CACHE[cache_key] = details
    return details


def attach_route_stop_details(cur, depart_date, routes):
    for route in routes:
        for index, leg in enumerate(route.get("legs", [])):
            leg["stop_details"] = load_leg_stop_details(cur, depart_date, leg)
            if index > 0:
                leg["transfer_before_text"] = leg.get("wait_text") or ""
        route["route_detail"] = build_combined_route_detail(route)
    return routes


def build_combined_route_detail(route):
    legs = route.get("legs") or []
    combined = []
    leg_labels = []
    palette = ["#0f766e", "#2563eb", "#c2410c", "#7c3aed", "#be123c"]
    for leg_index, leg in enumerate(legs):
        leg_color = palette[leg_index % len(palette)]
        leg_labels.append(
            {
                "train_code": leg.get("train_code_alias_text") or leg.get("train_code"),
                "from_station": leg.get("from_station"),
                "to_station": leg.get("to_station"),
                "color": leg_color,
            }
        )
        stops = leg.get("stop_details") or []
        for stop_index, stop in enumerate(stops):
            if leg_index > 0 and stop_index == 0 and combined:
                previous = combined[-1]
                previous["transfer_after_text"] = leg.get("wait_text") or ""
                previous["next_train_code"] = leg.get("train_code_alias_text") or leg.get("train_code")
                previous["outgoing_leg_color"] = leg_color
                previous["is_transfer"] = True
                continue
            item = dict(stop)
            item["train_code_text"] = leg.get("train_code_alias_text") or leg.get("train_code")
            item["leg_index"] = leg_index
            item["leg_color"] = leg_color
            item["outgoing_leg_color"] = leg_color
            item["is_route_start"] = leg_index == 0 and stop_index == 0
            item["is_route_end"] = leg_index == len(legs) - 1 and stop_index == len(stops) - 1
            item["is_transfer"] = False
            item["transfer_after_text"] = ""
            item["next_train_code"] = ""
            combined.append(item)

    for index, stop in enumerate(combined):
        stop["is_first"] = index == 0
        stop["is_last"] = index == len(combined) - 1

    return {
        "title": "\u6574\u4f53\u8fd0\u884c\u8def\u7ebf\u56fe\uff1a",
        "leg_labels": leg_labels,
        "stops": combined,
    }

def finish_routes(results_by_signature, limit):
    routes = sorted(
        results_by_signature.values(),
        key=lambda item: (route_total(item), len(item), item[0]["depart_abs_real"]),
    )
    return [serialize_route(route) for route in routes[:limit]]


def serialized_route_signature(route):
    return tuple(
        (
            leg.get("train_identity") or leg.get("train_code"),
            leg.get("from_station"),
            leg.get("depart_time"),
            leg.get("to_station"),
            leg.get("arrive_time"),
        )
        for leg in route.get("legs", [])
    )


def combine_serialized_routes(route_groups, limit):
    # 多搜索路径合并模块：
    # 负责把 SQL 定向搜索和图搜索得到的路线统一去重、排序。
    # 分支：相同路线签名保留总耗时更短的一条，避免“最多换乘次数增加后结果反而变少”。
    merged = {}
    for routes in route_groups:
        for route in routes:
            sig = serialized_route_signature(route)
            if not sig:
                continue
            old = merged.get(sig)
            if old is None or route.get("total_minutes", 0) < old.get("total_minutes", 0):
                merged[sig] = route
    sorted_routes = sorted(
        merged.values(),
        key=lambda item: (item.get("total_minutes", 0), item.get("transfers", 0), item.get("depart_abs", 0)),
    )
    return sorted_routes[:limit], len(merged)


def normalize_arrival_after_depart(depart_abs, arrive_abs):
    while arrive_abs < depart_abs:
        arrive_abs += 1440
    return arrive_abs


def build_leg(row, prefix, current_abs=None, wait=0):
    depart_abs = absolute_minutes(row[f"{prefix}_depart_time"], row.get(f"{prefix}_depart_day", 0))
    arrive_abs = absolute_minutes(row[f"{prefix}_arrive_time"], row.get(f"{prefix}_arrive_day", 0))
    if depart_abs is None or arrive_abs is None:
        return None

    arrive_abs = normalize_arrival_after_depart(depart_abs, arrive_abs)
    depart_abs_real = depart_abs if current_abs is None else current_abs + wait
    arrive_abs_real = depart_abs_real + (arrive_abs - depart_abs)
    return {
        "train_code": row[f"{prefix}_train_code"],
        "same_train_group_key": row.get(f"{prefix}_same_train_group_key"),
        "same_train_primary_code": row.get(f"{prefix}_same_train_primary_code"),
        "same_train_group_size": row.get(f"{prefix}_same_train_group_size"),
        "same_train_match_rule": row.get(f"{prefix}_same_train_match_rule"),
        "train_identity": train_identity(
            row.get(f"{prefix}_same_train_group_key"),
            row.get(f"{prefix}_same_train_primary_code"),
            row[f"{prefix}_train_code"],
        ),
        "display_train_code": canonical_code(row.get(f"{prefix}_same_train_primary_code") or row[f"{prefix}_train_code"]),
        "train_code_aliases": [canonical_code(row[f"{prefix}_train_code"])],
        "from_station": row[f"{prefix}_from_station"],
        "to_station": row[f"{prefix}_to_station"],
        "depart_time": row[f"{prefix}_depart_time"],
        "arrive_time": row[f"{prefix}_arrive_time"],
        "depart_abs": int(depart_abs),
        "arrive_abs": int(arrive_abs),
        "travel": int(arrive_abs - depart_abs),
        "from_no": row.get(f"{prefix}_from_no"),
        "to_no": row.get(f"{prefix}_to_no"),
        "wait": int(wait),
        "depart_abs_real": int(depart_abs_real),
        "arrive_abs_real": int(arrive_abs_real),
    }


def search_directed_routes(
    cur,
    depart_date,
    start_stations,
    end_stations,
    max_transfers,
    earliest_minutes,
    limit,
    max_total_minutes,
    min_transfer_minutes,
    max_transfer_minutes,
    raw_route_cap,
    search_timings=None,
):
    trains_table, stops_table = schedule_table_names(depart_date)
    trains_table = safe_identifier(trains_table)
    stops_table = safe_identifier(stops_table)
    routes_by_signature = {}
    timings = search_timings if search_timings is not None else {}
    earliest_clock = f"{int(earliest_minutes) // 60:02d}:{int(earliest_minutes) % 60:02d}"

    def add_route(route):
        if route_total(route) > max_total_minutes:
            return
        sig = route_signature(route)
        old = routes_by_signature.get(sig)
        if old is None or route_total(route) < route_total(old):
            routes_by_signature[sig] = route
            return
        if route_total(route) == route_total(old):
            merged = merge_route_aliases(old, route)
            routes_by_signature[sig] = merged

    direct_sql = f"""
        SELECT s1.train_code AS direct_train_code,
               t.same_train_group_key AS direct_same_train_group_key,
               t.same_train_primary_code AS direct_same_train_primary_code,
               t.same_train_group_size AS direct_same_train_group_size,
               t.same_train_match_rule AS direct_same_train_match_rule,
               s1.station_name AS direct_from_station,
               s1.start_time AS direct_depart_time,
               COALESCE(s1.arrive_day_diff, 0) AS direct_depart_day,
               s1.station_no AS direct_from_no,
               s2.station_name AS direct_to_station,
               s2.arrive_time AS direct_arrive_time,
               COALESCE(s2.arrive_day_diff, 0) AS direct_arrive_day,
               s2.station_no AS direct_to_no
          FROM {stops_table} s1
          JOIN {stops_table} s2
            ON s1.train_code = s2.train_code
           AND s1.depart_date = s2.depart_date
           AND s1.station_no < s2.station_no
          LEFT JOIN {trains_table} t
            ON t.train_code = s1.train_code
         WHERE s1.depart_date = %s
           AND s1.station_name = ANY(%s)
           AND s2.station_name = ANY(%s)
           AND s1.start_time NOT IN ('--', '----')
           AND s2.arrive_time NOT IN ('--', '----')
    """
    # 把首段最早出发条件下推到 SQL；次日停靠站仍保留，避免误删跨日上车方案。
    direct_sql += """
            AND (COALESCE(s1.arrive_day_diff, 0) > 0 OR s1.start_time >= %s)
    """
    direct_started = time.perf_counter()
    cur.execute(direct_sql, (depart_date, start_stations, end_stations, earliest_clock))
    for row in cur.fetchall():
        leg = build_leg(row, "direct")
        if leg is None:
            continue
        if leg["depart_abs"] < earliest_minutes:
            continue
        leg["depart_abs_real"] = int(leg["depart_abs"])
        leg["arrive_abs_real"] = int(leg["depart_abs_real"] + leg["travel"])
        add_route([leg])
    timings["direct_search"] = round((time.perf_counter() - direct_started) * 1000, 1)

    if int(max_transfers) >= 1:
        transfer_sql = f"""
            SELECT l1.train_code AS l1_train_code,
                   l1.same_train_group_key AS l1_same_train_group_key,
                   l1.same_train_primary_code AS l1_same_train_primary_code,
                   l1.same_train_group_size AS l1_same_train_group_size,
                   l1.same_train_match_rule AS l1_same_train_match_rule,
                   l1.from_station AS l1_from_station,
                   l1.depart_time AS l1_depart_time,
                   l1.depart_day AS l1_depart_day,
                   l1.from_no AS l1_from_no,
                   l1.transfer_station AS l1_to_station,
                   l1.arrive_time AS l1_arrive_time,
                   l1.arrive_day AS l1_arrive_day,
                   l1.to_no AS l1_to_no,
                   l2.train_code AS l2_train_code,
                   l2.same_train_group_key AS l2_same_train_group_key,
                   l2.same_train_primary_code AS l2_same_train_primary_code,
                   l2.same_train_group_size AS l2_same_train_group_size,
                   l2.same_train_match_rule AS l2_same_train_match_rule,
                   l2.transfer_station AS l2_from_station,
                   l2.depart_time AS l2_depart_time,
                   l2.depart_day AS l2_depart_day,
                   l2.from_no AS l2_from_no,
                   l2.to_station AS l2_to_station,
                   l2.arrive_time AS l2_arrive_time,
                   l2.arrive_day AS l2_arrive_day,
                   l2.to_no AS l2_to_no
              FROM (
                    SELECT s1.train_code,
                           t1.same_train_group_key,
                           t1.same_train_primary_code,
                           t1.same_train_group_size,
                           t1.same_train_match_rule,
                           s1.station_name AS from_station,
                           s1.start_time AS depart_time,
                           COALESCE(s1.arrive_day_diff, 0) AS depart_day,
                           s1.station_no AS from_no,
                           s2.station_name AS transfer_station,
                           s2.arrive_time AS arrive_time,
                           COALESCE(s2.arrive_day_diff, 0) AS arrive_day,
                           s2.station_no AS to_no
                      FROM {stops_table} s1
                      JOIN {stops_table} s2
                        ON s1.train_code = s2.train_code
                       AND s1.depart_date = s2.depart_date
                       AND s1.station_no < s2.station_no
                      LEFT JOIN {trains_table} t1
                        ON t1.train_code = s1.train_code
                     WHERE s1.depart_date = %s
                       AND s1.station_name = ANY(%s)
                       AND s1.start_time NOT IN ('--', '----')
                       AND s2.arrive_time NOT IN ('--', '----')
                   ) l1
              JOIN (
                    SELECT s3.train_code,
                           t2.same_train_group_key,
                           t2.same_train_primary_code,
                           t2.same_train_group_size,
                           t2.same_train_match_rule,
                           s3.station_name AS transfer_station,
                           s3.start_time AS depart_time,
                           COALESCE(s3.arrive_day_diff, 0) AS depart_day,
                           s3.station_no AS from_no,
                           s4.station_name AS to_station,
                           s4.arrive_time AS arrive_time,
                           COALESCE(s4.arrive_day_diff, 0) AS arrive_day,
                           s4.station_no AS to_no
                      FROM {stops_table} s3
                      JOIN {stops_table} s4
                        ON s3.train_code = s4.train_code
                       AND s3.depart_date = s4.depart_date
                       AND s3.station_no < s4.station_no
                      LEFT JOIN {trains_table} t2
                        ON t2.train_code = s3.train_code
                     WHERE s3.depart_date = %s
                       AND s4.station_name = ANY(%s)
                       AND s3.start_time NOT IN ('--', '----')
                       AND s4.arrive_time NOT IN ('--', '----')
                   ) l2
                ON l1.transfer_station = l2.transfer_station
              WHERE COALESCE(l1.same_train_group_key, l1.same_train_primary_code, l1.train_code)
                 <> COALESCE(l2.same_train_group_key, l2.same_train_primary_code, l2.train_code)
               AND MOD(
                     MOD(
                       (
                         COALESCE(l2.depart_day, 0) * 1440
                         + EXTRACT(HOUR FROM l2.depart_time::time)::integer * 60
                         + EXTRACT(MINUTE FROM l2.depart_time::time)::integer
                         - COALESCE(l1.arrive_day, 0) * 1440
                         - EXTRACT(HOUR FROM l1.arrive_time::time)::integer * 60
                         - EXTRACT(MINUTE FROM l1.arrive_time::time)::integer
                       ),
                       1440
                     ) + 1440,
                     1440
                   ) BETWEEN %s AND %s
              LIMIT %s
        """
        # 同样在第一段子查询中先排除当日早于最早出发时间的车次。
        transfer_sql = transfer_sql.replace(
            "AND s1.start_time NOT IN ('--', '----')",
            "AND s1.start_time NOT IN ('--', '----')\n"
            "                        AND (COALESCE(s1.arrive_day_diff, 0) > 0 OR s1.start_time >= %s)",
            1,
        )
        transfer_started = time.perf_counter()
        cur.execute(
            transfer_sql,
            (
                depart_date,
                start_stations,
                earliest_clock,
                depart_date,
                end_stations,
                min_transfer_minutes,
                max_transfer_minutes,
                raw_route_cap * 30,
            ),
        )
        for row in cur.fetchall():
            first = build_leg(row, "l1")
            if first is None:
                continue
            if first["depart_abs"] < earliest_minutes:
                continue
            first["depart_abs_real"] = int(first["depart_abs"])
            first["arrive_abs_real"] = int(first["depart_abs_real"] + first["travel"])
            second_depart = absolute_minutes(row["l2_depart_time"], row.get("l2_depart_day", 0))
            if second_depart is None:
                continue
            transfer_wait = wait_minutes(first["arrive_abs_real"], second_depart)
            if transfer_wait < min_transfer_minutes or transfer_wait > max_transfer_minutes:
                continue
            second = build_leg(row, "l2", current_abs=first["arrive_abs_real"], wait=transfer_wait)
            if second is None:
                continue
            add_route([first, second])
            if len(routes_by_signature) >= raw_route_cap:
                break
        timings["transfer_search"] = round((time.perf_counter() - transfer_started) * 1000, 1)

    serialize_started = time.perf_counter()
    routes = sorted(routes_by_signature.values(), key=lambda item: (route_total(item), len(item), item[0]["depart_abs_real"]))
    result = [serialize_route(route) for route in routes[:limit]]
    timings["directed_finalize"] = round((time.perf_counter() - serialize_started) * 1000, 1)
    return result, len(routes_by_signature)


def search_routes(
    segments_by_station,
    start_stations,
    end_stations,
    max_transfers,
    min_transfer_minutes,
    max_transfer_minutes,
    earliest_minutes,
    limit,
    beam_per_station,
    max_states_per_layer,
    max_total_minutes,
    raw_route_cap=MAX_RAW_ROUTE_CAP,
):
    end_set = set(end_stations)
    max_legs = int(max_transfers) + 1
    results_by_signature = {}
    states = [
        {
            "station": station,
            "current_abs": earliest_minutes,
            "first_depart_abs": None,
            "route": [],
            "visited": frozenset([station]),
            "total": 0,
        }
        for station in start_stations
    ]

    for _ in range(max_legs):
        next_states = []
        for state in states:
            for segment in segments_by_station.get(state["station"], []):
                if segment["to_station"] in state["visited"] and segment["to_station"] not in end_set:
                    continue
                if state["route"] and segment["train_code"] == state["route"][-1]["train_code"]:
                    continue
                if state["route"] and segment.get("train_identity") == state["route"][-1].get("train_identity"):
                    continue

                if state["route"]:
                    wait = wait_minutes(state["current_abs"], segment["depart_abs"])
                    if wait < min_transfer_minutes or wait > max_transfer_minutes:
                        continue
                    first_depart_abs = state["first_depart_abs"]
                else:
                    if segment["depart_abs"] < state["current_abs"]:
                        continue
                    wait = segment["depart_abs"] - state["current_abs"]
                    first_depart_abs = segment["depart_abs"]

                depart_abs_real = state["current_abs"] + wait
                arrive_abs_real = depart_abs_real + segment["travel"]
                total = arrive_abs_real - first_depart_abs
                if total > max_total_minutes:
                    continue

                leg = dict(segment)
                leg["wait"] = 0 if not state["route"] else int(wait)
                leg["depart_abs_real"] = int(depart_abs_real)
                leg["arrive_abs_real"] = int(arrive_abs_real)
                route = state["route"] + [leg]

                if segment["to_station"] in end_set:
                    sig = route_signature(route)
                    old = results_by_signature.get(sig)
                    if old is None or route_total(route) < route_total(old):
                        results_by_signature[sig] = route
                    elif route_total(route) == route_total(old):
                        results_by_signature[sig] = merge_route_aliases(old, route)
                    if len(results_by_signature) >= raw_route_cap:
                        return finish_routes(results_by_signature, limit), len(results_by_signature)
                    continue

                next_states.append(
                    {
                        "station": segment["to_station"],
                        "current_abs": arrive_abs_real,
                        "first_depart_abs": first_depart_abs,
                        "route": route,
                        "visited": state["visited"] | frozenset([segment["to_station"]]),
                        "total": total,
                    }
                )

        states = prune_states(next_states, beam_per_station, max_states_per_layer)
        if not states:
            break

    return finish_routes(results_by_signature, limit), len(results_by_signature)




def empty_form(dates):
    latest_date = dates[-1] if dates else ""
    return {
        "start": "",
        "end": "",
        "date": latest_date,
        "earliest": "00:00",
        "max_transfers": DEFAULT_MAX_TRANSFERS,
        "min_transfer": DEFAULT_MIN_TRANSFER_MINUTES,
        "max_transfer": DEFAULT_MAX_TRANSFER_MINUTES,
        "max_total_hours": DEFAULT_MAX_TOTAL_HOURS,
        "limit": DEFAULT_LIMIT,
        "offset": 0,
        "ai_prompt": "",
        "start_station_filter": [],
        "end_station_filter": [],
    }


def get_list_arg(values, name):
    if hasattr(values, "getlist"):
        raw_values = values.getlist(name)
    else:
        raw_value = values.get(name) if hasattr(values, "get") else None
        if raw_value is None:
            raw_values = []
        elif isinstance(raw_value, (list, tuple)):
            raw_values = raw_value
        else:
            raw_values = [raw_value]
    normalized = []
    for value in raw_values:
        item = str(value).strip()
        if item and item not in normalized:
            normalized.append(item)
    return normalized


def normalize_route_query_args(values):
    # 路线查询参数标准化模块：
    # 负责把页面/API/内部工具传入的字符串参数统一成后端可执行参数。
    # 主要分支：
    # - ai_allowed 为真：保留 ai_prompt，允许后续 DeepSeek 解析。
    # - ai_allowed 为假：清空 ai_prompt，并记录 blocked_ai_prompt 用于提示未登录用户。
    ai_prompt = (values.get("ai_prompt") or "").strip()
    ai_allowed_value = values.get("ai_allowed", True)
    # 分支：兼容 API 传入 "false"/"0" 这种字符串布尔值。
    if isinstance(ai_allowed_value, str):
        ai_allowed = ai_allowed_value.strip().lower() not in ("0", "false", "no", "off", "")
    else:
        ai_allowed = bool(ai_allowed_value)
    return {
        "start": (values.get("start") or "").strip(),
        "end": (values.get("end") or "").strip(),
        "date": (values.get("date") or "").strip(),
        "earliest": (values.get("earliest") or "00:00").strip(),
        "max_transfers": clamp_int(values.get("max_transfers"), DEFAULT_MAX_TRANSFERS, 0, 4),
        "min_transfer": clamp_int(values.get("min_transfer"), DEFAULT_MIN_TRANSFER_MINUTES, 0, 720),
        "max_transfer": clamp_int(values.get("max_transfer"), DEFAULT_MAX_TRANSFER_MINUTES, 0, 1440),
        "max_total_hours": clamp_int(values.get("max_total_hours"), DEFAULT_MAX_TOTAL_HOURS, 1, 96),
        "limit": normalize_route_limit(values.get("limit")),
        "offset": normalize_route_offset(values.get("offset")),
        "ai_prompt": ai_prompt if ai_allowed else "",
        "blocked_ai_prompt": ai_prompt if ai_prompt and not ai_allowed else "",
        "start_station_filter": get_list_arg(values, "start_station_filter"),
        "end_station_filter": get_list_arg(values, "end_station_filter"),
        "start_station_filter_present": bool(values.get("start_station_filter_present")) if hasattr(values, "get") else False,
        "end_station_filter_present": bool(values.get("end_station_filter_present")) if hasattr(values, "get") else False,
    }


def request_args():
    return normalize_route_query_args(request.values)


def build_error_payload(message, diagnostics, status=400):
    return {"error": message, "diagnostics": diagnostics}, status


def tool_available_dates(payload=None):
    # 内部工具：返回今天及未来可用的时刻表日期，供首页和 /api/dates 复用。
    with schedule_read_connection() as conn:
        with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
            dates = filter_future_schedule_dates(get_available_schedule_dates(cur))
    return {"dates": dates, "count": len(dates)}, 200


def tool_match_stations(payload=None):
    # 内部工具：按城市名/站名模糊匹配站点，供 /api/stations 和后续 AI 工具复用。
    payload = payload or {}
    keyword = payload.get("q") or payload.get("keyword") or ""
    limit = clamp_int(payload.get("limit"), 50, 1, 200)
    with base_read_connection() as conn:
        with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
            stations = get_station_matches(cur, keyword, limit=limit)
            station_items = get_station_match_items(cur, keyword, limit=limit) if keyword else []
            hot_cities = get_hot_station_cities(cur) if not keyword else []
            station_directory = get_station_directory(cur) if not keyword else {}
    return {
        "query": keyword,
        "stations": stations,
        "station_items": station_items,
        "hot_cities": hot_cities,
        "station_directory": station_directory,
        "count": len(stations),
    }, 200


def tool_parse_ai_filter(payload=None):
    # 内部工具：把自然语言转换成结构化筛选规则；没有 prompt 时返回空规则。
    payload = payload or {}
    prompt = (payload.get("prompt") or payload.get("ai_prompt") or "").strip()
    plan = ai_filter_plan_from_deepseek(prompt) if prompt else default_ai_filter_plan()
    return {"prompt": prompt, "ai_filter_plan": plan}, 200


def call_internal_tool(name, payload=None):
    # 内部工具统一入口：
    # 负责按名称调度工具，并统一返回 (payload, status_code)。
    # 主要分支：
    # - 工具不存在：返回 404。
    # - 工具正常返回元组：直接透传。
    # - 工具只返回 payload：补 200 状态。
    # - 工具异常：返回 500，避免 Flask 路由直接崩溃。
    tool = INTERNAL_TOOL_REGISTRY.get(name)
    # 分支：工具名未注册。
    if not tool:
        return {"error": f"Unknown internal tool: {name}"}, 404
    try:
        result = tool["handler"](payload or {})
        # 分支：工具自己已经给出状态码。
        if isinstance(result, tuple) and len(result) == 2:
            return result
        # 分支：普通工具只返回数据，由统一入口补 200。
        return result, 200
    except Exception as exc:
        # 分支：工具内部异常，转换成可读错误响应。
        return {"error": f"{name} failed: {type(exc).__name__}", "detail": str(exc)}, 500


def validate_route_query_args(args, diagnostics):
    # 查询参数校验模块：拦截缺少起终点、时间格式错误、换乘等待范围错误。
    # 分支：每一种错误都返回明确中文提示，不进入数据库搜索。
    if not args["start"] or not args["end"]:
        return None, build_error_payload("\u8bf7\u8f93\u5165\u51fa\u53d1\u5730\u548c\u76ee\u7684\u5730\u3002", diagnostics, 400)

    earliest_minutes = parse_hhmm(args["earliest"])
    if earliest_minutes is None:
        return None, build_error_payload("\u6700\u65e9\u51fa\u53d1\u65f6\u95f4\u5fc5\u987b\u662f HH:MM \u683c\u5f0f\u3002", diagnostics, 400)
    if args["min_transfer"] > args["max_transfer"]:
        return None, build_error_payload("\u6700\u77ed\u6362\u4e58\u7b49\u5f85\u4e0d\u80fd\u5927\u4e8e\u6700\u957f\u6362\u4e58\u7b49\u5f85\u3002", diagnostics, 400)

    return earliest_minutes, None


def load_route_query_context(schedule_cur, base_cur, args, diagnostics):
    # 查询上下文加载模块：
    # 负责确认日期可用，并把用户输入的城市/车站匹配成真实站点集合。
    # 主要分支：
    # - 无未来日期：说明时刻表不可用。
    # - 日期不在可用列表：拒绝查询。
    # - 起点/终点无匹配：给出对应错误。
    requested_date = args["date"]
    if requested_date:
        if requested_date < datetime.now().date().isoformat() or not schedule_date_has_rows(schedule_cur, requested_date):
            return None, build_error_payload(f"日期 {requested_date} 没有可用时刻表。", diagnostics, 400)
        dates = [requested_date]
    else:
        dates = filter_future_schedule_dates(get_available_schedule_dates(schedule_cur))
    if not dates:
        return None, build_error_payload("train_schedule \u4e2d\u6ca1\u6709\u53ef\u7528\u7684\u672a\u6765\u65e5\u671f\u65f6\u523b\u8868\u3002", diagnostics, 500)

    depart_date = requested_date or dates[-1]
    if depart_date not in dates:
        return None, build_error_payload(f"\u65e5\u671f {depart_date} \u6ca1\u6709\u53ef\u7528\u65f6\u523b\u8868\u3002", diagnostics, 400)

    all_start_stations = get_station_matches(base_cur, args["start"])
    all_end_stations = get_station_matches(base_cur, args["end"])
    if not all_start_stations:
        return None, build_error_payload(f"\u6ca1\u6709\u5339\u914d\u5230\u51fa\u53d1\u5730\uff1a{args['start']}", diagnostics, 400)
    if not all_end_stations:
        return None, build_error_payload(f"\u6ca1\u6709\u5339\u914d\u5230\u76ee\u7684\u5730\uff1a{args['end']}", diagnostics, 400)

    start_stations = all_start_stations
    end_stations = all_end_stations
    if args.get("start_station_filter_present"):
        selected = set(args.get("start_station_filter") or [])
        if not selected:
            return None, build_error_payload("请至少选择一个起点站。", diagnostics, 400)
        start_stations = [station for station in all_start_stations if station in selected]
        if not start_stations:
            return None, build_error_payload("勾选的起点站不在当前起点匹配结果中。", diagnostics, 400)
    if args.get("end_station_filter_present"):
        selected = set(args.get("end_station_filter") or [])
        if not selected:
            return None, build_error_payload("请至少选择一个终点站。", diagnostics, 400)
        end_stations = [station for station in all_end_stations if station in selected]
        if not end_stations:
            return None, build_error_payload("勾选的终点站不在当前终点匹配结果中。", diagnostics, 400)

    return {
        "dates": dates,
        "depart_date": depart_date,
        "all_start_stations": all_start_stations,
        "all_end_stations": all_end_stations,
        "start_stations": start_stations,
        "end_stations": end_stations,
    }, None


def run_candidate_route_search_tool(schedule_cur, args, context, earliest_minutes):
    # 候选路线搜索模块：
    # 负责按表单固定条件生成真实候选路线。
    # 主要分支：
    # - 有 AI prompt：先扩大候选池，后续由规则筛选。
    # - 最大换乘 <= 2：走 SQL 加速搜索路径。
    # - 最大换乘 > 2：SQL 保底 0-2 次路线，再合并多层图搜索结果。
    depart_date = context["depart_date"]
    start_stations = context["start_stations"]
    end_stations = context["end_stations"]
    raw_route_cap = MAX_RAW_ROUTE_CAP
    search_breakdown = {}
    page_end = min(MAX_LIMIT, args.get("offset", 0) + args["limit"])
    if args.get("prefetch_all"):
        search_limit = raw_route_cap
    else:
        search_limit = raw_route_cap if args["ai_prompt"] else page_end

    if args["max_transfers"] <= 2:
        # 分支：直达/一次/二次换乘，使用数据库定向搜索。
        _, stops_table = schedule_table_names(depart_date)
        schedule_cur.execute(
            f"SELECT COUNT(*) AS count FROM {safe_identifier(stops_table)} WHERE depart_date = %s",
            (depart_date,),
        )
        segment_count = schedule_cur.fetchone()["count"]
        routes, total_found = search_directed_routes(
            cur=schedule_cur,
            depart_date=depart_date,
            start_stations=start_stations,
            end_stations=end_stations,
            max_transfers=args["max_transfers"],
            earliest_minutes=earliest_minutes,
            limit=search_limit,
            max_total_minutes=args["max_total_hours"] * 60,
            min_transfer_minutes=args["min_transfer"],
            max_transfer_minutes=args["max_transfer"],
            raw_route_cap=raw_route_cap,
            search_timings=search_breakdown,
        )
    else:
        # 分支：三次及以上换乘，先保留 0-2 次 SQL 结果，再合并图搜索结果。
        # 这样“最大换乘次数”作为上限时，增大上限不会丢失低换乘路线。
        _, stops_table = schedule_table_names(depart_date)
        schedule_cur.execute(
            f"SELECT COUNT(*) AS count FROM {safe_identifier(stops_table)} WHERE depart_date = %s",
            (depart_date,),
        )
        segment_count = schedule_cur.fetchone()["count"]
        directed_routes, _ = search_directed_routes(
            cur=schedule_cur,
            depart_date=depart_date,
            start_stations=start_stations,
            end_stations=end_stations,
            max_transfers=2,
            earliest_minutes=earliest_minutes,
            limit=search_limit,
            max_total_minutes=args["max_total_hours"] * 60,
            min_transfer_minutes=args["min_transfer"],
            max_transfer_minutes=args["max_transfer"],
            raw_route_cap=raw_route_cap,
            search_timings=search_breakdown,
        )
        graph_load_started = time.perf_counter()
        segments_by_station, segment_count = load_segments(schedule_cur, depart_date)
        search_breakdown["graph_load"] = round((time.perf_counter() - graph_load_started) * 1000, 1)
        graph_search_started = time.perf_counter()
        graph_routes, _ = search_routes(
            segments_by_station=segments_by_station,
            start_stations=start_stations,
            end_stations=end_stations,
            max_transfers=args["max_transfers"],
            min_transfer_minutes=args["min_transfer"],
            max_transfer_minutes=args["max_transfer"],
            earliest_minutes=earliest_minutes,
            limit=search_limit,
            beam_per_station=DEFAULT_BEAM_PER_STATION,
            max_states_per_layer=DEFAULT_MAX_STATES_PER_LAYER,
            max_total_minutes=args["max_total_hours"] * 60,
            raw_route_cap=raw_route_cap,
        )
        search_breakdown["graph_search"] = round((time.perf_counter() - graph_search_started) * 1000, 1)
        graph_merge_started = time.perf_counter()
        routes, total_found = combine_serialized_routes([directed_routes, graph_routes], search_limit)
        search_breakdown["graph_merge"] = round((time.perf_counter() - graph_merge_started) * 1000, 1)

    return {
        "routes": routes,
        "total_found": total_found,
        "segment_count": segment_count,
        "raw_route_cap": raw_route_cap,
        "search_limit": search_limit,
        "search_breakdown_ms": search_breakdown,
    }


def reconcile_ai_plan_with_form_constraints(ai_filter_plan, args, depart_date):
    # AI 二级筛选护栏：
    # 负责保证“筛选界面条件”始终是硬限制，AI 只能在表单候选路线内继续缩小范围。
    # 主要分支：
    # - AI 条件和表单硬条件互相矛盾：记录 conflict_requirements，后续不返回误导性路线。
    # - AI 条件试图放宽表单限制：移除这条 AI 条件，记录提示，但继续执行其他 AI 条件。
    # - AI 条件比表单更严格：保留，由 apply_filter_plan 做二级筛选。
    if not ai_filter_plan or ai_filter_plan.get("error"):
        return [], []

    filters = ai_filter_plan.get("filters") or {}
    conflicts = []
    ignored = []
    form_max_transfers = int(args["max_transfers"])
    form_min_transfer = int(args["min_transfer"])
    form_max_transfer = int(args["max_transfer"])
    form_max_total = int(args["max_total_hours"]) * 60
    form_earliest = parse_hhmm(args["earliest"])
    ai_depart_before = parse_hhmm(filters.get("depart_before"))

    # 分支一：AI 要求的最小换乘次数超过表单最大换乘次数，二者无法同时满足。
    if filters.get("min_transfers") is not None and int(filters["min_transfers"]) > form_max_transfers:
        conflicts.append(f"AI 要求至少换乘 {filters['min_transfers']} 次，但筛选界面最大换乘次数为 {form_max_transfers} 次。")

    # 分支二：AI 的“最多换乘”比表单更宽，不能放宽表单限制，只忽略 AI 这条。
    if filters.get("max_transfers") is not None and int(filters["max_transfers"]) > form_max_transfers:
        ignored.append(f"AI 要求最多换乘 {filters['max_transfers']} 次，但筛选界面已限定最多 {form_max_transfers} 次，本次仍按筛选界面执行。")
        filters["max_transfers"] = None

    # 分支三：AI 的最短等待超过表单最长等待，二者无法同时满足。
    if filters.get("min_transfer_minutes") is not None and int(filters["min_transfer_minutes"]) > form_max_transfer:
        conflicts.append(f"AI 要求换乘等待至少 {filters['min_transfer_minutes']} 分钟，但筛选界面最长换乘等待为 {form_max_transfer} 分钟。")

    # 分支四：AI 的最长等待小于表单最短等待，二者无法同时满足。
    if filters.get("max_transfer_minutes") is not None and int(filters["max_transfer_minutes"]) < form_min_transfer:
        conflicts.append(f"AI 要求换乘等待不超过 {filters['max_transfer_minutes']} 分钟，但筛选界面最短换乘等待为 {form_min_transfer} 分钟。")

    # 分支五：AI 试图把最短/最长换乘等待放宽到表单之外，忽略放宽部分。
    if filters.get("min_transfer_minutes") is not None and int(filters["min_transfer_minutes"]) < form_min_transfer:
        ignored.append(f"AI 要求换乘等待至少 {filters['min_transfer_minutes']} 分钟，但筛选界面已限定至少 {form_min_transfer} 分钟，本次仍按筛选界面执行。")
        filters["min_transfer_minutes"] = None
    if filters.get("max_transfer_minutes") is not None and int(filters["max_transfer_minutes"]) > form_max_transfer:
        ignored.append(f"AI 要求换乘等待不超过 {filters['max_transfer_minutes']} 分钟，但筛选界面已限定不超过 {form_max_transfer} 分钟，本次仍按筛选界面执行。")
        filters["max_transfer_minutes"] = None

    # 分支六：AI 最大总耗时比表单更宽，不能放宽表单限制；更严格则保留。
    if filters.get("max_total_minutes") is not None and int(filters["max_total_minutes"]) > form_max_total:
        ignored.append(f"AI 要求总耗时不超过 {filters['max_total_minutes']} 分钟，但筛选界面已限定不超过 {form_max_total} 分钟，本次仍按筛选界面执行。")
        filters["max_total_minutes"] = None

    # 分支七：AI 要求的出发截止时间早于表单最早出发时间，二者无法同时满足。
    if form_earliest is not None and ai_depart_before is not None and ai_depart_before < form_earliest:
        conflicts.append(f"AI 要求 {filters['depart_before']} 前出发，但筛选界面最早出发时间为 {args['earliest']}。")

    # 分支八：用户说“今天出发”时，日期仍以表单日期为准，不让 AI 改日期。
    if has_today_departure_request(args.get("ai_prompt")):
        ignored.append(f"AI 提到今天出发；实际出行日期以筛选界面选择的 {depart_date} 为准。")

    ai_filter_plan["filters"] = filters
    ai_filter_plan["conflict_requirements"] = conflicts
    ai_filter_plan["form_constraint_notes"] = ignored
    return conflicts, ignored


def apply_ai_filter_tool(routes, args, depart_date, diagnostics):
    # AI 规则筛选模块：
    # 负责让 AI 只解析自然语言规则，再由 Python 对候选路线执行确定性筛选。
    # 主要分支：
    # - 有路线且有 ai_prompt：调用 DeepSeek 解析规则。
    # - DeepSeek 失败：保留普通候选路线并提示错误。
    # - DeepSeek 成功：执行 apply_filter_plan。
    # - 无 ai_prompt：只按 limit 截取普通搜索结果。
    ai_filter_plan = None
    applied_filters = []
    unsupported_requirements = []
    conflict_requirements = []
    form_constraint_notes = []
    final_limit = MAX_LIMIT if args.get("prefetch_all") else args.get("offset", 0) + args["limit"]

    if routes and args["ai_prompt"]:
        # 分支：登录用户填写 AI 要求，进入 AI 规则解析。
        ai_filter_plan = ai_filter_plan_from_deepseek(args["ai_prompt"])
        if ai_filter_plan and ai_filter_plan.get("error"):
            # 分支：AI 调用失败，不误删路线。
            diagnostics.append(ai_filter_plan["error"])
            routes = routes[:final_limit]
        else:
            # 分支：AI 返回规则正常，先检查是否和表单硬条件冲突。
            conflict_requirements, form_constraint_notes = reconcile_ai_plan_with_form_constraints(ai_filter_plan, args, depart_date)
            if conflict_requirements:
                # 分支：AI 二级要求和筛选界面硬条件冲突，不返回不满足 AI 要求的路线。
                routes = []
            else:
                # 分支：AI 只在表单候选路线内继续筛选。
                routes, applied_filters = apply_filter_plan(routes, ai_filter_plan, final_limit)
            unsupported_requirements = ai_filter_plan.get("unsupported_requirements", []) if ai_filter_plan else []
            if ai_filter_plan and has_today_departure_request(args["ai_prompt"]):
                # 分支：用户自然语言强调“今天出发”，补充当前日期/时间筛选说明。
                ai_filter_plan["summary"] = "\u4f60\u8981\u6c42\u4eca\u5929\u51fa\u53d1\uff0c\u7cfb\u7edf\u4f1a\u5148\u5c0a\u91cd\u7b5b\u9009\u754c\u9762\u9009\u62e9\u7684\u51fa\u884c\u65e5\u671f\u548c\u6700\u65e9\u51fa\u53d1\u65f6\u95f4\u3002"
                if not conflict_requirements:
                    applied_filters.insert(0, f"\u51fa\u884c\u65e5\u671f\u4e3a {depart_date}\uff0c\u6700\u65e9\u51fa\u53d1\u4e0d\u65e9\u4e8e {args['earliest']}")
    else:
        # 分支：未填写 AI 或无候选路线，保持普通查询逻辑。
        routes = routes[:final_limit]

    return {
        "routes": routes,
        "ai_filter_plan": ai_filter_plan,
        "applied_filters": applied_filters,
        "unsupported_requirements": unsupported_requirements,
        "conflict_requirements": conflict_requirements,
        "form_constraint_notes": form_constraint_notes,
    }


def attach_route_details_tool(routes, depart_date):
    # 路线详情补充模块：只给最终返回路线加载停靠明细，避免给所有候选路线加载详情。
    if not routes:
        return routes
    with schedule_read_connection() as detail_conn:
        with detail_conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as detail_cur:
            return attach_route_stop_details(detail_cur, depart_date, routes)


def paginate_routes(routes, args):
    offset = args.get("offset", 0)
    limit = args["limit"]
    return routes[offset: offset + limit]


def booking_variant_payload(route, variant_index):
    legs = route.get("legs") or []
    transfers = [
        {
            "station": leg.get("from_station") or "",
            "wait_text": leg.get("wait_text") or "",
        }
        for leg in legs[1:]
    ]
    return {
        "variant_index": variant_index,
        "total_text": route.get("total_text") or "",
        "transfer_text": "、".join(
            f"{item['station']}换乘" for item in transfers if item.get("station")
        ),
        "wait_summary": "、".join(
            f"等{item['wait_text']}" for item in transfers if item.get("wait_text")
        ),
        "transfers": transfers,
        "legs": [
            {
                "train_code": leg.get("train_code"),
                "train_code_alias_text": leg.get("train_code_alias_text") or leg.get("train_code"),
                "train_code_aliases": leg.get("train_code_aliases") or [leg.get("train_code")],
                "train_identity": leg.get("train_identity"),
                "from_station": leg.get("from_station"),
                "to_station": leg.get("to_station"),
                "from_no": leg.get("from_no"),
                "to_no": leg.get("to_no"),
                "depart_time": leg.get("depart_time"),
                "arrive_time": leg.get("arrive_time"),
                "departure_day_offset": max(0, int(leg.get("depart_abs_real") or 0) // 1440),
                "wait_text": leg.get("wait_text") or "",
            }
            for leg in legs
        ],
    }


def route_display_group_key(route):
    # 展示分组键：同一组物理列车、同一实际出发/到达站和时刻的方案合并显示。
    # 中间换乘站刻意不参与分组，但会完整保留在 booking_variants 供后续查票使用。
    legs = route.get("legs") or []
    if not legs:
        return ()
    first_leg = legs[0]
    last_leg = legs[-1]
    train_chain = tuple(
        leg.get("train_identity")
        or leg.get("same_train_group_key")
        or leg.get("primary_train_code")
        or leg.get("train_code")
        for leg in legs
    )
    return (
        first_leg.get("from_station"),
        route.get("depart_abs"),
        last_leg.get("to_station"),
        route.get("arrive_abs"),
        train_chain,
    )


def route_display_sort_key(route):
    return (
        route.get("total_minutes", 0),
        route.get("transfers", 0),
        route.get("depart_abs", 0),
    )


def group_routes_for_display(routes):
    # 路线展示分组模块：
    # - 保留每个原始换乘方案的精确上下车站和等待时间。
    # - 首屏按相同列车组合合并，减少重复卡片和浏览器渲染量。
    # - 每组取总耗时最短的方案作为默认路线图，其他方案在详情中列出。
    groups = {}
    for route in routes:
        key = route_display_group_key(route)
        groups.setdefault(key, []).append(route)

    display_routes = []
    for variants in groups.values():
        sorted_variants = sorted(variants, key=route_display_sort_key)
        representative = dict(sorted_variants[0])
        representative["variant_count"] = len(sorted_variants)
        representative["booking_variants"] = [
            booking_variant_payload(variant, index + 1)
            for index, variant in enumerate(sorted_variants)
        ]
        display_routes.append(representative)
    return sorted(display_routes, key=route_display_sort_key)


def route_detail_payload(route):
    return {
        "legs": booking_variant_payload(route, 1)["legs"],
        "booking_variants": route.get("booking_variants") or [booking_variant_payload(route, 1)],
    }


def build_route_search_payload(args, context, search_result, ai_result, diagnostics, performance_timings=None):
    # API/页面返回值组装模块：
    # 负责把查询参数、匹配站点、候选数量、AI 结果、路线列表统一打包。
    # 主要分支：
    # - 无路线：加入放宽条件提示。
    # - 未登录传 AI prompt：加入登录后使用 AI 的提示。
    timings = performance_timings if performance_timings is not None else {}
    payload_started = time.perf_counter()
    raw_route_count = len(ai_result["routes"])
    grouping_started = time.perf_counter()
    all_page_routes = group_routes_for_display(ai_result["routes"])
    timings["display_grouping"] = round((time.perf_counter() - grouping_started) * 1000, 1)
    routes = paginate_routes(all_page_routes, args)
    for route in routes:
        route["detail_payload"] = route_detail_payload(route)
    if not routes:
        diagnostics.append("\u5f53\u524d\u6761\u4ef6\u4e0b\u6ca1\u6709\u627e\u5230\u7b26\u5408\u8981\u6c42\u7684\u8def\u7ebf\uff0c\u53ef\u5c1d\u8bd5\u653e\u5bbd\u6362\u4e58\u6b21\u6570\u3001\u7b49\u5f85\u65f6\u95f4\u6216\u603b\u8017\u65f6\u3002")
    # 分支：未登录用户绕过前端提交 ai_prompt，后端已忽略并提示。
    if args.get("blocked_ai_prompt"):
        diagnostics.insert(0, "AI 助手需要登录后使用，本次已按普通条件查询路线。")

    total_found = len(all_page_routes) if args.get("prefetch_all") else search_result["total_found"]
    payload = {
        "query": args,
        "form_query": args,
        "ai_filter_plan": ai_result["ai_filter_plan"],
        "ai_review": ai_result["ai_filter_plan"],
        "applied_filters": ai_result["applied_filters"],
        "unsupported_requirements": ai_result["unsupported_requirements"],
        "conflict_requirements": ai_result.get("conflict_requirements", []),
        "form_constraint_notes": ai_result.get("form_constraint_notes", []),
        "depart_date": context["depart_date"],
        "all_start_stations": context.get("all_start_stations", context["start_stations"]),
        "all_end_stations": context.get("all_end_stations", context["end_stations"]),
        "start_stations": context["start_stations"],
        "end_stations": context["end_stations"],
        "start_station_count": len(context.get("all_start_stations", context["start_stations"])),
        "end_station_count": len(context.get("all_end_stations", context["end_stations"])),
        "selected_start_station_count": len(context["start_stations"]),
        "selected_end_station_count": len(context["end_stations"]),
        "segment_count": search_result["segment_count"],
        "total_found": total_found,
        "raw_route_count": raw_route_count,
        "returned_count": args.get("offset", 0) + len(routes),
        "batch_count": len(routes),
        "offset": args.get("offset", 0),
        "page_size": args["limit"],
        "has_more": args.get("offset", 0) + len(routes) < total_found,
        "routes": routes,
        "_all_routes": all_page_routes,
        "diagnostics": diagnostics,
    }
    timings["payload_assembly"] = round((time.perf_counter() - payload_started) * 1000, 1)
    payload["performance_timings_ms"] = timings
    return payload


def build_pending_result_shell(args, dates):
    diagnostics = []
    fallback_context = {
        "depart_date": args["date"] or (dates[-1] if dates else ""),
        "all_start_stations": [],
        "all_end_stations": [],
        "start_stations": [],
        "end_stations": [],
    }
    try:
        with schedule_read_connection() as schedule_conn, base_read_connection() as base_conn:
            with schedule_conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as schedule_cur, \
                    base_conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as base_cur:
                context, context_error = load_route_query_context(schedule_cur, base_cur, args, diagnostics)
                if context_error:
                    context = fallback_context
                else:
                    fallback_context = context
    except psycopg2.Error:
        context = fallback_context

    return {
        "query": args,
        "form_query": args,
        "ai_filter_plan": None,
        "ai_review": None,
        "applied_filters": [],
        "unsupported_requirements": [],
        "conflict_requirements": [],
        "form_constraint_notes": [],
        "depart_date": context["depart_date"],
        "all_start_stations": context.get("all_start_stations", context["start_stations"]),
        "all_end_stations": context.get("all_end_stations", context["end_stations"]),
        "start_stations": context["start_stations"],
        "end_stations": context["end_stations"],
        "start_station_count": len(context.get("all_start_stations", context["start_stations"])),
        "end_station_count": len(context.get("all_end_stations", context["end_stations"])),
        "selected_start_station_count": len(context["start_stations"]),
        "selected_end_station_count": len(context["end_stations"]),
        "segment_count": 0,
        "total_found": 0,
        "returned_count": 0,
        "batch_count": 0,
        "offset": 0,
        "page_size": args["limit"],
        "has_more": False,
        "routes": [],
        "diagnostics": [],
        "is_pending": True,
    }


def route_search_tool(args):
    # 完整路线查询工具：
    # 串联“参数校验 -> 上下文加载 -> 候选搜索 -> AI 规则筛选 -> 详情补充 -> 结果组装”。
    # 这是 /api/search 和首页查询共同使用的主流程。
    search_started = time.perf_counter()
    timings = {}
    diagnostics = []
    validation_started = time.perf_counter()
    earliest_minutes, validation_error = validate_route_query_args(args, diagnostics)
    timings["validation"] = round((time.perf_counter() - validation_started) * 1000, 1)
    # 分支：基础参数不合法，提前返回错误。
    if validation_error:
        return validation_error

    # 分支：参数合法，打开 schedule/base 两个数据库执行查询。
    database_context_started = time.perf_counter()
    with schedule_read_connection() as schedule_conn, base_read_connection() as base_conn:
        with schedule_conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as schedule_cur, \
                base_conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as base_cur:
            context, context_error = load_route_query_context(schedule_cur, base_cur, args, diagnostics)
            timings["database_context"] = round((time.perf_counter() - database_context_started) * 1000, 1)
            # 分支：日期或站点匹配失败，提前返回错误。
            if context_error:
                return context_error
            candidate_search_started = time.perf_counter()
            search_result = run_candidate_route_search_tool(schedule_cur, args, context, earliest_minutes)
            timings["candidate_search"] = round((time.perf_counter() - candidate_search_started) * 1000, 1)
            timings.update(search_result.get("search_breakdown_ms") or {})

    ai_filter_started = time.perf_counter()
    ai_result = apply_ai_filter_tool(search_result["routes"], args, context["depart_date"], diagnostics)
    timings["ai_filter"] = round((time.perf_counter() - ai_filter_started) * 1000, 1)
    payload = build_route_search_payload(
        args,
        context,
        search_result,
        ai_result,
        diagnostics,
        performance_timings=timings,
    )
    timings["total"] = round((time.perf_counter() - search_started) * 1000, 1)
    return payload, 200


def tool_search_routes(payload=None):
    payload = payload or {}
    args = normalize_route_query_args(payload)
    if payload.get("prefetch_all"):
        args["prefetch_all"] = True
    return route_search_tool(args)


def normalize_ticket_tool_payload(payload):
    # Ticket request validation module:
    # The browser may submit station names and train identities only. Station
    # telecodes are always resolved from the trusted local station database.
    payload = payload or {}
    date_text = str(payload.get("depart_date") or "").strip()
    try:
        depart_date = datetime.strptime(date_text, "%Y-%m-%d").date()
    except ValueError:
        return None, "出行日期格式不正确"

    today = datetime.now(SHANGHAI_TIMEZONE).date()
    if depart_date < today or depart_date > today + timedelta(days=31):
        return None, "票务查询日期超出可查询范围"

    raw_routes = payload.get("routes")
    if not isinstance(raw_routes, list) or not 1 <= len(raw_routes) <= 10:
        return None, "每次只能查询1至10个精确乘车方案"

    normalized_routes = []
    station_names = set()
    route_ids = set()
    total_legs = 0
    for route_index, raw_route in enumerate(raw_routes):
        if not isinstance(raw_route, dict):
            return None, "路线票务参数不正确"
        route_id = str(raw_route.get("route_id") or f"route-{route_index + 1}").strip()[:80]
        if not re.fullmatch(r"[A-Za-z0-9_.:-]+", route_id) or route_id in route_ids:
            return None, "路线标识不正确"
        route_ids.add(route_id)
        raw_legs = raw_route.get("legs")
        if not isinstance(raw_legs, list) or not 1 <= len(raw_legs) <= 5:
            return None, "每条路线必须包含1至5个乘车区间"
        total_legs += len(raw_legs)
        if total_legs > 20:
            return None, "单次票务查询区间过多"

        legs = []
        for raw_leg in raw_legs:
            if not isinstance(raw_leg, dict):
                return None, "乘车区间参数不正确"
            from_station = str(raw_leg.get("from_station") or "").strip()
            to_station = str(raw_leg.get("to_station") or "").strip()
            if not from_station or not to_station or from_station == to_station:
                return None, "乘车区间站点不正确"
            if len(from_station) > 40 or len(to_station) > 40:
                return None, "车站名称过长"
            station_names.update((from_station, to_station))

            try:
                day_offset = int(raw_leg.get("departure_day_offset") or 0)
            except (TypeError, ValueError):
                return None, "跨日参数不正确"
            if not 0 <= day_offset <= 4:
                return None, "跨日参数超出范围"
            travel_date = depart_date + timedelta(days=day_offset)
            if travel_date > today + timedelta(days=31):
                return None, "中转区间日期超出可查询范围"

            train_code = canonical_code(raw_leg.get("train_code"))
            aliases = raw_leg.get("train_code_aliases")
            if not isinstance(aliases, list):
                aliases = str(raw_leg.get("train_code_alias_text") or train_code).split("/")
            cleaned_aliases = []
            for alias in aliases[:8]:
                code = canonical_code(alias)
                if code and re.fullmatch(r"[A-Z0-9]{1,16}", code) and code not in cleaned_aliases:
                    cleaned_aliases.append(code)
            if train_code and train_code not in cleaned_aliases:
                cleaned_aliases.insert(0, train_code)
            train_identity_value = str(raw_leg.get("train_identity") or "").strip()[:128]
            depart_time = str(raw_leg.get("depart_time") or "").strip()
            if depart_time and parse_hhmm(depart_time) is None:
                return None, "车次出发时间不正确"
            if not train_identity_value and not cleaned_aliases:
                return None, "车次身份参数缺失"

            legs.append(
                {
                    "train_code": train_code,
                    "train_code_aliases": cleaned_aliases,
                    "train_identity": train_identity_value,
                    "from_station": from_station,
                    "to_station": to_station,
                    "depart_time": depart_time,
                    "travel_date": travel_date.isoformat(),
                }
            )
        normalized_routes.append({"route_id": route_id, "legs": legs})

    with base_read_connection() as conn:
        with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
            cur.execute(
                f"""
                SELECT station_name, UPPER(tele_code) AS tele_code
                  FROM {safe_identifier(STATIONS_TABLE)}
                 WHERE station_name = ANY(%s)
                   AND tele_code IS NOT NULL
                   AND tele_code <> ''
                """,
                (list(station_names),),
            )
            station_codes = {row["station_name"]: row["tele_code"] for row in cur.fetchall()}

    missing_stations = sorted(station_names - set(station_codes))
    if missing_stations:
        return None, f"缺少车站电报码：{'、'.join(missing_stations[:4])}"
    for route in normalized_routes:
        for leg in route["legs"]:
            leg["from_code"] = station_codes[leg["from_station"]]
            leg["to_code"] = station_codes[leg["to_station"]]
    return normalized_routes, None


def tool_ticket_availability(payload=None):
    # Real-time ticket tool:
    # Validates a small visible-route batch, resolves trusted telecodes, then
    # queries live inventory and prices without blocking the route search API.
    started = time.perf_counter()
    routes, error = normalize_ticket_tool_payload(payload)
    if error:
        return {"error": error}, 400
    try:
        available_only_prices = str((payload or {}).get("available_only") or "").strip().lower() in (
            "1", "true", "yes", "on"
        )
        result = query_ticket_routes(routes, available_only_prices=available_only_prices)
    except TicketProviderError as exc:
        return {"error": str(exc), "provider": "中国铁路12306"}, 503
    result["elapsed_ms"] = round((time.perf_counter() - started) * 1000, 1)
    return result, 200


def ticket_rate_limit_allowed(client_key):
    now = time.monotonic()
    window_start = now - 60
    with TICKET_RATE_LIMIT_LOCK:
        recent = [stamp for stamp in TICKET_RATE_LIMIT_BUCKETS.get(client_key, []) if stamp >= window_start]
        if len(recent) >= TICKET_RATE_LIMIT_PER_MINUTE:
            TICKET_RATE_LIMIT_BUCKETS[client_key] = recent
            return False
        recent.append(now)
        TICKET_RATE_LIMIT_BUCKETS[client_key] = recent
        if len(TICKET_RATE_LIMIT_BUCKETS) > 5000:
            stale_keys = [
                key for key, stamps in TICKET_RATE_LIMIT_BUCKETS.items()
                if not stamps or stamps[-1] < window_start
            ]
            for key in stale_keys[:1000]:
                TICKET_RATE_LIMIT_BUCKETS.pop(key, None)
        return True


def ticket_client_key():
    # Only trust X-Forwarded-For when Flask is reached through a configured
    # reverse proxy. Direct clients cannot choose a different rate-limit key.
    remote_addr = str(request.remote_addr or "unknown").strip()
    if remote_addr in TICKET_TRUSTED_PROXY_IPS:
        forwarded_for = str(request.headers.get("X-Forwarded-For") or "").split(",", 1)[0].strip()
        if forwarded_for:
            return forwarded_for
    return remote_addr


INTERNAL_TOOL_REGISTRY = {
    "available_dates": {
        "handler": tool_available_dates,
        "description": "List schedule dates from today onward.",
    },
    "match_stations": {
        "handler": tool_match_stations,
        "description": "Find station or city matches from train_station_base.stations_55.",
    },
    "parse_ai_filter": {
        "handler": tool_parse_ai_filter,
        "description": "Convert natural-language route preferences into a normalized filter plan.",
    },
    "search_routes": {
        "handler": tool_search_routes,
        "description": "Run station matching, candidate route search, AI filter parsing, deterministic filtering, and detail attachment.",
    },
    "ticket_availability": {
        "handler": tool_ticket_availability,
        "description": "Query live sellable train codes, seat inventory, and ticket prices for visible route legs.",
    },
}


@app.cli.command("ensure-indexes")
@click.option("--dry-run", is_flag=True, help="Print planned index maintenance SQL without changing the database.")
@click.option("--all-dates", is_flag=True, help="Also maintain indexes for historical schedule tables.")
def ensure_indexes_command(dry_run, all_dates):
    # CLI maintenance: run after importing new daily schedule tables to make route queries faster.
    from db_index_maintenance import ensure_all_indexes, print_results

    print_results(ensure_all_indexes(dry_run=dry_run, future_only=not all_dates))


def perform_search(args):
    return call_internal_tool("search_routes", args)


def frontend_datetime(value):
    return value.strftime("%Y-%m-%d %H:%M") if value else None


def frontend_urls(next_url=None):
    next_url = next_url if next_url is not None else request.full_path
    return {
        "home": url_for("index"),
        "results": url_for("results"),
        "login": url_for("login", next=next_url),
        "register": url_for("register", next=next_url),
        "logout": url_for("logout"),
        "adminUsers": url_for("admin_users"),
    }


def render_react_page(page, document_title, body_class="", user=None, next_url=None, **data):
    bootstrap = {
        "page": page,
        "documentTitle": document_title,
        "bodyClass": body_class,
        "currentUser": {"username": user["username"]} if user else None,
        "isAdmin": is_admin_user(user),
        "urls": frontend_urls(next_url),
        "assets": {
            "legacyJs": (
                url_for("static", filename="trainseek.js", v="20260718-ui1")
                if page in ("home", "results")
                else None
            ),
        },
        **data,
    }
    return render_template(
        "react_app.html",
        bootstrap=bootstrap,
        body_class=body_class,
        document_title=document_title,
    )


@app.route("/", methods=["GET"])
def index():
    # ??????????????????????????
    error = None
    try:
        date_payload, date_status = call_internal_tool("available_dates")
        if date_status != 200:
            raise RuntimeError(date_payload.get("error", "date tool failed"))
        dates = date_payload["dates"]
    except Exception as exc:
        dates = []
        error = f"????????{exc}"

    return render_react_page(
        "home",
        APP_TITLE,
        body_class="home-body",
        user=current_user(),
        form=empty_form(dates),
        dates=dates,
        error=error,
    )


@app.route("/results", methods=["GET"])
def results():
    # ???????? GET ????????????????????????
    error = None
    result = None
    user = current_user()
    try:
        date_payload, date_status = call_internal_tool("available_dates")
        if date_status != 200:
            raise RuntimeError(date_payload.get("error", "date tool failed"))
        dates = date_payload["dates"]
    except Exception as exc:
        dates = []
        error = f"????????{exc}"

    form = empty_form(dates)
    autoload_results = False
    if request.args:
        form.update(request_args())
        form["ai_allowed"] = bool(user)
        form["offset"] = 0
        result = build_pending_result_shell(form, dates)
        autoload_results = True
    else:
        error = "????????????"

    dynamic_html = render_template("_result_dynamic.html", result=result, error=error)
    station_controls_html = render_template("_station_match_controls.html", result=result)
    return render_react_page(
        "results",
        APP_TITLE,
        body_class="results-body",
        user=user,
        form=form,
        dates=dates,
        dynamicHtml=dynamic_html,
        stationControlsHtml=station_controls_html,
        autoloadResults=autoload_results,
    )


@app.route("/login", methods=["GET", "POST"])
def login():
    # 登录路由：
    # GET 展示登录页，POST 校验账号密码并写入 session。
    # 主要分支：
    # - 账号不存在/密码错误：返回错误提示。
    # - 账号被禁用：拒绝登录。
    # - 登录成功：更新最后登录时间并跳回 next_url。
    error = None
    next_url = request.values.get("next") or url_for("index")
    if request.method == "POST":
        username = (request.form.get("username") or "").strip()
        password = request.form.get("password") or ""
        user = get_user_by_username(username) if username else None
        # 分支：账号不存在或密码不匹配。
        if not user or not check_password_hash(user["password_hash"], password):
            error = "账号或密码错误。"
        # 分支：管理员禁用了该账号。
        elif not user["is_active"]:
            error = "该账号已被禁用，请联系管理员。"
        else:
            # 分支：认证成功，写入 session。
            update_last_login(user["id"])
            login_user(user)
            return redirect(next_url)
    return render_react_page(
        "auth",
        "登录 - TrainSeek",
        mode="login",
        error=error,
        nextUrl=next_url,
        next_url=next_url,
    )


@app.route("/register", methods=["GET", "POST"])
def register():
    # 注册路由：
    # GET 展示注册页，POST 创建普通用户并自动登录。
    # 主要分支：
    # - 账号/密码为空：提示补全。
    # - 账号过长或密码过短：提示格式问题。
    # - 账号重复：返回固定中文提示。
    # - 注册成功：直接登录并跳转。
    error = None
    next_url = request.values.get("next") or url_for("index")
    if request.method == "POST":
        username = (request.form.get("username") or "").strip()
        password = request.form.get("password") or ""
        # 分支：基础必填校验。
        if not username or not password:
            error = "请输入账号和密码。"
        # 分支：账号长度限制，避免异常长字符串入库。
        elif len(username) > 64:
            error = "账号名称不能超过 64 个字符。"
        # 分支：密码最小长度限制。
        elif len(password) < 6:
            error = "密码至少需要 6 位。"
        else:
            # 分支：创建成功就自动登录；重复账号会由 create_user 返回错误。
            user, error = create_user(username, password)
            if user:
                login_user(user)
                return redirect(next_url)
    return render_react_page(
        "auth",
        "注册 - TrainSeek",
        mode="register",
        error=error,
        nextUrl=next_url,
        next_url=next_url,
    )


@app.route("/logout", methods=["POST"])
def logout():
    # 退出登录路由：清空 session 后回到首页。
    session.clear()
    return redirect(url_for("index"))


@app.route("/admin/users", methods=["GET"])
def admin_users():
    # 管理员用户列表：
    # 只允许管理员访问，展示用户基础信息和启用状态，不展示密码哈希。
    user = current_user()
    # 分支：非管理员直接 403。
    if not is_admin_user(user):
        abort(403)
    message = request.args.get("message")
    users = [
        {
            "id": item["id"],
            "username": item["username"],
            "role": item["role"],
            "is_active": item["is_active"],
            "created_at": frontend_datetime(item.get("created_at")),
            "last_login_at": frontend_datetime(item.get("last_login_at")),
            "toggle_url": url_for("admin_toggle_user", user_id=item["id"]),
        }
        for item in list_manage_users()
    ]
    return render_react_page(
        "adminUsers",
        "用户管理 - TrainSeek",
        user=user,
        users=users,
        message=message,
    )


@app.route("/admin/users/<int:user_id>/toggle", methods=["POST"])
def admin_toggle_user(user_id):
    # 管理员启用/禁用用户：
    # 只允许管理员操作普通用户；管理员账号不能被禁用。
    user = current_user()
    # 分支：非管理员直接 403。
    if not is_admin_user(user):
        abort(403)
    ok, message = toggle_user_active(user_id, user["id"])
    return redirect(url_for("admin_users", message=message))


@app.route("/api/dates", methods=["GET"])
def api_dates():
    # API：返回今天及未来可用日期。
    payload, status = call_internal_tool("available_dates")
    return jsonify(payload), status


@app.route("/api/stations", methods=["GET"])
def api_stations():
    # API：按关键词匹配车站，供前端联想或外部调用。
    payload, status = call_internal_tool(
        "match_stations",
        {"q": request.args.get("q", ""), "limit": request.args.get("limit")},
    )
    return jsonify(payload), status


@app.route("/api/search", methods=["GET"])
def api_search():
    # API：路线查询。
    # 分支：登录用户允许 ai_prompt 生效；未登录用户即使传 ai_prompt 也会被忽略。
    args = request_args()
    args["ai_allowed"] = bool(current_user())
    payload, status = perform_search(args)
    response = jsonify(public_search_payload(payload))
    response.status_code = status
    return attach_server_timing(response, payload)


@app.route("/api/search_fragment", methods=["GET"])
def api_search_fragment():
    # API: return only the result-list HTML so date switches do not reload the full page.
    args = request_args()
    args["ai_allowed"] = bool(current_user())
    args["offset"] = 0
    args["prefetch_all"] = True
    payload, status = perform_search(args)
    if status == 200:
        search_id = store_search_cache(payload)
        payload["search_id"] = search_id
        html = render_template("_result_dynamic.html", result=payload, error=None)
        station_controls_html = render_template("_station_match_controls.html", result=payload)
        response = jsonify(
            {
                "ok": True,
                "html": html,
                "station_controls_html": station_controls_html,
                "returned_count": payload.get("returned_count", 0),
                "total_found": payload.get("total_found", 0),
                "raw_route_count": payload.get("raw_route_count", 0),
                "has_more": payload.get("has_more", False),
                "search_id": search_id,
                "depart_date": payload.get("depart_date"),
                "performance_timings_ms": payload.get("performance_timings_ms", {}),
            }
        )
        return attach_server_timing(response, payload)
    error = payload.get("error", "search failed")
    html = render_template("_result_dynamic.html", result=None, error=error)
    return jsonify({"ok": False, "html": html, "error": error}), status


@app.route("/api/search_more", methods=["GET"])
def api_search_more():
    # API: return only the next batch of route cards for the "load more" button.
    args = request_args()
    args["ai_allowed"] = bool(current_user())
    search_id = request.values.get("search_id") or ""
    payload = build_cached_search_payload(search_id, args)
    status = 200 if payload else None
    if payload is None:
        args["prefetch_all"] = True
        payload, status = perform_search(args)
        search_id = store_search_cache(payload)
        payload["search_id"] = search_id
    if status == 200:
        cards_html = render_template("_route_cards.html", result=payload)
        status_html = render_template("_result_status.html", result=payload)
        footer_html = render_template("_result_pager.html", result=payload)
        return jsonify(
            {
                "ok": True,
                "html": cards_html,
                "status_html": status_html,
                "footer_html": footer_html,
                "returned_count": payload.get("returned_count", 0),
                "total_found": payload.get("total_found", 0),
                "raw_route_count": payload.get("raw_route_count", 0),
                "has_more": payload.get("has_more", False),
                "search_id": search_id,
            }
        )
    return jsonify({"ok": False, "error": payload.get("error", "search failed")}), status


@app.route("/api/route_detail", methods=["POST"])
def api_route_detail():
    # API: lazily build one route detail map when the user expands a route card.
    data = request.get_json(silent=True) or {}
    depart_date = str(data.get("depart_date") or "").strip()
    route = data.get("route")
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", depart_date) or not isinstance(route, dict):
        return jsonify({"ok": False, "error": "invalid route detail request"}), 400

    with schedule_read_connection() as conn:
        with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
            dates = filter_future_schedule_dates(get_available_schedule_dates(cur))
    if depart_date not in dates:
        return jsonify({"ok": False, "error": "date is not available"}), 400

    detailed_routes = attach_route_details_tool([route], depart_date)
    detail = detailed_routes[0].get("route_detail") if detailed_routes else None
    html = render_template(
        "_route_detail.html",
        detail=detail,
        booking_variants=route.get("booking_variants") or [],
    )
    return jsonify({"ok": True, "html": html})


@app.route("/api/tickets", methods=["POST"])
def api_tickets():
    # API: real-time ticket inventory and price for a small visible-card batch.
    # This endpoint is public like normal route search, but is rate-limited and
    # explicitly non-cacheable because inventory can change at any moment.
    client_key = ticket_client_key()
    if not ticket_rate_limit_allowed(client_key):
        response = jsonify({"error": "票务查询过于频繁，请稍后重试"})
        response.headers["Retry-After"] = "30"
        response.headers["Cache-Control"] = "no-store"
        return response, 429

    payload, status = call_internal_tool("ticket_availability", request.get_json(silent=True) or {})
    response = jsonify(payload)
    response.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
    response.headers["Pragma"] = "no-cache"
    return response, status


@app.route("/api/assistant", methods=["POST"])
def api_assistant():
    # API：单独解析 AI 筛选规则。
    # 分支：未登录返回 401；登录后调用 parse_ai_filter 内部工具。
    if not current_user():
        return jsonify({"error": "AI 助手需要登录后使用。"}), 401
    data = request.get_json(silent=True) or {}
    payload, status = call_internal_tool("parse_ai_filter", {"prompt": data.get("prompt") or ""})
    return jsonify(payload), status


if __name__ == "__main__":
    app.run(host="127.0.0.1", port=int(os.getenv("PORT", "5056")), debug=True)
