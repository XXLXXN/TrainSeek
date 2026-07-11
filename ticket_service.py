"""Real-time ticket availability and price adapter for TrainSeek.

The module deliberately stays independent from Flask and PostgreSQL. The web
layer validates route input and resolves station telecodes; this module only
talks to the configured ticket provider and normalizes its response.
"""

import os
import re
import threading
import time
from concurrent.futures import Future, ThreadPoolExecutor, as_completed
from datetime import datetime, timedelta
from decimal import Decimal, InvalidOperation
from zoneinfo import ZoneInfo

import requests


PROVIDER_NAME = "中国铁路12306"
BASE_URL = os.getenv("TICKET_PROVIDER_BASE_URL", "https://kyfw.12306.cn").rstrip("/")
REQUEST_TIMEOUT = max(2.0, float(os.getenv("TICKET_PROVIDER_TIMEOUT_SECONDS", "8")))
MAX_CONCURRENCY = max(1, min(8, int(os.getenv("TICKET_PROVIDER_MAX_CONCURRENCY", "4"))))
SALE_HORIZON_DAYS = max(1, min(31, int(os.getenv("TICKET_PROVIDER_SALE_HORIZON_DAYS", "14"))))
SHANGHAI_TIMEZONE = ZoneInfo("Asia/Shanghai")
SESSION_COOKIE_TTL_SECONDS = 600
CIRCUIT_FAILURE_THRESHOLD = 4
CIRCUIT_OPEN_SECONDS = 30


# Seat definitions map the stable left-ticket inventory fields to the formatted
# keys returned by queryTicketPrice. A-prefixed keys are formatted yuan values;
# bare numeric keys are provider-internal encoded prices and are not displayed.
SEAT_DEFINITIONS = (
    ("second_class", "二等座", 30, ("O",)),
    ("first_class", "一等座", 31, ("M",)),
    ("business_class", "商务座", 32, ("A9",)),
    ("premium_class", "特等座", 25, ("AP",)),
    ("premium_soft_sleeper", "高级软卧", 21, ("A6",)),
    ("soft_sleeper", "软卧", 23, ("A4", "AI")),
    ("hard_sleeper", "硬卧", 28, ("A3", "AJ")),
    ("soft_seat", "软座", 24, ("A2",)),
    ("hard_seat", "硬座", 29, ("A1",)),
    ("no_seat", "无座", 26, ("WZ",)),
    ("other", "其他", 22, ("QT",)),
    ("moving_sleeper", "动卧", 33, ("AF",)),
)

PRICE_KEY_SEAT_NAMES = {
    "AI": "一等卧",
    "AJ": "二等卧",
}


class TicketProviderError(RuntimeError):
    """Raised when the external provider is unavailable or changes format."""


class TicketNotOnSaleError(TicketProviderError):
    """Raised for a valid train date that has not entered the sale window."""


def _price_to_cents(value):
    text = str(value or "").strip()
    if not text.startswith("¥"):
        return None
    try:
        return int((Decimal(text[1:]) * 100).quantize(Decimal("1")))
    except (InvalidOperation, ValueError):
        return None


def _price_text(cents):
    if cents is None:
        return ""
    yuan = Decimal(cents) / 100
    if yuan == yuan.to_integral():
        return f"¥{int(yuan)}"
    return f"¥{yuan.quantize(Decimal('0.1'))}"


def _inventory_state(value, can_web_buy=True):
    text = str(value or "").strip()
    if not can_web_buy:
        return "unavailable"
    if text == "有":
        return "available"
    if text.isdigit():
        return "available" if int(text) > 0 else "unavailable"
    if text in ("候补", "候補"):
        return "waitlist"
    if text in ("无", "--", "*", ""):
        return "unavailable"
    return "unknown"


def _extract_train_no(train_identity):
    value = str(train_identity or "").strip()
    if value.lower().startswith("train_no:"):
        return value.split(":", 1)[1].strip()
    return ""


