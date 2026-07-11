import json
import os
import re
import urllib.error
import urllib.request


# 本文件只负责“AI 助手理解用户需求”和“根据规则筛选路线”。
#
# 你以后改代码时可以这样找位置：
# 1. 想改 DeepSeek 的 API 地址、模型：看下面 DEEPSEEK_* 配置。
# 2. 想改“高铁/动车/普速”等词怎么理解：看 TRAIN_TYPE_ALIASES。
# 3. 想改 AI 被要求输出什么 JSON：看 ai_filter_plan_from_deepseek() 里的 system 提示词。
# 4. 想改 AI 返回结果如何清洗：看 normalize_ai_filter_plan()。
# 5. 想改真正筛掉路线的规则：看 apply_filter_plan()。
# 6. 想增加一个新筛选条件：通常要同时改 default_ai_filter_plan()、system 提示词、
#    normalize_ai_filter_plan()、apply_filter_plan() 四个地方。
#
# 注意：这里不能写 DeepSeek Key。Key 只从 .env 或服务器环境变量读取。
DEEPSEEK_API_KEY = os.getenv("DEEPSEEK_API_KEY", "")
DEEPSEEK_API_URL = os.getenv("DEEPSEEK_API_URL", "https://api.deepseek.com/chat/completions")
DEEPSEEK_MODEL = os.getenv("DEEPSEEK_MODEL", "deepseek-chat")

# 用户自然语言里的车次类型词 -> 实际车次字母前缀。
# 例如用户说“只坐动车”，程序会理解为 G/D/C 都可以。
# 你以后如果想增加口语表达，比如“复兴号”“绿皮车”，优先在这里加。
TRAIN_TYPE_ALIASES = {
    "\u9ad8\u94c1": ["G"],
    "\u9ad8\u901f\u52a8\u8f66": ["G"],
    "\u9ad8\u901f\u52a8\u8f66\u7ec4": ["G"],
    "\u52a8\u8f66": ["G", "D", "C"],
    "\u52a8\u8f66\u7ec4": ["G", "D", "C"],
    "\u57ce\u9645": ["C"],
    "\u57ce\u9645\u52a8\u8f66": ["C"],
    "\u76f4\u8fbe\u7279\u5feb": ["Z"],
    "\u76f4\u7279": ["Z"],
    "\u7279\u5feb": ["Z", "T"],
    "\u5feb\u901f": ["Z", "T", "K"],
    "\u666e\u901f": ["Z", "T", "K", "N", "L", "Y", "A"],
    "\u666e\u5feb": ["N"],
    "\u4e34\u5ba2": ["L"],
    "\u4e34\u65f6\u65c5\u5ba2\u5217\u8f66": ["L"],
    "\u65c5\u6e38\u5217\u8f66": ["Y"],
}

# 车次字母前缀 -> 展示名称。
# 目前主要给后续展示/调试使用，筛选逻辑真正用的是 TRAIN_TYPE_ALIASES。
TRAIN_TYPE_NAMES = {
    "G": "\u9ad8\u901f\u52a8\u8f66\u7ec4",
    "D": "\u52a8\u8f66\u7ec4",
    "C": "\u57ce\u9645\u52a8\u8f66",
    "Z": "\u76f4\u8fbe\u7279\u5feb",
    "T": "\u7279\u5feb",
    "K": "\u5feb\u901f",
    "N": "\u7279\u6025\u666e\u901a\u5217\u8f66",
    "L": "\u4e34\u65f6\u65c5\u5ba2\u5217\u8f66",
    "Y": "\u65c5\u6e38\u5217\u8f66",
    "A": "\u5176\u4ed6\u7c7b\u578b",
}


def parse_hhmm(value):
    """把 '09:30' 这种时间转成分钟数 570；格式不对就返回 None。"""
    if not value:
        return None
    text = str(value).strip()
    if ":" not in text:
        return None
    hour_text, minute_text = text.split(":", 1)
    try:
        hour = int(hour_text)
        minute = int(minute_text)
    except ValueError:
        return None
    if not (0 <= hour <= 23 and 0 <= minute <= 59):
        return None
    return hour * 60 + minute


def minutes_to_text(minutes):
    """把分钟数转成给用户看的中文，例如 95 -> 1小时35分。"""
    minutes = int(minutes or 0)
    hours, mins = divmod(minutes, 60)
    if hours and mins:
        return f"{hours}\u5c0f\u65f6{mins}\u5206"
    if hours:
        return f"{hours}\u5c0f\u65f6"
    return f"{mins}\u5206\u949f"


