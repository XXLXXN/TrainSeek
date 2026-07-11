import argparse
import re
import time
from datetime import datetime

import psycopg2

from app import STATIONS_TABLE, connect_base_db, connect_schedule_db, safe_identifier


DATE_TABLE_RE = re.compile(r"^(trains|train_stops)_(\d{8})$")


SCHEDULE_INDEX_RULES = {
    "train_stops": [
        ("depart_station_time_code_no", ("depart_date", "station_name", "start_time", "train_code", "station_no")),
        ("depart_station_code_no", ("depart_date", "station_name", "train_code", "station_no")),
        ("depart_code_no", ("depart_date", "train_code", "station_no")),
    ],
    "trains": [
        ("code", ("train_code",)),
        ("same_group", ("same_train_group_key",)),
        ("primary_code", ("same_train_primary_code",)),
    ],
}


BASE_INDEX_RULES = {
    STATIONS_TABLE: [
        ("station_name", ("station_name",)),
        ("city_name", ("city_name",)),
        ("station_pinyin", ("station_pinyin",)),
        ("station_short_pinyin", ("station_short_pinyin",)),
        ("directory_order", ("station_pinyin", "station_index", "station_name")),
    ]
}


def list_public_tables(cur, like_pattern=None):
    if like_pattern:
        cur.execute(
            """
            SELECT table_name
              FROM information_schema.tables
             WHERE table_schema = 'public'
               AND table_type = 'BASE TABLE'
               AND table_name LIKE %s
             ORDER BY table_name
            """,
            (like_pattern,),
        )
    else:
        cur.execute(
            """
            SELECT table_name
              FROM information_schema.tables
             WHERE table_schema = 'public'
               AND table_type = 'BASE TABLE'
             ORDER BY table_name
            """
        )
    return [row[0] for row in cur.fetchall()]


def table_columns(cur, table_name):
    cur.execute(
        """
        SELECT column_name
          FROM information_schema.columns
         WHERE table_schema = 'public'
           AND table_name = %s
        """,
        (table_name,),
    )
    return {row[0] for row in cur.fetchall()}


def index_name(table_name, rule_name):
    cleaned_table = re.sub(r"[^a-zA-Z0-9_]+", "_", table_name.lower())
    cleaned_rule = re.sub(r"[^a-zA-Z0-9_]+", "_", rule_name.lower())
    return f"idx_{cleaned_table}_{cleaned_rule}"[:60]


def create_index(cur, table_name, rule_name, columns, dry_run=False):
    existing_columns = table_columns(cur, table_name)
    missing = [column for column in columns if column not in existing_columns]
    if missing:
        return {
            "table": table_name,
            "index": index_name(table_name, rule_name),
            "status": "skipped",
            "reason": f"missing columns: {', '.join(missing)}",
        }

    safe_table = safe_identifier(table_name)
    safe_index = safe_identifier(index_name(table_name, rule_name))
    safe_columns = ", ".join(safe_identifier(column) for column in columns)
    sql = f"CREATE INDEX CONCURRENTLY IF NOT EXISTS {safe_index} ON {safe_table} ({safe_columns})"
    if dry_run:
        return {"table": table_name, "index": index_name(table_name, rule_name), "status": "dry-run", "sql": sql}

    started = time.perf_counter()
    cur.execute(sql)
    return {
        "table": table_name,
        "index": index_name(table_name, rule_name),
        "status": "ok",
        "seconds": round(time.perf_counter() - started, 3),
    }


def analyze_table(cur, table_name, dry_run=False):
    sql = f"ANALYZE {safe_identifier(table_name)}"
    if dry_run:
        return {"table": table_name, "status": "dry-run", "sql": sql}
    started = time.perf_counter()
    cur.execute(sql)
    return {"table": table_name, "status": "ok", "seconds": round(time.perf_counter() - started, 3)}


def ensure_schedule_indexes(dry_run=False, future_only=True, target_date=None):
    results = []
    today_suffix = datetime.now().strftime("%Y%m%d")
    conn = connect_schedule_db()
    try:
        conn.autocommit = True
        with conn.cursor() as cur:
            tables = list_public_tables(cur, "train%_%")
            for table_name in tables:
                match = DATE_TABLE_RE.fullmatch(table_name)
                if not match:
                    continue
                table_kind = match.group(1)
                table_date_suffix = match.group(2)
                if target_date and table_date_suffix != target_date:
                    continue
                if future_only and table_date_suffix < today_suffix:
                    continue
                for rule_name, columns in SCHEDULE_INDEX_RULES.get(table_kind, []):
                    results.append(create_index(cur, table_name, rule_name, columns, dry_run=dry_run))
                results.append(analyze_table(cur, table_name, dry_run=dry_run))
    finally:
        conn.close()
    return results


def ensure_base_indexes(dry_run=False):
    results = []
    conn = connect_base_db()
    try:
        conn.autocommit = True
        with conn.cursor() as cur:
            public_tables = set(list_public_tables(cur))
            for table_name, rules in BASE_INDEX_RULES.items():
                if table_name not in public_tables:
                    results.append({"table": table_name, "status": "skipped", "reason": "table not found"})
                    continue
                for rule_name, columns in rules:
                    results.append(create_index(cur, table_name, rule_name, columns, dry_run=dry_run))
                results.append(analyze_table(cur, table_name, dry_run=dry_run))
    finally:
        conn.close()
    return results


def ensure_all_indexes(dry_run=False, future_only=True, target_date=None):
    return ensure_schedule_indexes(
        dry_run=dry_run,
        future_only=future_only,
        target_date=target_date,
    ) + ensure_base_indexes(dry_run=dry_run)


def print_results(results):
    ok_count = sum(1 for item in results if item.get("status") == "ok")
    skipped_count = sum(1 for item in results if item.get("status") == "skipped")
    dry_run_count = sum(1 for item in results if item.get("status") == "dry-run")
    print(f"index maintenance: ok={ok_count}, skipped={skipped_count}, dry_run={dry_run_count}")
    for item in results:
        label = item.get("index") or "ANALYZE"
        detail = item.get("reason") or item.get("sql") or f"{item.get('seconds', 0)}s"
        print(f"[{item.get('status')}] {item.get('table')} {label} {detail}")


def main():
    parser = argparse.ArgumentParser(description="Ensure TrainSeek PostgreSQL indexes for schedule and station tables.")
    parser.add_argument("--dry-run", action="store_true", help="Print planned index SQL without changing the database.")
    parser.add_argument("--all-dates", action="store_true", help="Also maintain indexes for historical schedule tables.")
    parser.add_argument("--date", help="Only maintain schedule tables for one YYYYMMDD date suffix.")
    args = parser.parse_args()
    if args.date and not re.fullmatch(r"\d{8}", args.date):
        parser.error("--date must use YYYYMMDD format")
    print_results(
        ensure_all_indexes(
            dry_run=args.dry_run,
            future_only=not args.all_dates,
            target_date=args.date,
        )
    )


if __name__ == "__main__":
    main()
