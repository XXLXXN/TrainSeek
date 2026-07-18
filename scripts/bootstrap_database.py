import argparse
import re
import sys
from datetime import date, datetime
from pathlib import Path

import psycopg2
import psycopg2.extras
import requests


ROOT_DIR = Path(__file__).resolve().parents[1]
DEFAULT_DATA_DIR = ROOT_DIR / "data_base"
STATION_SOURCE_URL = "https://kyfw.12306.cn/otn/resources/js/framework/station_name.js"

if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

TRAIN_COLUMNS = (
    "id",
    "train_code",
    "train_no",
    "train_type",
    "start_station",
    "end_station",
    "source_date",
    "active_date",
    "departure_time",
    "arrival_time",
    "running_time",
    "total_stops",
    "crawl_status",
    "discovered_by",
    "search_keyword",
    "raw_station_train_code",
    "same_train_group_key",
    "same_train_primary_code",
    "same_train_group_size",
    "same_train_match_rule",
    "updated_at",
)

STOP_COLUMNS = (
    "id",
    "train_code",
    "depart_date",
    "station_no",
    "station_name",
    "arrive_time",
    "start_time",
    "stopover_time",
    "running_time",
    "arrive_day_diff",
    "arrive_day_str",
    "train_class_name",
    "is_start",
    "is_end",
    "updated_at",
)

TRAIN_TABLE_SQL = """
CREATE TABLE {table_name} (
    id BIGINT,
    train_code TEXT NOT NULL,
    train_no TEXT,
    train_type TEXT,
    start_station TEXT,
    end_station TEXT,
    source_date DATE,
    active_date DATE,
    departure_time TEXT,
    arrival_time TEXT,
    running_time TEXT,
    total_stops INTEGER,
    crawl_status TEXT,
    discovered_by TEXT,
    search_keyword TEXT,
    raw_station_train_code TEXT,
    same_train_group_key TEXT,
    same_train_primary_code TEXT,
    same_train_group_size INTEGER,
    same_train_match_rule TEXT,
    updated_at TEXT
)
"""

STOP_TABLE_SQL = """
CREATE TABLE {table_name} (
    id BIGINT,
    train_code TEXT NOT NULL,
    depart_date DATE NOT NULL,
    station_no INTEGER NOT NULL,
    station_name TEXT NOT NULL,
    arrive_time TEXT,
    start_time TEXT,
    stopover_time TEXT,
    running_time TEXT,
    arrive_day_diff INTEGER,
    arrive_day_str TEXT,
    train_class_name TEXT,
    is_start BOOLEAN,
    is_end BOOLEAN,
    updated_at TEXT
)
"""


def parse_suffix(value):
    try:
        return datetime.strptime(value, "%Y%m%d").date()
    except ValueError as exc:
        raise argparse.ArgumentTypeError("date must use YYYYMMDD format") from exc


def discover_date_pairs(data_dir, from_date, to_date, all_dates):
    trains = {
        match.group(1): path
        for path in data_dir.glob("trains_*.csv")
        if (match := re.fullmatch(r"trains_(\d{8})\.csv", path.name))
    }
    stops = {
        match.group(1): path
        for path in data_dir.glob("train_stops_*.csv")
        if (match := re.fullmatch(r"train_stops_(\d{8})\.csv", path.name))
    }
    pairs = []
    for suffix in sorted(trains.keys() & stops.keys()):
        table_date = parse_suffix(suffix)
        if not all_dates and table_date < from_date:
            continue
        if to_date and table_date > to_date:
            continue
        pairs.append((suffix, trains[suffix], stops[suffix]))
    return pairs


def parse_station_directory(content):
    match = re.search(r"var\s+station_names\s*=\s*'([^']+)'", content)
    if not match:
        raise RuntimeError("12306 station directory format was not recognized")

    rows = []
    for raw_entry in match.group(1).split("@"):
        if not raw_entry:
            continue
        fields = raw_entry.split("|")
        if len(fields) < 8 or not fields[1].strip() or not fields[2].strip():
            continue
        station_index = int(fields[5]) if fields[5].isdigit() else None
        rows.append(
            (
                fields[1].strip(),
                fields[2].strip(),
                fields[3].strip().lower(),
                fields[4].strip().lower(),
                station_index,
                fields[7].strip() or fields[1].strip(),
                "",
            )
        )
    if len(rows) < 1000:
        raise RuntimeError(f"12306 station directory only contained {len(rows)} usable rows")
    return rows