def default_ai_filter_plan():
    """返回一份空的 AI 筛选计划。

    这份结构很重要：前端、/api/search、/api/assistant 都默认按这个字段结构读取。
    以后新增筛选字段时，要先在 filters 里加默认值，再去改 DeepSeek 提示词和筛选执行逻辑。
    """
    return {
        "source": "deepseek" if DEEPSEEK_API_KEY else "none",
        "summary": "",
        "filters": {
            "arrival_after": None,
            "arrival_before": None,
            "depart_after": None,
            "depart_before": None,
            "allowed_train_prefixes": [],
            "excluded_train_prefixes": [],
            "avoid_transfer_stations": [],
            "must_pass_stations": [],
            "exclude_pass_stations": [],
            "exact_departure_stations": [],
            "exact_arrival_stations": [],
            "min_transfers": None,
            "max_transfers": None,
            "min_transfer_minutes": None,
            "max_transfer_minutes": None,
            "max_total_minutes": None,
            "sort_preference": None,
        },
        "applied_filters": [],
        "unsupported_requirements": [],
        "conflict_requirements": [],
        "form_constraint_notes": [],
        "error": None,
    }


def normalize_prefixes(values):
    """清洗车次前缀列表。

    DeepSeek 可能返回字符串、数组、空值，甚至小写字母。
    这里统一成不重复的大写字母数组，例如 ['g', 'D'] -> ['G', 'D']。
    """
    if isinstance(values, str):
        values = [values]
    if not isinstance(values, list):
        return []
    normalized = []
    for value in values:
        item = str(value).strip().upper()
        if item and re.fullmatch(r"[A-Z]", item) and item not in normalized:
            normalized.append(item)
    return normalized


def merge_prefixes(prefixes):
    """合并车次前缀并去重，保持原来的顺序。"""
    merged = []
    for prefix in prefixes:
        if prefix not in merged:
            merged.append(prefix)
    return merged


def prefixes_from_text(text, exclude_mode=False):
    """从用户原始文本中补充识别车次类型。

    DeepSeek 偶尔会把“只坐动车/不要普速”理解错或者漏掉。
    所以这里用本地规则兜底，让常见车次类型更稳定。

    exclude_mode=False：提取用户想坐的车次类型。
    exclude_mode=True：提取用户不想坐的车次类型。
    """
    compact = re.sub(r"\s+", "", text or "")
    prefixes = []
    # 分支一：识别中文车次类型，比如“高铁”“动车”“普速”。
    for word, mapped in TRAIN_TYPE_ALIASES.items():
        if word in compact:
            prefixes.extend(mapped)
    # 分支二：识别用户直接说的字母，比如“只坐 G 字头”“不要 K 车”。
    explicit = re.findall(r"([GDCZTKNLYA])\s*(?:\u5b57\u5934|\u8f66|\u5217\u8f66)?", compact.upper())
    prefixes.extend(explicit)
    if exclude_mode:
        negated = []
        negative_words = ("\u4e0d\u8981", "\u4e0d\u5750", "\u6392\u9664", "\u907f\u514d", "\u522b\u5750", "\u4e0d\u60f3\u5750", "\u4e0d\u770b")
        # 分支三：识别否定表达，比如“不要普速”“不坐 K 字头”。
        for word, mapped in TRAIN_TYPE_ALIASES.items():
            if any(prefix + word in compact for prefix in negative_words):
                negated.extend(mapped)
        for prefix in explicit:
            if any(word + prefix in compact.upper() for word in negative_words):
                negated.append(prefix)
        return merge_prefixes(negated)
    return merge_prefixes(prefixes)