class ChinaRailway12306Provider:
    """Provider adapter with connection reuse, bounded concurrency and circuit protection."""

    def __init__(self):
        self._thread_local = threading.local()
        self._bootstrap_lock = threading.Lock()
        self._bootstrap_cookies = {}
        self._bootstrap_expires_at = 0.0
        self._outbound_slots = threading.BoundedSemaphore(MAX_CONCURRENCY)
        self._singleflight_lock = threading.Lock()
        self._singleflight_requests = {}
        self._circuit_lock = threading.Lock()
        self._failure_count = 0
        self._circuit_open_until = 0.0
        self._headers = {
            "User-Agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/143 Safari/537.36"
            ),
            "Referer": f"{BASE_URL}/otn/leftTicket/init?linktypeid=dc",
            "Accept": "application/json, text/javascript, */*; q=0.01",
            "X-Requested-With": "XMLHttpRequest",
        }

    def _run_singleflight(self, key, operation):
        # Concurrent callers requesting the same live provider resource share
        # one in-flight operation. The result is removed immediately after the
        # operation finishes, so this does not become an inventory cache.
        with self._singleflight_lock:
            future = self._singleflight_requests.get(key)
            owner = future is None
            if owner:
                future = Future()
                self._singleflight_requests[key] = future

        if owner:
            try:
                future.set_result(operation())
            except BaseException as exc:
                future.set_exception(exc)
            finally:
                with self._singleflight_lock:
                    if self._singleflight_requests.get(key) is future:
                        self._singleflight_requests.pop(key, None)
        return future.result()

    def _before_request(self):
        with self._circuit_lock:
            if self._circuit_open_until > time.monotonic():
                raise TicketProviderError("票务服务暂时繁忙，请稍后重试")

    def _record_success(self):
        with self._circuit_lock:
            self._failure_count = 0
            self._circuit_open_until = 0.0

    def _record_failure(self):
        with self._circuit_lock:
            self._failure_count += 1
            if self._failure_count >= CIRCUIT_FAILURE_THRESHOLD:
                self._circuit_open_until = time.monotonic() + CIRCUIT_OPEN_SECONDS

    def _load_bootstrap_cookies(self, force=False):
        # Session bootstrap branch:
        # 12306 returns a protection page when left-ticket endpoints are called
        # without route cookies. Only these non-business cookies are retained.
        with self._bootstrap_lock:
            if not force and self._bootstrap_cookies and self._bootstrap_expires_at > time.monotonic():
                return dict(self._bootstrap_cookies)
            session = requests.Session()
            session.headers.update(self._headers)
            try:
                with self._outbound_slots:
                    response = session.get(
                        f"{BASE_URL}/otn/leftTicket/init?linktypeid=dc",
                        timeout=(3.0, REQUEST_TIMEOUT),
                    )
                response.raise_for_status()
            except requests.RequestException as exc:
                raise TicketProviderError("无法初始化12306查询会话") from exc
            self._bootstrap_cookies = requests.utils.dict_from_cookiejar(session.cookies)
            self._bootstrap_expires_at = time.monotonic() + SESSION_COOKIE_TTL_SECONDS
            return dict(self._bootstrap_cookies)

    def _new_session(self, force_bootstrap=False):
        session = requests.Session()
        session.headers.update(self._headers)
        session.cookies.update(self._load_bootstrap_cookies(force=force_bootstrap))
        self._thread_local.session = session
        return session

    def _session(self):
        session = getattr(self._thread_local, "session", None)
        return session or self._new_session()

    def _request_json(self, path, params, retry_session=True):
        self._before_request()
        last_error = None
        attempts = 2 if retry_session else 1
        for attempt in range(attempts):
            try:
                with self._outbound_slots:
                    response = self._session().get(
                        f"{BASE_URL}{path}",
                        params=params,
                        timeout=(3.0, REQUEST_TIMEOUT),
                    )
                response.raise_for_status()
                content_type = response.headers.get("content-type", "").lower()
                if "json" not in content_type:
                    if attempt + 1 < attempts:
                        self._new_session(force_bootstrap=True)
                        continue
                    raise TicketProviderError("12306返回了非票务数据")
                payload = response.json()
                if payload.get("httpstatus") not in (None, 200) or payload.get("status") is False:
                    raise TicketProviderError("12306拒绝了本次票务查询")
                self._record_success()
                return payload
            except (requests.RequestException, ValueError, TicketProviderError) as exc:
                if isinstance(exc, TicketNotOnSaleError):
                    raise
                last_error = exc
                break

        # One provider operation counts as one failure even when its session was
        # transparently bootstrapped and retried once.
        self._record_failure()
        if isinstance(last_error, TicketProviderError):
            raise last_error
        raise TicketProviderError("12306票务查询失败") from last_error

    def query_pair(self, travel_date, from_code, to_code):
        key = ("left_ticket", travel_date, from_code, to_code)
        return self._run_singleflight(
            key,
            lambda: self._query_pair_once(travel_date, from_code, to_code),
        )

    def _query_pair_once(self, travel_date, from_code, to_code):
        travel_day = datetime.strptime(travel_date, "%Y-%m-%d").date()
        sale_deadline = datetime.now(SHANGHAI_TIMEZONE).date() + timedelta(days=SALE_HORIZON_DAYS)
        if travel_day > sale_deadline:
            raise TicketNotOnSaleError("该乘车日期暂未开售")
        payload = self._request_json(
            "/otn/leftTicket/query",
            {
                "leftTicketDTO.train_date": travel_date,
                "leftTicketDTO.from_station": from_code,
                "leftTicketDTO.to_station": to_code,
                "purpose_codes": "ADULT",
            },
        )
        data = payload.get("data") or {}
        rows = []
        for raw_row in data.get("result") or []:
            fields = str(raw_row).split("|")
            if len(fields) < 36:
                continue
            rows.append(
                {
                    "fields": fields,
                    "train_no": fields[2].strip(),
                    "sellable_train_code": fields[3].strip(),
                    "from_code": fields[6].strip(),
                    "to_code": fields[7].strip(),
                    "depart_time": fields[8].strip(),
                    "arrive_time": fields[9].strip(),
                    "can_web_buy": fields[11].strip() == "Y",
                    "from_station_no": fields[16].strip(),
                    "to_station_no": fields[17].strip(),
                    "seat_types": fields[35].strip(),
                }
            )
        return rows

    def query_prices(self, travel_date, row):
        if not row.get("seat_types"):
            return {}
        key = (
            "ticket_price",
            travel_date,
            row.get("train_no"),
            row.get("from_station_no"),
            row.get("to_station_no"),
            row.get("seat_types"),
        )
        return self._run_singleflight(
            key,
            lambda: self._query_prices_once(travel_date, row),
        )

    def _query_prices_once(self, travel_date, row):
        payload = self._request_json(
            "/otn/leftTicket/queryTicketPrice",
            {
                "train_no": row["train_no"],
                "from_station_no": row["from_station_no"],
                "to_station_no": row["to_station_no"],
                "seat_types": row["seat_types"],
                "train_date": travel_date,
            },
        )
        return payload.get("data") or {}

    @staticmethod
    def match_train(rows, leg):
        target_train_no = _extract_train_no(leg.get("train_identity"))
        if target_train_no:
            for row in rows:
                if row["train_no"].upper() == target_train_no.upper():
                    return row

        aliases = {
            item.strip().upper()
            for item in (leg.get("train_code_aliases") or [])
            if str(item).strip()
        }
        if leg.get("train_code"):
            aliases.add(str(leg["train_code"]).strip().upper())
        depart_time = str(leg.get("depart_time") or "").strip()
        candidates = [row for row in rows if row["sellable_train_code"].upper() in aliases]
        if depart_time:
            exact_time = [row for row in candidates if row["depart_time"] == depart_time]
            if exact_time:
                return exact_time[0]
        return candidates[0] if candidates else None

    @staticmethod
    def normalize_leg(leg, matched_row, prices):
        if matched_row is None:
            return {
                **leg,
                "status": "not_found",
                "status_text": "暂无可售车次",
                "sellable_train_code": "",
                "seats": [],
                "lowest_price_cents": None,
                "lowest_price_text": "",
            }

        fields = matched_row["fields"]
        can_web_buy = matched_row["can_web_buy"]
        seats = []
        for seat_key, seat_name, inventory_index, price_keys in SEAT_DEFINITIONS:
            inventory = fields[inventory_index].strip() if len(fields) > inventory_index else ""
            price_cents = None
            matched_price_key = ""
            for price_key in price_keys:
                price_cents = _price_to_cents(prices.get(price_key))
                if price_cents is not None:
                    matched_price_key = price_key
                    break
            if not inventory and price_cents is None:
                continue
            state = _inventory_state(inventory, can_web_buy=can_web_buy)
            seats.append(
                {
                    "seat_key": seat_key,
                    "seat_name": PRICE_KEY_SEAT_NAMES.get(matched_price_key, seat_name),
                    "inventory": inventory or "--",
                    "state": state,
                    "price_cents": price_cents,
                    "price_text": _price_text(price_cents),
                }
            )

        available = any(seat["state"] == "available" for seat in seats)
        waitlist = any(seat["state"] == "waitlist" for seat in seats)
        if available:
            status, status_text = "available", "有票"
        elif waitlist:
            status, status_text = "waitlist", "可候补"
        else:
            status, status_text = "unavailable", "无票"
        price_values = [seat["price_cents"] for seat in seats if seat["price_cents"] is not None]
        lowest_price_cents = min(price_values) if price_values else None
        return {
            **leg,
            "status": status,
            "status_text": status_text,
            "sellable_train_code": matched_row["sellable_train_code"],
            "train_no": matched_row["train_no"],
            "can_web_buy": can_web_buy,
            "seats": seats,
            "lowest_price_cents": lowest_price_cents,
            "lowest_price_text": _price_text(lowest_price_cents),
        }

    @staticmethod
    def summarize_route(route_id, legs):
        statuses = [leg.get("status") for leg in legs]
        if statuses and all(status == "available" for status in statuses):
            status, status_text = "available", "全程有票"
        elif any(status == "error" for status in statuses):
            status, status_text = "unknown", "部分票务未知"
        elif any(status == "not_on_sale" for status in statuses):
            if all(status == "not_on_sale" for status in statuses):
                status, status_text = "not_on_sale", "暂未开售"
            else:
                status, status_text = "not_on_sale", "部分区间未开售"
        elif any(status == "available" for status in statuses):
            status, status_text = "partial", "部分区间无票"
        elif any(status == "waitlist" for status in statuses):
            status, status_text = "waitlist", "可候补"
        elif any(status == "not_found" for status in statuses):
            status, status_text = "not_found", "暂无可售车次"
        else:
            status, status_text = "unavailable", "无票"

        leg_prices = [leg.get("lowest_price_cents") for leg in legs]
        total_price_cents = sum(leg_prices) if leg_prices and all(value is not None for value in leg_prices) else None
        return {
            "route_id": route_id,
            "status": status,
            "status_text": status_text,
            "total_price_cents": total_price_cents,
            "total_price_text": _price_text(total_price_cents),
            "legs": legs,
        }

    def query_routes(self, routes, available_only_prices=False):
        # Batch execution module:
        # 1. Flatten validated route legs.
        # 2. Query each unique date/station pair once.
        # 3. Match physical trains by train_no before aliases.
        # 4. Determine whole-route availability before requesting prices.
        # 5. In purchase mode, query prices only for routes that are fully available.
        flat_legs = []
        for route in routes:
            for leg_index, leg in enumerate(route.get("legs") or []):
                flat_legs.append(
                    {
                        **leg,
                        "route_id": route["route_id"],
                        "leg_index": leg_index,
                    }
                )

        pair_keys = {
            (leg["travel_date"], leg["from_code"], leg["to_code"])
            for leg in flat_legs
        }
        pair_results = {}
        pair_errors = {}
        with ThreadPoolExecutor(max_workers=min(MAX_CONCURRENCY, max(1, len(pair_keys)))) as executor:
            futures = {
                executor.submit(self.query_pair, *pair_key): pair_key
                for pair_key in pair_keys
            }
            for future in as_completed(futures):
                pair_key = futures[future]
                try:
                    pair_results[pair_key] = future.result()
                except TicketProviderError as exc:
                    pair_errors[pair_key] = exc

        matches = {}
        for leg in flat_legs:
            leg_key = (leg["route_id"], leg["leg_index"])
            pair_key = (leg["travel_date"], leg["from_code"], leg["to_code"])
            if pair_key in pair_errors:
                matches[leg_key] = None
                continue
            matched = self.match_train(pair_results.get(pair_key, []), leg)
            matches[leg_key] = matched

        def public_leg_payload(leg):
            return {
                key: value
                for key, value in leg.items()
                if key not in ("from_code", "to_code", "route_id", "leg_index")
            }

        def price_job_key(leg, matched):
            return (
                leg["travel_date"],
                matched["train_no"],
                matched["from_station_no"],
                matched["to_station_no"],
                matched["seat_types"],
            )

        def normalize_pair_result(leg, prices=None):
            leg_key = (leg["route_id"], leg["leg_index"])
            pair_key = (leg["travel_date"], leg["from_code"], leg["to_code"])
            public_leg = public_leg_payload(leg)
            pair_error = pair_errors.get(pair_key)
            if isinstance(pair_error, TicketNotOnSaleError):
                return {
                    **public_leg,
                    "status": "not_on_sale",
                    "status_text": "暂未开售",
                    "sellable_train_code": "",
                    "seats": [],
                    "lowest_price_cents": None,
                    "lowest_price_text": "",
                }
            if pair_error:
                return {
                    **public_leg,
                    "status": "error",
                    "status_text": "票务暂不可用",
                    "sellable_train_code": "",
                    "seats": [],
                    "lowest_price_cents": None,
                    "lowest_price_text": "",
                }
            matched = matches.get(leg_key)
            return self.normalize_leg(public_leg, matched, prices or {})

        preliminary_by_leg = {}
        preliminary_route_legs = {route["route_id"]: [] for route in routes}
        for leg in flat_legs:
            leg_key = (leg["route_id"], leg["leg_index"])
            normalized = normalize_pair_result(leg)
            preliminary_by_leg[leg_key] = normalized
            preliminary_route_legs[leg["route_id"]].append(normalized)

        fully_available_route_ids = {
            route_id
            for route_id, legs in preliminary_route_legs.items()
            if legs and all(leg.get("status") == "available" for leg in legs)
        }

        price_jobs = {}
        for leg in flat_legs:
            if available_only_prices and leg["route_id"] not in fully_available_route_ids:
                continue
            leg_key = (leg["route_id"], leg["leg_index"])
            matched = matches.get(leg_key)
            if matched:
                key = price_job_key(leg, matched)
                price_jobs[key] = (leg["travel_date"], matched)

        price_results = {}
        price_errors = set()
        with ThreadPoolExecutor(max_workers=min(MAX_CONCURRENCY, max(1, len(price_jobs)))) as executor:
            futures = {
                executor.submit(self.query_prices, travel_date, row): price_key
                for price_key, (travel_date, row) in price_jobs.items()
            }
            for future in as_completed(futures):
                price_key = futures[future]
                try:
                    price_results[price_key] = future.result()
                except TicketProviderError:
                    price_errors.add(price_key)

        route_legs = {route["route_id"]: [] for route in routes}
        for leg in flat_legs:
            leg_key = (leg["route_id"], leg["leg_index"])
            if available_only_prices and leg["route_id"] not in fully_available_route_ids:
                normalized = preliminary_by_leg[leg_key]
            else:
                matched = matches.get(leg_key)
                if matched:
                    key = price_job_key(leg, matched)
                    prices = price_results.get(key, {})
                else:
                    prices = {}
                normalized = normalize_pair_result(leg, prices)
                if matched and key in price_errors:
                    normalized["price_unavailable"] = True
            route_legs[leg["route_id"]].append(normalized)

        queried_at = datetime.now(SHANGHAI_TIMEZONE).isoformat(timespec="seconds")
        return {
            "provider": PROVIDER_NAME,
            "queried_at": queried_at,
            "routes": [
                self.summarize_route(route["route_id"], route_legs[route["route_id"]])
                for route in routes
            ],
        }


TICKET_PROVIDER = ChinaRailway12306Provider()


def query_ticket_routes(routes, available_only_prices=False):
    return TICKET_PROVIDER.query_routes(routes, available_only_prices=available_only_prices)