def import_station_directory(conn, replace):
    response = requests.get(STATION_SOURCE_URL, timeout=30)
    response.raise_for_status()
    rows = parse_station_directory(response.content.decode("utf-8"))
    with conn.cursor() as cur:
        if replace:
            cur.execute("DROP TABLE IF EXISTS stations_55")
        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS stations_55 (
                id BIGSERIAL PRIMARY KEY,
                station_name TEXT NOT NULL,
                tele_code TEXT NOT NULL UNIQUE,
                station_pinyin TEXT,
                station_short_pinyin TEXT,
                station_index INTEGER,
                city_name TEXT,
                province TEXT
            )
            """
        )
        psycopg2.extras.execute_values(
            cur,
            """
            INSERT INTO stations_55 (
                station_name, tele_code, station_pinyin, station_short_pinyin,
                station_index, city_name, province
            ) VALUES %s
            ON CONFLICT (tele_code) DO UPDATE SET
                station_name = EXCLUDED.station_name,
                station_pinyin = EXCLUDED.station_pinyin,
                station_short_pinyin = EXCLUDED.station_short_pinyin,
                station_index = EXCLUDED.station_index,
                city_name = EXCLUDED.city_name,
                province = EXCLUDED.province
            """,
            rows,
            page_size=1000,
        )
    conn.commit()
    print(f"stations_55: imported {len(rows):,} official station rows", flush=True)


def import_csv_table(conn, table_name, schema_sql, columns, csv_path, replace):
    if not re.fullmatch(r"[a-z_]+\d{8}", table_name):
        raise ValueError(f"unsafe table name: {table_name}")

    with conn.cursor() as cur:
        cur.execute("SET datestyle TO 'ISO, DMY'")
        cur.execute("SELECT to_regclass(%s)", (f"public.{table_name}",))
        exists = bool(cur.fetchone()[0])
        if exists and replace:
            cur.execute(f"DROP TABLE {table_name}")
            exists = False
        if exists:
            cur.execute(f"SELECT COUNT(*) FROM {table_name}")
            existing_rows = cur.fetchone()[0]
            if existing_rows:
                print(f"{table_name}: kept existing {existing_rows:,} rows", flush=True)
                return existing_rows
            cur.execute(f"DROP TABLE {table_name}")

        cur.execute(schema_sql.format(table_name=table_name))
        column_sql = ", ".join(columns)
        with csv_path.open("r", encoding="utf-8-sig", newline="") as source:
            cur.copy_expert(
                f"COPY {table_name} ({column_sql}) FROM STDIN WITH (FORMAT CSV, HEADER TRUE)",
                source,
            )
        cur.execute(f"SELECT COUNT(*) FROM {table_name}")
        row_count = cur.fetchone()[0]
    conn.commit()
    print(f"{table_name}: imported {row_count:,} rows from {csv_path.name}", flush=True)
    return row_count


def verify_import(base_conn, schedule_conn, pairs):
    with base_conn.cursor() as cur:
        cur.execute("SELECT COUNT(*), COUNT(DISTINCT station_name) FROM stations_55")
        station_rows, station_names = cur.fetchone()

    with schedule_conn.cursor() as cur:
        cur.execute("SET datestyle TO 'ISO, DMY'")
        total_trains = 0
        total_stops = 0
        for suffix, _, _ in pairs:
            cur.execute(f"SELECT COUNT(*) FROM trains_{suffix}")
            total_trains += cur.fetchone()[0]
            cur.execute(f"SELECT COUNT(*) FROM train_stops_{suffix}")
            total_stops += cur.fetchone()[0]
        latest_suffix = pairs[-1][0]
        cur.execute(
            f"SELECT station_name FROM train_stops_{latest_suffix} "
            "WHERE station_name <> '' ORDER BY id LIMIT 3"
        )
        station_sample = [row[0] for row in cur.fetchall()]

    print(
        "verification: "
        f"stations={station_rows:,} rows/{station_names:,} names, "
        f"trains={total_trains:,}, stops={total_stops:,}, "
        f"sample={','.join(station_sample)}",
        flush=True,
    )


def main():
    parser = argparse.ArgumentParser(description="Build TrainSeek PostgreSQL tables from data_base CSV files.")
    parser.add_argument("--data-dir", type=Path, default=DEFAULT_DATA_DIR)
    parser.add_argument("--from-date", type=parse_suffix, default=date.today())
    parser.add_argument("--to-date", type=parse_suffix)
    parser.add_argument("--all-dates", action="store_true")
    parser.add_argument("--replace", action="store_true")
    args = parser.parse_args()

    data_dir = args.data_dir.resolve()
    if not data_dir.is_dir():
        parser.error(f"data directory does not exist: {data_dir}")
    pairs = discover_date_pairs(data_dir, args.from_date, args.to_date, args.all_dates)
    if not pairs:
        parser.error("no matching trains/train_stops CSV date pairs were found")

    from app import BASE_DB_CONFIG, MANAGE_DB_CONFIG, SCHEDULE_DB_CONFIG
    from app import ensure_manage_schema
    from db_index_maintenance import ensure_base_indexes, ensure_schedule_indexes, print_results

    print(
        f"selected {len(pairs)} date pairs: {pairs[0][0]} through {pairs[-1][0]}",
        flush=True,
    )
    with psycopg2.connect(**BASE_DB_CONFIG) as base_conn:
        import_station_directory(base_conn, args.replace)

    with psycopg2.connect(**SCHEDULE_DB_CONFIG) as schedule_conn:
        for suffix, trains_path, stops_path in pairs:
            import_csv_table(
                schedule_conn,
                f"trains_{suffix}",
                TRAIN_TABLE_SQL,
                TRAIN_COLUMNS,
                trains_path,
                args.replace,
            )
            import_csv_table(
                schedule_conn,
                f"train_stops_{suffix}",
                STOP_TABLE_SQL,
                STOP_COLUMNS,
                stops_path,
                args.replace,
            )

    ensure_manage_schema()
    with psycopg2.connect(**BASE_DB_CONFIG) as base_conn, psycopg2.connect(**SCHEDULE_DB_CONFIG) as schedule_conn:
        verify_import(base_conn, schedule_conn, pairs)

    index_results = []
    for suffix, _, _ in pairs:
        index_results.extend(
            ensure_schedule_indexes(future_only=False, target_date=suffix)
        )
    index_results.extend(ensure_base_indexes())
    print_results(index_results)
    with psycopg2.connect(**MANAGE_DB_CONFIG) as manage_conn:
        with manage_conn.cursor() as cur:
            cur.execute("SELECT COUNT(*) FROM users")
            print(f"trainseek_manage.users: ready ({cur.fetchone()[0]} users)", flush=True)


if __name__ == "__main__":
    main()