def normalize_train_type_filters(prompt, filters):
    """把车次类型相关规则补全到 filters 里。

    这里是“AI + 本地兜底”的结合层：
    - AI 返回 allowed_train_prefixes / excluded_train_prefixes。
    - 本函数再根据用户原文修正常见误判。

    你如果发现某类表达筛选不准，比如“只看城际”“不要绿皮”，通常改这里和 TRAIN_TYPE_ALIASES。
    """
    compact = re.sub(r"\s+", "", prompt or "")
    allowed_from_text = prefixes_from_text(prompt)
    excluded_from_text = prefixes_from_text(prompt, exclude_mode=True)
    # 分支一：用户明确说“不坐/不要/排除”的车次类型。
    if excluded_from_text:
        filters["excluded_train_prefixes"] = merge_prefixes(filters.get("excluded_train_prefixes", []) + excluded_from_text)
    # 分支二：用户说“不要普速”，统一排除 Z/T/K/N/L/Y/A。
    if any(word in compact for word in ("\u4e0d\u8981\u666e\u901f", "\u4e0d\u5750\u666e\u901f", "\u6392\u9664\u666e\u901f", "\u907f\u514d\u666e\u901f", "\u4e0d\u770b\u666e\u901f")):
        filters["excluded_train_prefixes"] = merge_prefixes(filters.get("excluded_train_prefixes", []) + TRAIN_TYPE_ALIASES["\u666e\u901f"])
    # 分支三：用户说“只坐/只看/必须坐”，就把允许类型锁定。
    if any(word in compact for word in ("\u53ea\u5750", "\u53ea\u770b", "\u4ec5\u5750", "\u4ec5\u770b", "\u9650\u5b9a", "\u5fc5\u987b\u5750")) and allowed_from_text:
        filters["allowed_train_prefixes"] = allowed_from_text
    # 分支四：直达特快是 Z，不要被“特快”泛化成 Z/T。
    if any(word in compact for word in ("\u53ea\u5750\u76f4\u8fbe\u7279\u5feb", "\u53ea\u770b\u76f4\u8fbe\u7279\u5feb", "\u4ec5\u5750\u76f4\u8fbe\u7279\u5feb", "\u4ec5\u770b\u76f4\u8fbe\u7279\u5feb", "\u53ea\u5750\u76f4\u7279", "\u53ea\u770b\u76f4\u7279")):
        filters["allowed_train_prefixes"] = ["Z"]
    # 分支五：“动车”在产品里按 G/D/C 处理。
    if ("\u52a8\u8f66" in compact or "\u52a8\u8f66\u7ec4" in compact) and filters.get("allowed_train_prefixes") in (["D"], ["G"]):
        filters["allowed_train_prefixes"] = ["G", "D", "C"]
    # 分支六：“高铁”只按 G 处理。
    if "\u9ad8\u94c1" in compact and filters.get("allowed_train_prefixes") == ["D"]:
        filters["allowed_train_prefixes"] = ["G"]
    return filters


def prefix_display(prefixes):
    """把 ['G', 'D', 'C'] 转成 'G / D / C'，用于页面展示已应用规则。"""
    return " / ".join(prefixes)


def normalize_station_list(values):
    """清洗站点列表，统一成不重复的字符串数组。"""
    if isinstance(values, str):
        values = [values]
    if not isinstance(values, list):
        return []
    normalized = []
    for value in values:
        item = str(value).strip()
        if item and item not in normalized:
            normalized.append(item)
    return normalized


def normalize_time_text(value):
    """清洗 AI 返回的时间字段，统一成 HH:MM；非法时间返回 None。"""
    minute = parse_hhmm(str(value)) if value is not None else None
    if minute is None:
        return None
    return f"{minute // 60:02d}:{minute % 60:02d}"


def merge_station_filters(existing, additions):
    """合并站点筛选列表并去重。"""
    merged = normalize_station_list(existing)
    for item in normalize_station_list(additions):
        if item not in merged:
            merged.append(item)
    return merged


def exact_station_filters_from_text(prompt):
    """从用户原文里强行提取“具体上车站/具体下车站”。

    这个函数解决你之前遇到的问题：
    用户说“只从哈尔滨西站出发”，就必须是哈尔滨西站，
    不能扩展成哈尔滨站、阿城站、哈尔滨东站。

    返回：
    - exact_departure_stations：必须从这些具体站上车。
    - exact_arrival_stations：必须到这些具体站下车。
    """
    text = re.sub(r"\s+", "", prompt or "")
    departure = []
    arrival = []

    departure_patterns = [
        r"(?:\u53ea|\u4ec5|\u5c31|\u5fc5\u987b|\u4e00\u5b9a|\u6307\u5b9a|\u9650\u5b9a)?(?:\u4ece|\u5728)([^\uff0c\u3002\uff1b\u3001,.!?\uff01\uff1f\s]{1,12}?\u7ad9)(?:\u51fa\u53d1|\u4e0a\u8f66|\u53d1\u8f66|\u59cb\u53d1)",
        r"(?:\u51fa\u53d1\u7ad9|\u59cb\u53d1\u7ad9|\u4e0a\u8f66\u7ad9)(?:\u5fc5\u987b\u662f|\u53ea\u80fd\u662f|\u53ea\u8981|\u9650\u5b9a\u4e3a|\u6307\u5b9a\u4e3a|\u662f)([^\uff0c\u3002\uff1b\u3001,.!?\uff01\uff1f\s]{1,12}?\u7ad9)",
    ]
    arrival_patterns = [
        r"(?:\u53ea|\u4ec5|\u5c31|\u5fc5\u987b|\u4e00\u5b9a|\u6307\u5b9a|\u9650\u5b9a)?(?:\u5230|\u5230\u8fbe|\u62b5\u8fbe)([^\uff0c\u3002\uff1b\u3001,.!?\uff01\uff1f\s]{1,12}?\u7ad9)(?:\u4e0b\u8f66|\u5230\u8fbe|\u62b5\u8fbe)?",
        r"(?:\u5230\u8fbe\u7ad9|\u76ee\u7684\u7ad9|\u7ec8\u70b9\u7ad9|\u4e0b\u8f66\u7ad9)(?:\u5fc5\u987b\u662f|\u53ea\u80fd\u662f|\u53ea\u8981|\u9650\u5b9a\u4e3a|\u6307\u5b9a\u4e3a|\u662f)([^\uff0c\u3002\uff1b\u3001,.!?\uff01\uff1f\s]{1,12}?\u7ad9)",
    ]

    for pattern in departure_patterns:
        departure.extend(re.findall(pattern, text))
    for pattern in arrival_patterns:
        arrival.extend(re.findall(pattern, text))

    return {
        "exact_departure_stations": normalize_station_list(departure),
        "exact_arrival_stations": normalize_station_list(arrival),
    }


def normalize_sort_preference(value):
    """把排序偏好统一成固定枚举。

    当前支持：
    - shorter_duration：总耗时短优先
    - earlier_arrival：更早到达优先
    - fewer_transfers：少换乘优先
    - later_departure：更晚出发优先
    """
    aliases = {
        "shorter_duration": "shorter_duration",
        "earlier_arrival": "earlier_arrival",
        "fewer_transfers": "fewer_transfers",
        "later_departure": "later_departure",
        "\u603b\u8017\u65f6\u77ed": "shorter_duration",
        "\u66f4\u5feb": "shorter_duration",
        "\u65e9\u5230": "earlier_arrival",
        "\u66f4\u65e9\u5230\u8fbe": "earlier_arrival",
        "\u5c11\u6362\u4e58": "fewer_transfers",
        "\u5c3d\u91cf\u5c11\u6362\u4e58": "fewer_transfers",
        "\u665a\u51fa\u53d1": "later_departure",
        "\u66f4\u665a\u51fa\u53d1": "later_departure",
    }
    return aliases.get(str(value or "").strip())


def local_filter_overrides_from_text(prompt):
    """根据用户原文做本地兜底修正。

    DeepSeek 负责主要理解，但这里处理特别常见、特别容易误判的表达：
    - “不想晚上到达” -> 到达不晚于 22:00
    - “到达不晚于20点” -> arrival_before = 20:00
    - “尽量少换乘” -> sort_preference = fewer_transfers

    返回两个东西：
    - overrides：要强行覆盖到 filters 里的规则。
    - unsupported_to_remove：如果 AI 把支持的要求误放到 unsupported，这里把它删掉。
    """
    compact = re.sub(r"\s+", "", prompt or "")
    overrides = {}
    unsupported_to_remove = []

    if any(word in compact for word in ("\u4e0d\u8981\u665a\u4e0a\u5230", "\u4e0d\u60f3\u665a\u4e0a\u5230", "\u907f\u514d\u591c\u95f4\u5230\u8fbe", "\u4e0d\u8981\u591c\u95f4\u5230\u8fbe")):
        overrides["arrival_before"] = "22:00"
    if any(word in compact for word in ("\u4e0d\u8981\u665a\u4e0a\u51fa\u53d1", "\u4e0d\u60f3\u665a\u4e0a\u51fa\u53d1", "\u907f\u514d\u591c\u95f4\u51fa\u53d1")):
        overrides["depart_before"] = "22:00"
    if "\u4e0d\u665a\u4e8e" in compact:
        match = re.search(r"\u4e0d\u665a\u4e8e(\d{1,2})(?::|\uff1a)?(\d{0,2})\u70b9?", compact)
        if match:
            hour = int(match.group(1))
            minute = int(match.group(2) or 0)
            if 0 <= hour <= 23 and 0 <= minute <= 59:
                overrides["arrival_before"] = f"{hour:02d}:{minute:02d}"
    if any(word in compact for word in ("\u5c11\u6362\u4e58", "\u5c3d\u91cf\u5c11\u6362\u4e58")):
        overrides["sort_preference"] = "fewer_transfers"
    min_transfer_match = re.search(r"(?:\u81f3\u5c11|\u4e0d\u5c11\u4e8e|\u4e0d\u4f4e\u4e8e)(\d+|\u4e00|\u4e8c|\u4e24|\u4e09|\u56db)\u6b21?(?:\u7684)?(?:\u4e2d\u8f6c|\u6362\u4e58)", compact)
    if not min_transfer_match:
        min_transfer_match = re.search(r"(\d+|\u4e00|\u4e8c|\u4e24|\u4e09|\u56db)\u6b21?(?:\u4ee5\u4e0a|\u53ca\u4ee5\u4e0a)(?:\u7684)?(?:\u4e2d\u8f6c|\u6362\u4e58)", compact)
    if min_transfer_match:
        number_map = {"\u4e00": 1, "\u4e8c": 2, "\u4e24": 2, "\u4e09": 3, "\u56db": 4}
        raw_number = min_transfer_match.group(1)
        overrides["min_transfers"] = number_map.get(raw_number, int(raw_number) if raw_number.isdigit() else None)
    if any(word in compact for word in ("\u603b\u8017\u65f6\u77ed", "\u6700\u5feb", "\u5feb\u4e00\u70b9")):
        overrides["sort_preference"] = "shorter_duration"
    if any(word in compact for word in ("\u65e9\u5230", "\u66f4\u65e9\u5230\u8fbe")):
        overrides["sort_preference"] = "earlier_arrival"
    if any(word in compact for word in ("\u665a\u51fa\u53d1", "\u66f4\u665a\u51fa\u53d1")):
        overrides["sort_preference"] = "later_departure"

    if any(word in compact for word in ("\u5230\u8fbe", "\u51fa\u53d1", "\u6362\u4e58", "\u4e2d\u8f6c", "\u52a8\u8f66", "\u9ad8\u94c1", "\u8f66\u6b21")):
        unsupported_to_remove.extend(("\u65f6\u95f4", "\u65e5\u671f", "\u8f66\u6b21", "\u6362\u4e58", "\u4e2d\u8f6c", "\u7ad9\u70b9", "\u8def\u7ebf"))

    return overrides, unsupported_to_remove


def drop_supported_unsupported_items(unsupported, prompt):
    """删除 AI 误报的“暂不支持条件”。

    例如用户说“到达不晚于20点”，这是系统支持的；
    如果 AI 错把“时间要求”放进 unsupported_requirements，这里会清理掉。
    """
    overrides, keywords = local_filter_overrides_from_text(prompt)
    kept = []
    for item in normalize_station_list(unsupported):
        compact = re.sub(r"\s+", "", item)
        if any(keyword in compact for keyword in keywords):
            continue
        kept.append(item)
    return kept


def normalize_ai_filter_plan(parsed, prompt):
    """把 DeepSeek 返回的 JSON 清洗成系统可执行的规则。

    这是 AI 输出进入程序执行前的“安检口”：
    - 保证字段齐全。
    - 保证时间格式正确。
    - 保证车次前缀是大写数组。
    - 补充本地识别到的精确站点、车次类型、排序偏好。
    - 去掉 AI 误报的 unsupported 条件。

    如果以后 DeepSeek 输出了新字段，这里也要接住并规范化。
    """
    plan = default_ai_filter_plan()
    filters = parsed.get("filters") if isinstance(parsed, dict) else {}
    if not isinstance(filters, dict):
        filters = {}

    plan["summary"] = str(parsed.get("summary") or "").strip() if isinstance(parsed, dict) else ""
    plan_filters = plan["filters"]
    # 分支一：清洗时间类字段。
    for key in ("arrival_after", "arrival_before", "depart_after", "depart_before"):
        plan_filters[key] = normalize_time_text(filters.get(key))
    # 分支二：清洗车次类型字段。
    plan_filters["allowed_train_prefixes"] = normalize_prefixes(filters.get("allowed_train_prefixes"))
    plan_filters["excluded_train_prefixes"] = normalize_prefixes(filters.get("excluded_train_prefixes"))
    plan_filters = normalize_train_type_filters(prompt, plan_filters)
    # 分支三：清洗站点类字段。
    for key in (
        "avoid_transfer_stations",
        "must_pass_stations",
        "exclude_pass_stations",
        "exact_departure_stations",
        "exact_arrival_stations",
    ):
        plan_filters[key] = normalize_station_list(filters.get(key))

    local_exact_filters = exact_station_filters_from_text(prompt)
    # 分支四：把本地识别到的“具体站点”合并进去，避免 AI 漏判。
    plan_filters["exact_departure_stations"] = merge_station_filters(
        plan_filters.get("exact_departure_stations"),
        local_exact_filters.get("exact_departure_stations"),
    )
    plan_filters["exact_arrival_stations"] = merge_station_filters(
        plan_filters.get("exact_arrival_stations"),
        local_exact_filters.get("exact_arrival_stations"),
    )

    # 分支五：清洗数值类字段，例如最大换乘次数、最长总耗时。
    for key in ("min_transfers", "max_transfers", "min_transfer_minutes", "max_transfer_minutes", "max_total_minutes"):
        if filters.get(key) is not None:
            try:
                plan_filters[key] = int(filters.get(key))
            except (TypeError, ValueError):
                plan_filters[key] = None

    # 分支六：清洗排序偏好，并应用本地兜底覆盖。
    plan_filters["sort_preference"] = normalize_sort_preference(filters.get("sort_preference"))
    overrides, _ = local_filter_overrides_from_text(prompt)
    for key, value in overrides.items():
        if key in ("arrival_after", "arrival_before", "depart_after", "depart_before"):
            plan_filters[key] = normalize_time_text(value)
        else:
            plan_filters[key] = value
    if overrides.get("min_transfers") is not None:
        plan["summary"] = f"要求至少{overrides['min_transfers']}次中转"

    # 分支七：清洗“暂不支持条件”，只保留数据库真的无法判断的要求。
    unsupported = parsed.get("unsupported_requirements") if isinstance(parsed, dict) else []
    plan["unsupported_requirements"] = drop_supported_unsupported_items(unsupported or [], prompt)
    return plan


def ai_filter_plan_from_deepseek(prompt):
    """调用 DeepSeek，把用户自然语言变成结构化筛选规则。

    输入：
    - prompt：用户在 AI 助手里输入的话。

    输出：
    - 一个 ai_filter_plan 字典，结构来自 default_ai_filter_plan()。

    重要：
    - DeepSeek 只负责“理解并输出规则”，不直接选择路线。
    - 真正筛选路线的是 apply_filter_plan()。
    - 如果 API Key 没配置或调用失败，会返回带 error 的 plan，不会让页面崩掉。
    """
    plan = default_ai_filter_plan()
    if not prompt:
        return None
    if not DEEPSEEK_API_KEY:
        plan["source"] = "not_configured"
        plan["error"] = "DeepSeek 未配置，无法解析自然语言筛选条件。"
        return plan

    # 这里是 AI 对话规范最核心的位置。
    # 你想让 AI 支持新的自然语言含义，通常先改这段 system 提示词。
    # 但只改提示词还不够：AI 输出的新字段必须在 normalize_ai_filter_plan()
    # 和 apply_filter_plan() 里也有对应处理，否则只是“AI 说懂了”，程序不会真的筛。
    system = (
        "You are a train route preference parser. Return only one JSON object, no Markdown. "
        "The JSON keys must be exactly: summary, filters, unsupported_requirements. "
        "filters must be an object with keys: arrival_after, arrival_before, depart_after, depart_before, "
        "allowed_train_prefixes, excluded_train_prefixes, avoid_transfer_stations, must_pass_stations, "
        "exclude_pass_stations, exact_departure_stations, exact_arrival_stations, min_transfers, max_transfers, "
        "min_transfer_minutes, max_transfer_minutes, max_total_minutes, sort_preference. "
        "Use HH:MM for time fields. Use arrays for station and train prefix fields. Use null or [] when absent. "
        "Train prefixes must use letters such as G,D,C,Z,T,K,N,L,Y,A. "
        "Chinese meaning: ??=G, ??/???=G,D,C, ??=C, ????/??=Z, ??=Z,T, ??=Z,T,K,N,L,Y,A. "
        "If the user says only ?? or ???, allowed_train_prefixes should usually be [G,D,C]. "
        "If the user says do not transfer at a station, put that station in avoid_transfer_stations, not unsupported_requirements. "
        "If the user says at least N transfers, N or more transfers, or no fewer than N transfers, put N in min_transfers, not unsupported_requirements. "
        "If the user says only depart from a concrete station, put the full station name in exact_departure_stations. "
        "If the user says only arrive at a concrete station, put the full station name in exact_arrival_stations. "
        "Do not expand exact station names to same-city stations. exact_departure_stations and exact_arrival_stations are strict station filters. "
        "sort_preference can only be shorter_duration, earlier_arrival, fewer_transfers, later_departure, or null. "
        "Unsupported requirements are only data not present in current route data, such as seat, window seat, fare, remaining tickets, carriage, meal service. "
        "Do not mark supported route filters such as time, station, train type, transfer, duration, or sorting as unsupported. "
        "summary should be natural Chinese and briefly describe the interpreted requirement."
    )
    payload = {
        "model": DEEPSEEK_MODEL,
        "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": prompt},
        ],
        "temperature": 0,
        "response_format": {"type": "json_object"},
    }
    req = urllib.request.Request(
        DEEPSEEK_API_URL,
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Authorization": f"Bearer {DEEPSEEK_API_KEY}",
            "Content-Type": "application/json",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        parsed = json.loads(data["choices"][0]["message"]["content"])
    except urllib.error.HTTPError as exc:
        plan["error"] = f"DeepSeek 调用失败：HTTP {exc.code}"
        return plan
    except (urllib.error.URLError, KeyError, json.JSONDecodeError, TimeoutError) as exc:
        plan["error"] = f"DeepSeek 调用失败：{type(exc).__name__}"
        return plan

    return normalize_ai_filter_plan(parsed, prompt)


def minute_in_window(abs_minute, after_text=None, before_text=None):
    """判断一个绝对分钟数是否落在指定 HH:MM 时间窗口内。"""
    minute = int(abs_minute) % 1440
    after = parse_hhmm(after_text) if after_text else None
    before = parse_hhmm(before_text) if before_text else None
    if after is not None and minute < after:
        return False
    if before is not None and minute > before:
        return False
    return True


def train_prefix(train_code):
    """取车次首字母，例如 G1202 -> G。"""
    train_code = str(train_code or "").upper()
    return train_code[0] if train_code else ""


def route_transfer_stations(route):
    """返回路线中的换乘站，不包含第一段上车站。"""
    return [leg["from_station"] for leg in route["legs"][1:]]


def route_all_stations(route):
    """返回路线经过的上车/下车站集合，用于判断必须经过或不能经过。"""
    stations = []
    for leg in route["legs"]:
        stations.append(leg["from_station"])
        stations.append(leg["to_station"])
    return stations


def station_matches(actual, expected):
    """普通站点匹配：允许包含关系，用于“经过北京”这类宽松要求。"""
    return actual == expected or expected in actual or actual in expected


def normalize_exact_station_name(name):
    """精确站点匹配前的轻量归一化。

    注意：精确站点筛选不能扩展同城站。
    这里最多做“站”字这类尾缀处理，不会把“哈尔滨西”变成“哈尔滨”。
    """
    name = str(name or "").strip()
    if len(name) > 2 and name.endswith("站"):
        return name[:-1]
    return name


def exact_station_matches(actual, expected):
    """精确站点匹配，用于“只从某某站出发/只到某某站到达”。"""
    actual = str(actual or "").strip()
    expected = str(expected or "").strip()
    if actual == expected:
        return True
    return normalize_exact_station_name(actual) == normalize_exact_station_name(expected)


def has_today_departure_request(prompt):
    """判断用户是否明确说今天/今日出发。"""
    compact = re.sub(r"\s+", "", prompt or "")
    return any(word in compact for word in ("\u4eca\u5929\u51fa\u53d1", "\u4eca\u65e5\u51fa\u53d1", "\u4eca\u5929\u8d70", "\u4eca\u65e5\u8d70", "\u4eca\u5929\u7684\u8f66", "\u4eca\u65e5\u7684\u8f66"))


def route_has_station(route, station):
    """判断路线是否经过某站，使用宽松匹配。"""
    return any(station_matches(actual, station) for actual in route_all_stations(route))


def route_has_transfer_station(route, station):
    """判断路线是否在某站换乘，使用宽松匹配。"""
    return any(station_matches(actual, station) for actual in route_transfer_stations(route))


def route_departure_station(route):
    """取路线真正上车的第一站。"""
    legs = route.get("legs") or []
    return legs[0].get("from_station") if legs else ""


def route_arrival_station(route):
    """取路线最终下车站。"""
    legs = route.get("legs") or []
    return legs[-1].get("to_station") if legs else ""


def apply_filter_plan(routes, plan, final_limit):
    """执行 AI 生成的筛选计划。

    这是最终真正决定“哪些路线留下来”的函数。
    DeepSeek 不会直接删路线，它只生成 plan；
    这里用 Python 对 routes 一条条判断，结果更稳定、可解释、可调试。

    输入：
    - routes：后端已经按出发地、目的地、日期、换乘次数等查出来的候选路线。
    - plan：AI 解析后的筛选计划。
    - final_limit：页面最终最多展示多少条。

    输出：
    - filtered[:final_limit]：筛选并排序后的路线。
    - applied：页面“系统已执行”的文字说明。
    """
    if not plan or plan.get("error"):
        return routes[:final_limit], []
    filters = plan.get("filters") or {}
    applied = []
    filtered = []
    for route in routes:
        # 分支一：到达时间限制，例如“不晚于 20:00 到达”。
        if filters.get("arrival_after") or filters.get("arrival_before"):
            if not minute_in_window(route["arrive_abs"], filters.get("arrival_after"), filters.get("arrival_before")):
                continue
        # 分支二：出发时间限制，例如“下午以后出发”。
        if filters.get("depart_after") or filters.get("depart_before"):
            if not minute_in_window(route["depart_abs"], filters.get("depart_after"), filters.get("depart_before")):
                continue
        # 分支三：只允许某些车次类型，例如只坐 G/D/C。
        if filters.get("allowed_train_prefixes"):
            allowed = set(filters["allowed_train_prefixes"])
            if not all(train_prefix(leg["train_code"]) in allowed for leg in route["legs"]):
                continue
        # 分支四：排除某些车次类型，例如不要 K/T/Z。
        if filters.get("excluded_train_prefixes"):
            excluded = set(filters["excluded_train_prefixes"])
            if any(train_prefix(leg["train_code"]) in excluded for leg in route["legs"]):
                continue
        # 分支五：避开某个换乘站，例如“不想在北京站换乘”。
        if filters.get("avoid_transfer_stations"):
            if any(route_has_transfer_station(route, station) for station in filters["avoid_transfer_stations"]):
                continue
        # 分支六：必须经过某站。
        if filters.get("must_pass_stations"):
            if not all(route_has_station(route, station) for station in filters["must_pass_stations"]):
                continue
        # 分支七：不能经过某站。
        if filters.get("exclude_pass_stations"):
            if any(route_has_station(route, station) for station in filters["exclude_pass_stations"]):
                continue
        # 分支八：精确上车站，例如“只从哈尔滨西站出发”。
        if filters.get("exact_departure_stations"):
            if not any(exact_station_matches(route_departure_station(route), station) for station in filters["exact_departure_stations"]):
                continue
        # 分支九：精确下车站，例如“只能到南京南站”。
        if filters.get("exact_arrival_stations"):
            if not any(exact_station_matches(route_arrival_station(route), station) for station in filters["exact_arrival_stations"]):
                continue
        # 分支十：最大换乘次数。
        if filters.get("min_transfers") is not None and route["transfers"] < filters["min_transfers"]:
            continue
        if filters.get("max_transfers") is not None and route["transfers"] > filters["max_transfers"]:
            continue
        waits = [int(leg.get("wait") or 0) for leg in route["legs"][1:]]
        # 分支十一：最短换乘等待。
        if filters.get("min_transfer_minutes") is not None and waits:
            if any(wait < filters["min_transfer_minutes"] for wait in waits):
                continue
        # 分支十二：最长换乘等待。
        if filters.get("max_transfer_minutes") is not None and waits:
            if any(wait > filters["max_transfer_minutes"] for wait in waits):
                continue
        # 分支十三：最大总耗时。
        if filters.get("max_total_minutes") is not None and route["total_minutes"] > filters["max_total_minutes"]:
            continue
        # 走到这里说明这条路线通过了所有筛选条件。
        filtered.append(route)

    # 下面这部分只负责生成“系统已执行”的说明文字，不再影响筛选结果。
    if filters.get("arrival_after") or filters.get("arrival_before"):
        if filters.get("arrival_before") and not filters.get("arrival_after"):
            applied.append(f"到达时间不晚于 {filters['arrival_before']}")
        elif filters.get("arrival_after") and not filters.get("arrival_before"):
            applied.append(f"到达时间不早于 {filters['arrival_after']}")
        else:
            applied.append(f"到达时间在 {filters['arrival_after']} - {filters['arrival_before']} 之间")
    if filters.get("depart_after") or filters.get("depart_before"):
        if filters.get("depart_before") and not filters.get("depart_after"):
            applied.append(f"出发时间不晚于 {filters['depart_before']}")
        elif filters.get("depart_after") and not filters.get("depart_before"):
            applied.append(f"出发时间不早于 {filters['depart_after']}")
        else:
            applied.append(f"出发时间在 {filters['depart_after']} - {filters['depart_before']} 之间")
    if filters.get("allowed_train_prefixes"):
        applied.append("车次类型限定为 " + prefix_display(filters["allowed_train_prefixes"]))
    if filters.get("excluded_train_prefixes"):
        applied.append("排除车次类型 " + prefix_display(filters["excluded_train_prefixes"]))
    if filters.get("avoid_transfer_stations"):
        applied.append("换乘站不包含 " + "、".join(filters["avoid_transfer_stations"]))
    if filters.get("must_pass_stations"):
        applied.append("路线必须经过 " + "、".join(filters["must_pass_stations"]))
    if filters.get("exclude_pass_stations"):
        applied.append("路线不经过 " + "、".join(filters["exclude_pass_stations"]))
    if filters.get("exact_departure_stations"):
        applied.append("始发站精确为 " + "、".join(filters["exact_departure_stations"]))
    if filters.get("exact_arrival_stations"):
        applied.append("到达站精确为 " + "、".join(filters["exact_arrival_stations"]))
    if filters.get("max_transfers") is not None:
        applied.append(f"最多换乘 {filters['max_transfers']} 次")
    if filters.get("min_transfers") is not None:
        applied.append(f"至少换乘 {filters['min_transfers']} 次")
    if filters.get("max_total_minutes") is not None:
        applied.append(f"总耗时不超过 {minutes_to_text(filters['max_total_minutes'])}")

    preference = filters.get("sort_preference")
    # 最后按用户偏好重新排序。
    if preference == "shorter_duration":
        filtered.sort(key=lambda item: (item["total_minutes"], item["transfers"], item["depart_abs"]))
        applied.append("优先总耗时短")
    elif preference == "earlier_arrival":
        filtered.sort(key=lambda item: (item["arrive_abs"], item["total_minutes"]))
        applied.append("优先更早到达")
    elif preference == "fewer_transfers":
        filtered.sort(key=lambda item: (item["transfers"], item["total_minutes"], item["depart_abs"]))
        applied.append("优先少换乘")
    elif preference == "later_departure":
        filtered.sort(key=lambda item: (-item["depart_abs"], item["total_minutes"]))
        applied.append("优先更晚出发")
    return filtered[:final_limit], applied


