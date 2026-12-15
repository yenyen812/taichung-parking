"""General visitor car tariffs, evaluated in Taiwan local time."""
from datetime import timedelta
from pathlib import Path
import json
import math
import re
import unicodedata

_SPLIT = re.compile(r"[，,；;。\n]")
RE_HALF = [
    re.compile(r"每\s*半\s*小?時\s*\$?\s*(\d+)\s*元"),                 # 每半小時20元
    re.compile(r"(\d+)\s*元\s*/\s*半\s*小?時"),                         # 20元/半小時
    re.compile(r"每\s*30\s*分(?:鐘)?\s*\$?\s*(\d+)\s*元?"),             # 每30分鐘$50元
    re.compile(r"\$?\s*(\d+)\s*元\s*/\s*30\s*分(?:鐘)?"),                 # 20元/30分鐘
]
RE_HOUR = [
    re.compile(r"每\s*(?:1\s*|一\s*)?小?時\s*\$?\s*(\d+)\s*元?"),      # 每小時30元、每小時$40
    re.compile(r"\$?\s*(\d+)\s*元\s*/\s*(?:1\s*)?小?時"),                # 40元/時、40元/小時
    re.compile(r"\$?\s*(\d+)\s*元?\s*/\s*(?:hr|HR|Hr|h|H)\b"),          # 50元/HR、$50/hr
]
RE_CAP = [
    re.compile(r"(?:當日|每日|單日|全日)\s*(?:每次)?\s*(?:收費)?\s*(?:最高|上限)\s*(?:收費)?\s*(?:金額)?\s*(?:為)?\s*\$?\s*(\d+)\s*元"),
]
RE_ONCE = [
    re.compile(r"(?:計次|每次|單次)\s*(?:收費)?\s*\$?\s*(\d+)\s*元"),     # 每次100元
    re.compile(r"\$?\s*(\d+)\s*元\s*/\s*次"),                          # 50元/次
]


def _first(patterns, text):
    for pat in patterns:
        m = pat.search(text)
        if m:
            return int(m.group(1))
    return None


def parse_fare(text):
    """
    從收費文字抓出小汽車費率。回傳 dict：
      hourly（每小時）、half_hour（每半小時）、daily_cap（當日上限）、per_entry（計次）
    抓不到的欄位是 None。只保留跟汽車有關的句子（排除只講機車的句子）。
    """
    segs = [s for s in _SPLIT.split(text or "") if s.strip()]
    car_segs = [s for s in segs if not ("機車" in s and "汽車" not in s and "小型車" not in s)]
    t = re.sub(r"新[臺台]幣\s*(?=\d)", "", " ".join(car_segs))
    hourly = _first(RE_HOUR, t)
    half_hour = _first(RE_HALF, t)
    if half_hour is None and hourly and hourly % 2 == 0 and re.search(r"以半小時計算(?:收費)?", t):
        half_hour = hourly // 2
    return {
        "half_hour": half_hour,
        "hourly": hourly,
        "daily_cap": _first(RE_CAP, t),
        "per_entry": _first(RE_ONCE, t),
    }


def estimate_cost(fare, hours):
    """依停留時數估算費用（不足一單位以一單位計）。無法估算回傳 None。"""
    if fare.get("per_entry") is not None and fare.get("hourly") is None and fare.get("half_hour") is None:
        return fare["per_entry"]
    if fare.get("half_hour") is not None:
        cost = math.ceil(hours * 2) * fare["half_hour"]
    elif fare.get("hourly") is not None:
        cost = math.ceil(hours) * fare["hourly"]
    else:
        return None
    if fare.get("daily_cap") is not None:
        cost = min(cost, fare["daily_cap"])
    return cost



CALENDAR = json.loads((Path(__file__).parent / 'data/calendar_tw.json').read_text())
SPECIAL = re.compile(r"來館觀眾|觀眾|身心障礙|身障|殘障|特約|優待戶|本市籍|教職員|里民|居民|員工|住戶|會員|學員|本校|教職|學生|消費|洽公|折抵|貴賓|市民|設籍")
PUBLIC = re.compile(r"非來館觀眾|校外人士|一般民眾|一般訪客|一般車輛|非會員|非住戶|非里民|非消費者|一般用戶|一般民眾臨停|一般車主|一般使用者|一般臨停|一般汽車|一般身分|一般身份")
DAY = re.compile(r"平日|上班日|工作日|(?:例)?假日(?:及國定假日)?|國定假日")
WINDOW = re.compile(r"(\d{1,2}):(\d\d)\s*[-~至–]\s*(\d{1,2}):(\d\d)")
CAP = re.compile(r"(?:當日|全日|每日|單日|當次|24小時)?(?:連續停放)?(?:收費)?(?:最高上限|最高|上限)(?:收費|收)?(?:金額)?[為:]?\s*\$?\s*(\d+)\s*元")
UNCLEAR = "一般臨停費率無法確認，請查看原始收費說明。"


def holiday(day):
    if day.year not in CALENDAR["years"]:
        return None
    return CALENDAR["exceptions"].get(day.isoformat(), day.weekday() >= 5)


PASSENGER = ("一般汽車", "小型汽車", "小型客車", "小型車", "小客車", "小汽車", "小車", "汽機車", "汽車")
OTHER = ("大型汽車", "大型車", "大車", "大客車", "大貨車", "中巴士", "遊覽車", "機車", "重型機車", "小貨車")
VEHICLE = re.compile("|".join(sorted(PASSENGER + OTHER, key=len, reverse=True)))
MONTHLY = re.compile(r"月租|月票|季票|充電專用停車位充電費率")
POSTFIX = re.compile(r"\((" + VEHICLE.pattern + r")\)")


def passenger_terms(s):
    """Partition vehicles first: a bus monthly rate may precede a car visitor rate."""
    s = re.sub(r"\((?:大型車輛?|大車)加倍(?:計收)?\)", "", s)
    # Some TDX rates attach (汽車) and (機車) after their respective amounts.
    suffixes = list(POSTFIX.finditer(s))
    if len(suffixes) >= 2 and "元" in s[:suffixes[0].start()]:
        start = 0
        selected = []
        for m in suffixes:
            if m[1] in PASSENGER:
                selected.append(s[start:m.start()])
            start = m.end()
        s = " ".join(selected)
    sections = []
    start = 0
    include = True
    for m in VEHICLE.finditer(s):
        if include:
            sections.append(s[start:m.start()])
        include = m[0] in PASSENGER
        start = m.start() if m[0] == "一般汽車" else m.end()
    if include:
        sections.append(s[start:])
    return " ".join(MONTHLY.split(section, 1)[0] for section in sections)


def general_terms(text):
    """Isolate regular passenger-car charges before looking for days and amounts."""
    s = unicodedata.normalize("NFKC", text or "")
    s = re.sub(r"新[臺台]幣\s*|(?<=\d),(?=\d{3}元)", "", s)
    s = re.sub(r"無(?:當日|每日|單日|全日)(?:最高|上限)", "", s)
    s = s.replace("最高收費上限", "最高上限").replace("每三十分鐘", "每30分鐘").replace("平假日", "每日")
    s = re.sub(r"(?<=\d)/(?=半小時|小時|30分|時)", "元/", s)
    s = re.sub(r"(?<![每第])(半|一)小時(?=\d+元)", r"每\1小時", s)
    s = re.sub(r"平日/假日當日最高(\d+)元/(\d+)元", r"平日當日上限\1元,假日當日上限\2元", s)
    s = re.sub(r"(?:最高收費|收費上限|上限):?平日(\d+)元[、,](?:例假日及國定假日|假日)(\d+)元",
               r"平日上限\1元,假日上限\2元", s)
    s = s.replace("汽車及大型重型機車", "汽車").replace("電動汽車第一個小時停車免收費", "")
    s = re.sub(r"(?:夜間|日間)(?=月票|月租)", "", s)
    s = re.sub(r"計次收費[: ]*(?:\(1\))?(?=機車)", "", s)
    s = re.sub(r"身心\s+障礙", "身心障礙", s)
    s = re.sub(r"小時每(?=\d+元)", "每小時", s)
    s = re.sub(r"【(\d\d:\d\d)-(\d\d):59】汽車([^,]+),機車[^【]*", lambda m: f"{m[1]}-{int(m[2])+1:02}:00 {m[3]};", s)
    # Some lots publish the subscription first and the visitor rate second.
    s = re.sub(r"(?:月租|月票)[^;。]*[;。]\s*(?=(?:臨停|計時|每半?小時))", "", s)
    s = passenger_terms(s)
    s = re.sub(r"平日(?:及|、)假日(?:都是)?", "", s)
    s = re.sub(r"元/每|元/三十分鐘|元/0\.5hr", lambda m: "元/" if m[0]=="元/每" else "元/半小時", s)
    s = re.sub(r"每(半?小時)(?:收費|/)(?=\d)", r"每\1", s)
    s = re.sub(r"(?<!每)半小時/(\d+)元", r"\1元/半小時", s)
    s = re.sub(r"每半小(?:發時)?(?=\d+元)", "每半小時", s)
    s = re.sub(r"每半小時(\d+)(?=[,。;]|$)", r"每半小時\1元", s)
    s = re.sub(r"(\d+)/次", r"\1元/次", s)
    s = re.sub(r"^(?!24小時)([1-9]\d*)小時(\d+)元(?=[。;]|$)", r"\2元/\1小時", s)
    s = s.replace("24HR", "24小時").replace("當日停放最高", "當日最高")
    s = s.replace("計價至午夜12時算一日,隔日另計", "隔日另計").replace("逾日自翌日零時起算", "隔日另計")
    s = s.replace("每半小時20日元", "每半小時20元").replace("2.假:", "2.假日:")
    s = re.sub(r"^(交通局免費|免費停車場|免費場)$", "免費", s.strip())
    s = re.sub(r"(\d+)元/次\(每(\d+)小時計一次", r"\1元/\2小時(", s)
    s = re.sub(r"每次(\d+)元\(離場再停[、或]停車逾(\d+)小時", r"\1元/\2小時(", s)
    s = re.sub(r"(\d+)元/逾(\d+)小時另外計次收費", r"\1元/\2小時", s)
    s = re.sub(r"(\d+)元/hr,第一小時一律以一小時計算。停車逾一小時以上,如不逾三十分鐘者,以半小時計算。", r"第一小時\1元,第二小時起以半小時計費", s)
    s = re.sub(r"每半小時(\d+)元, *當日上限(\d+)元, *第一小時以一小時計費", lambda m: f"第一小時{2*int(m[1])}元,第二小時起{m[1]}元/半小時,當日上限{m[2]}元", s)
    s = re.sub(r"假日上午10時至下午6時(\d+元/半小時),其餘時段(\d+元/時)", r"假日10:00-18:00 \1;18:00-10:00 \2", s)
    s = s.replace("第一小時未滿30分鐘免費,超過30分鐘以一小時計", "")
    s = s.replace("19時至翌日8時", "19:00-08:00")
    s = s.replace("夜間8點至早上8點", "20:00-08:00")
    s = s.replace("收費單位以半小時計", "以半小時計算")
    s = re.sub(r"第一小時20元\(10元/半小時\),第2小時起40元/小時", "第一小時10元/半小時,第2小時起20元/半小時", s)
    s = re.sub(r"第一小時前30分鐘不收費,後30分鐘(\d+)元,1小時後30分鐘(\d+)元", r"前30分鐘免費,前每半小時\1元,後續每半小時\2元", s)
    s = re.sub(r"每30分鐘收費(?=\d+元)", "每30分鐘", s)
    if PUBLIC.search(s) and SPECIAL.search(s):
        s = PUBLIC.split(s, 1)[1]
    # Keep general caps following a concession, including a subsequent holiday tier.
    parts = re.split(r"([;。】\n])", s)
    s = "".join(SPECIAL.split(part, 1)[0] for part in parts)
    s = re.sub(r"以半小時計價", "以半小時計算", s)
    s = re.sub(r"(\d+)元/小時,超過30分鐘後未滿1小時以1小時計費\1元,第2小時起以每小時\1元\(如不足30分鐘,仍以1小時計費\)。", r"\1元/小時", s)
    s = re.sub(r"(\d+)元/小時\[夜間/凌晨\(00:00~07:59\) (\d+)元/小時\]", r"08:00-24:00 \1元/小時;00:00-08:00 \2元/小時", s)
    s = re.sub(r"AM2:00-PM17:00:(\d+)元/時,未滿15分鐘離場者,不予計費。PM17:01-AM1:59:(\d+)元/時", r"02:00-17:01 \1元/時;17:01-02:00 \2元/時", s)
    return normalize_windows(s.strip())


WEEKDAYS = "一二三四五六日"
WEEK_PREFIX = r"(?:週|周|星期|禮拜)"
WEEK_RANGE = re.compile(
    rf"{WEEK_PREFIX}[一二三四五六日天](?:\s*[至到~–\-、及和,]\s*{WEEK_PREFIX}?[一二三四五六日天])*"
    r"(?:[及和、,]國定例?假日)?"
)
WEEK_RULE = re.compile(WEEK_RANGE.pattern + r"|國定例?假日|例假日|假日|平日|上班日|工作日")


def weekday_set(label):
    """Expand both ranges (including wraparound) and explicit weekday lists."""
    text = re.sub(WEEK_PREFIX + r"|\s|[及和、,]國定例?假日", "", label).replace("天", "日")
    previous = WEEKDAYS.index(text[0])
    days = {previous}
    for sep, symbol in zip(text[1::2], text[2::2]):
        current = WEEKDAYS.index(symbol)
        if sep in "至到~–-":
            days.update((previous + n) % 7 for n in range((current-previous)%7 + 1))
        else:
            days.add(current)
        previous = current
    return days


def weekly_terms(s, arrival):
    """Select a single rate for this date. Missing or conflicting rules stay unknown."""
    if arrival is None:
        return None
    s = re.sub(r"(?:平日|假日)\(([^()]+)\)", lambda m: m[1] if WEEK_RANGE.fullmatch(m[1]) else m[0], s)
    spans = list(WEEK_RULE.finditer(s))
    if not spans:
        return None
    day = arrival.date()
    off = holiday(day)
    if off is None and DAY.search(s):
        return None
    national = (off and day.weekday() < 5) or day.isoformat() in CALENDAR["named_weekends"]
    common = s[:spans[0].start()]
    if re.search(r"營業|寒暑假|春節|連假|活動期間", s):
        return None
    candidates = []
    for j, match in enumerate(spans):
        label = match[0]
        clause = s[match.end():spans[j+1].start() if j+1 < len(spans) else len(s)]
        if "國定" in label and national:
            weight = 3
        elif WEEK_RANGE.fullmatch(label) and day.weekday() in weekday_set(label):
            weight = 2
        elif label in ("例假日","假日") and off:
            weight = 3 if national else 1
        elif label in ("平日","上班日","工作日") and not off:
            weight = 1
        else:
            continue
        candidates.append((weight, clause.strip(" :,、;。")))
    if not candidates:
        return None
    highest = max(w for w, _ in candidates)
    choices = {clause for w, clause in candidates if w == highest}
    if len(choices) != 1:
        return None
    selected = choices.pop()
    if re.search(r"當日最高上限[: ]*$", common) and re.fullmatch(r"\d+元", selected):
        return common + selected
    common_tail = re.search(r"以上皆.*", s)
    if common_tail and "以上皆" not in selected:
        selected += " " + common_tail[0]
    return selected


def has_rate(text):
    parsed = parse_fare(text)
    return any(parsed.get(k) is not None for k in ("hourly", "half_hour", "per_entry"))


def day_terms(s, is_off):
    matches = list(DAY.finditer(s))
    if not matches:
        return s
    if is_off is None:
        return None
    prefix = s[:matches[0].start()]
    groups = {True: [], False: []}
    for j, m in enumerate(matches):
        end = matches[j+1].start() if j+1 < len(matches) else len(s)
        groups["假日" in m.group()].append(s[m.end():end])
    selected = " ".join(groups[is_off])
    if not selected.strip(" ,:、;。"):
        # A common base rate can have a weekday-only cap.
        return prefix if has_rate(prefix) else None
    # Some paired rates omit the repeated unit, e.g. 平日25元/半小時、假日30元.
    if re.match(r"^\s*:?\s*\d+元(?!/)", selected):
        units = set(re.findall(r"元/(半小時|小時|30分|時|次)", s))
        if len(units) == 1 and not CAP.search(prefix):
            selected = selected.replace("元", "元/" + units.pop(), 1)
    # An unlabelled base rate can be overridden by the holiday rate.
    if has_rate(selected):
        prefix = ""
    return prefix + " " + selected


def normalize_windows(s):
    """Canonicalize explicit times, including rate-first labels like 15元/半小時(時段08-22)."""
    s = re.sub(r"(\d{1,2}:\d\d)\s*([~至–-])\s*(?:隔日|翌日)(?=\d{1,2}:)", r"\1\2", s)
    s = re.sub(r"(\d+元/(?:半小時|小時|時|30分))\((?:時段)?(\d{1,2})[-~至–](\d{1,2})時?\)",
               r"\2:00-\3:00 \1", s)
    s = re.sub(r"(?<!\d)(?<!\d:)(\d{1,2})時?[-~至–](\d{1,2})時", r"\1:00-\2:00 ", s)
    return re.sub(r"(?:日間|夜間)(?:時段)?(?=\d{1,2}:)", "", s)


def _window_quote(day, arrival, end, label):
    """Intersect the stay with actual occurrences of half-open tariff windows."""
    matches = list(WINDOW.finditer(day))
    if has_rate(day[:matches[0].start()]) or re.search(r"免費|離場|只出不進|累進|折抵", day):
        return None, UNCLEAR
    # A shared daily ceiling applies once after adding the segments.
    daily = [m for m in CAP.finditer(day) if DAILY.match(m[0])]
    separate_daily = len(daily) > 1
    if separate_daily and len(daily) != len(matches):
        return None, UNCLEAR
    midnight = arrival.replace(hour=0, minute=0, second=0, microsecond=0)
    segments = []
    for i, m in enumerate(matches):
        h1, m1, h2, m2 = map(int, m.groups())
        if any(h > 24 or minute >= 60 or (h == 24 and minute) for h, minute in ((h1,m1),(h2,m2))):
            return None, UNCLEAR
        lo, hi = (60*h1 + m1) % 1440, (60*h2 + m2) % 1440
        if lo == hi and (h1,h2) != (0,24):
            return None, UNCLEAR
        stop = matches[i+1].start() if i+1 < len(matches) else len(day)
        clause = day[m.end():stop]
        if separate_daily:
            if not (m.end() <= daily[i].start() < stop):
                return None, UNCLEAR
        elif daily:
            clause = clause.replace(daily[0][0], "")
        if CAP.search(clause) and not separate_daily and "本時段" not in clause:
            return None, UNCLEAR
        start = midnight + timedelta(minutes=lo, days=-1)
        width = timedelta(minutes=(hi-lo) % 1440 or 1440)
        while start < end:
            a, b = max(arrival, start), min(end, start+width)
            if a < b:
                segments.append((a, b, clause))
            start += timedelta(days=1)

    cursor = arrival
    details = []
    total = 0
    for a, b, clause in sorted(segments):
        if a != cursor:
            return None, "收費時段重疊或不完整，請查看收費說明。"
        cursor = b
        duration = (b-a).total_seconds()/3600
        amount, _ = _quote_period(clause, duration, None, None)
        if amount is None:
            return None, UNCLEAR
        total += amount
        details.append(f"{a:%H:%M}–{b:%H:%M} {amount} 元")
    if cursor != end:
        return None, "停留期間超出已知計費時段，請查看收費說明。"
    note = label + " · 分時估算 · " + " ＋ ".join(details)
    if daily and not separate_daily:
        cap = int(daily[0][1])
        total = min(total, cap)
        note += f" · 當日上限 {cap} 元"
    return total, note


DAILY = re.compile(r"(?:當日|每日|單日|全日)(?:當次)?(?:連續停放)?(?:收費)?(?:最高|上限)")


CAP_24 = re.compile(
    r"(?:(?:每|連續(?:停放)?)?24小時(?:內)?(?:連續停放)?(?:收費)?(?:最高上限|最高|上限)"
    r"|(?:最高|上限)(?:收費)?24小時)(?:收費)?(?:金額)?[為:]?\$?(\d+)元"
)


def _quote_cycle(s, hours, arrival, cap, cycle=24):
    """Price fixed-rate blocks measured from entry, with no reset at midnight."""
    base = CAP_24.sub("", s) if cycle == 24 else s
    if (DAY.search(base) or WEEK_RANGE.search(base)
            or re.search(r"最高|上限|24小時|每次|計次|元/次|元/\d+小時|第一小時", base)):
        return None, f"連續 {cycle} 小時上限另含其他計費條件，請確認收費方式。"
    if hours <= 0:
        return None, UNCLEAR
    full, remainder = divmod(hours, cycle)
    total = 0
    for count, duration in ((int(full), cycle), (1, remainder)):
        if not count or not duration:
            continue
        amount, note = _quote_period(base, duration, arrival, None, stay_hours=hours)
        if amount is None:
            return None, note
        total += count * min(amount, cap)
    return total, f"{note} · 自進場起每 {cycle} 小時上限 {cap} 元"


ENTRY_CAP = re.compile(
    r"(?:當次|單次|每次|本次)(?:停車|停放)?(?:收費)?(?:最高上限|最高|上限)"
    r"(?:收費|金額|車資|費用)?[為:]?\$?(\d+)元"
)


def _quote_entry(s, hours, arrival):
    """Cap one uninterrupted stay once. Select day-specific limits at entry."""
    if WEEK_RANGE.search(s) or WINDOW.search(s) or "24小時" in s:
        return None, UNCLEAR
    basis = ""
    if DAY.search(s):
        off = holiday(arrival.date()) if arrival is not None else None
        if off is None:
            return None, "請確認進場日期適用的當次上限。"
        # Only the cap may vary by date across midnight, not the underlying unit price.
        base = ENTRY_CAP.sub("", s)
        if (arrival + timedelta(hours=hours) - timedelta(microseconds=1)).date() != arrival.date():
            if has_rate(base[DAY.search(base).start():]):
                return None, "跨日單價可能改變，請確認收費方式。"
        s = day_terms(s, off)
        if s is None:
            return None, UNCLEAR
        basis = " · 按假日進場估算" if off else " · 按平日進場估算"
    limits = ENTRY_CAP.findall(s)
    base = ENTRY_CAP.sub("", s)
    if len(limits) != 1 or re.search(r"最高|上限", base):
        return None, UNCLEAR
    amount, note = _quote_period(base, hours, arrival, None)
    if amount is None:
        return None, note
    cap = int(limits[0])
    return min(amount, cap), f"{note}{basis} · 當次上限 {cap} 元"


FREE_TIME = re.compile(
    r"(?P<before>前|未滿|不滿|未達|緩衝)?(?P<minutes>\d+分鐘|半小時|二十分鐘|三十分鐘)"
    r"(?P<condition>以?內|離場|緩衝)?(?:離場)?(?:者)?[,]?(?:免費|不收費|免收費)"
)
FROM_ENTRY = re.compile(r"(?:自|從|依)(?:進場|入場|停車開始)|回溯|全程計費|全額計費|含免費時段")
EXCESS_ONLY = re.compile(r"僅收超|只計超|超出部分|超過部分|扣除(?:前|免費)|第31分鐘起")


def _visitor_windows(rate, arrival, hours):
    end = arrival + timedelta(hours=hours)
    start = arrival
    total = 0
    while start < end:
        day = 8 <= start.hour < 19
        boundary = start.replace(hour=19 if day else 8, minute=0, second=0, microsecond=0)
        if start.hour >= 19:
            boundary += timedelta(days=1)
        stop = min(end, boundary)
        units = math.ceil((stop-start).total_seconds()/3600)
        if day:
            off = holiday(start.date())
            if off is None or (not off and start.month in (1,2,7,8)):
                return None, "需確認寒暑假日期。"
            total += units * int(rate[2 if off else 1])
        else:
            total += int(rate[3]) * (1 if rate[4]=="次" else units)
        start = stop
    return total, "一般訪客 · 日間按小時，夜間按公告單位"


def _night_limit(base, arrival, hours, ceiling, opening, closing):
    """Bill each started unit once. Attribute it to its start date and cap window."""
    end = arrival + timedelta(hours=hours)
    unit_start = arrival
    daily_spend = {}
    night_spend = {}
    total = 0
    while unit_start < end:
        date = unit_start.date()
        part = (weekly_terms(base, unit_start) if WEEK_RANGE.search(base)
                else day_terms(base, holiday(date)))
        if not part:
            return None, UNCLEAR
        cap = CAP.search(part)
        tariff = CAP.sub("", part)
        fare = parse_fare(tariff)
        minutes = 30 if fare["half_hour"] is not None else 60
        amount, _ = _quote_period(tariff, minutes/60, unit_start, None)
        if amount is None or (fare["half_hour"] is None and fare["hourly"] is None):
            return None, UNCLEAR
        if cap:
            amount = min(amount, int(cap[1])-daily_spend.get(date, 0))
        minute = unit_start.hour*60 + unit_start.minute
        if (minute-opening) % 1440 < (closing-opening) % 1440:
            night = date - timedelta(days=int(minute < opening))
            amount = min(amount, ceiling-night_spend.get(night, 0))
            night_spend[night] = night_spend.get(night, 0) + amount
        daily_spend[date] = daily_spend.get(date, 0) + amount
        total += amount
        unit_start += timedelta(minutes=minutes)
    return total, f"按計費單位起始時間計價 · 時段上限 {ceiling} 元"


ENTRY_STATUS = r"(?:只出不進|禁止(?:進|入)場|不開放(?:進|入)場)"
ENTRY_WINDOW = re.compile(
    r"(?<!\d)(\d{1,2})(?::(\d{2})|時)?\s*[-~至–]\s*(?:隔日|翌日|次日)?"
    r"(\d{1,2})(?::(\d{2})|時)?\s*(?:車輛)?\s*" + ENTRY_STATUS
)


def entry_terms(text, arrival):
    """Check local entry time before vehicle parsing can discard a shared restriction."""
    if not re.search(ENTRY_STATUS, text):
        return text, ""
    if arrival is None:
        return None, "需有抵達時間才能確認是否開放進場。"
    text = unicodedata.normalize("NFKC", text)
    minute = arrival.hour * 60 + arrival.minute
    for window in ENTRY_WINDOW.finditer(text):
        h1, m1, h2, m2 = (int(v or 0) for v in window.groups())
        if h1 >= 24 or h2 > 24 or (h2 == 24 and m2) or max(m1,m2) >= 60:
            return None, "入場限制時間格式不明。"
        start, stop = h1*60+m1, h2*60+m2
        if start == stop:
            return None, "入場限制時段不明。"
        if (minute-start) % 1440 < (stop-start) % 1440 or stop-start == 1440:
            return None, "抵達時禁止進場。"
    cleaned = ENTRY_WINDOW.sub("", text)
    if re.search(ENTRY_STATUS, cleaned):
        return None, "入場限制條件不明。"
    return cleaned, ""


def quote(text, hours, arrival=None, manual=None):
    amount, note = _quote_actual(text, hours, arrival, manual)
    if 0 < hours < 0.5 and amount is not None and amount > 0:
        # Entry concessions are decided using the real stay. Charge the one-hour
        # minimum using the arrival tariff, without adding a fictional exit date.
        first_hour, basis = _quote_actual(text, 1, arrival, manual)
        if first_hour is None:
            return None, basis
        return max(amount, first_hour), basis + " · 未滿半小時按一小時計費"
    return amount, note


def _quote_actual(text, hours, arrival, manual):
    """Apply any entry concession once, before splitting the charge into periods."""
    text, reason = entry_terms(text or "", arrival)
    if text is None:
        return None, reason
    s = general_terms(text)
    if not manual and "第一小時未滿30分鐘免費" in (text or ""):
        if hours < .5:
            return 0, "首半小時內離場免費"
        hours = max(hours, 1)
    if not manual and arrival and hours > 0:
        end = arrival + timedelta(hours=hours)
        if "春節連假期間" in s and arrival.month >= 3 and arrival.year == end.year:
            s = s.split("春節連假期間")[0]
        # Convert postfix day labels into the same notation as other date tariffs.
        s = re.sub(r"(\d+)/[Hh]\((平日|假日|[一二三四五六日])\)",
                   lambda m: (m[2] if len(m[2]) > 1 else "週"+m[2]) + "每小時"+m[1]+"元 ", s)
        if "上班日7–18(累進費率)" in s:
            off = holiday(arrival.date())
            if end.date() != arrival.date() or off is None or arrival.hour < 7 or end > arrival.replace(hour=22, minute=0, second=0, microsecond=0):
                return None, "未列出此時段的費率。"
            rates = re.search(r"1小時(\d+)元\(30分鐘內離場免費\)、2小時(\d+)元、3小時起(\d+)元\(半小時計價\);上班日18–22、假日7–22:(\d+)元/30分", s)
            if not rates:
                return None, UNCLEAR
            boundary = arrival.replace(hour=18, minute=0, second=0, microsecond=0)
            daytime = 0 if off else max(0, (min(boundary, end)-arrival).total_seconds()/3600)
            if daytime and hours <= .5:
                return 0, "上班日日間半小時內離場免費"
            units = math.ceil(daytime*2)
            cost = sum(int(rates[min(i//2+1,3)])/2 for i in range(units))
            return cost + math.ceil(round((hours-daytime)*2,8))*int(rates[4]), "日間累進及晚間分段計費"
        if "未滿15分鐘離場者" in (text or "") and "AM2:00" in text and 120 <= arrival.hour*60+arrival.minute < 1021 and hours < .25:
            return 0, "日間未滿 15 分鐘免費"
        if "假日全日及平日" in s:
            match = re.fullmatch(r"平日(.+?);假日全日及平日(\d\d:\d\d-\d\d:\d\d)(每小時\d+元)。?", s)
            if match:
                s = f"平日{match[1]};{match[2]} {match[3]};假日{match[3]}"
        museum = re.search(r"8:00-19:00 】平日(\d+)元/時,假日及寒暑假(\d+)元/時【19:00-08:00】(\d+)元/(次|時)", s)
        if museum:
            if "進場未滿半小時免費" in (text or "") and hours < .5:
                return 0, "進場未滿半小時免費"
            return _visitor_windows(museum, arrival, hours)
        night = re.search(WINDOW.pattern + r"\s*[,，]?\s*(?:最高)?上限\s*(\d+)元", s)
        if night and has_rate(s[:night.start()]) and not WINDOW.search(s[:night.start()]):
            opening = int(night[1])*60 + int(night[2])
            closing = int(night[3])*60 + int(night[4])
            if 0 <= closing < opening < 1440:
                base = s[:night.start()].removesuffix("夜間優惠:")
                return _night_limit(base, arrival, hours, int(night[5]), opening, closing)
    if manual:
        return _quote_stay(s, hours, arrival, manual)
    if "第一小時免費" in s and "第三小時起" in s:
        costs = re.search(r"第一小時免費,第二小時起每半小時(\d+)元,第三小時起每半小時(\d+)元", s)
        if costs and not CAP.search(s):
            units = max(0, math.ceil(hours*2)-2)
            return min(2, units)*int(costs[1])+max(0, units-2)*int(costs[2]), "首小時免費 · 第二、三小時分段計費"
    # A parenthetical shared concession following both prices applies on either day.
    s = re.sub(r"(平日[^();。]*假日[^();。]*)\((30分鐘內離場免費),", r"\2,\1(", s)
    free = FREE_TIME.search(s)
    if not free:
        return _quote_stay(s, hours, arrival)
    # Do not generalize a concession restricted to a particular day or time window.
    before = s[:free.start()]
    if DAY.search(before) or WEEK_RANGE.search(before) or WINDOW.search(before):
        return _quote_stay(s, hours, arrival)
    token = free["minutes"]
    limit = {"半小時": 30, "二十分鐘": 20, "三十分鐘": 30}.get(token)
    if limit is None:
        limit = int(token[:-2])
    minutes = round(hours * 60, 8)
    strict = free["before"] in ("未滿", "不滿", "未達")
    if minutes < limit or (not strict and minutes == limit):
        return 0, "一般小汽車臨停 · 符合免費離場時間"
    deduct = free["before"] == "前" and not free["condition"]
    if EXCESS_ONLY.search(s):
        deduct = True
    if FROM_ENTRY.search(s):
        deduct = False
    # A separate post-hour rounding rule is not a second entry discount.
    remainder = s[:free.start()] + s[free.end():]
    if deduct:
        if "第一小時前" in s or (hours > 24 and "24小時" in s):
            return None, UNCLEAR
        hours = (minutes - limit) / 60
        if arrival is not None:
            arrival = arrival + timedelta(minutes=limit)
        basis = f"估算扣除前 {limit} 分鐘"
    else:
        basis = "超出免費條件，自進場計費"
    amount, note = _quote_stay(remainder, hours, arrival)
    return amount, f"{note} · {basis}" if amount is not None else note


def _quote_stay(s, hours, arrival, manual=None):
    normalized = re.sub(r"\s+", "", s)
    cycle = re.search(r"(當日)?(?:進場|入場)?(每)?([1-9]\d?)小時(?:內)?(?:連續停放)?最高(?:收費|收)?(\d+)元", normalized)
    if not manual and cycle and 0 < int(cycle[3]) < 24:
        width = int(cycle[3])
        if hours > width and not cycle[2]:
            return None, "未載明超過上限時段後的費率。"
        base = normalized[:cycle.start()] + normalized[cycle.end():]
        amount, note = _quote_cycle(base, hours, arrival, int(cycle[4]), width)
        if amount is not None and not cycle[2]:
            note = note.replace("自進場起每", "自進場起前")
        return amount, note
    if not manual and ENTRY_CAP.search(normalized) and not DAILY.search(normalized):
        return _quote_entry(normalized, hours, arrival)
    if not manual and "24小時" in normalized:
        limits = CAP_24.findall(normalized)
        if len(limits) == 1:
            return _quote_cycle(normalized, hours, arrival, int(limits[0]))
        if limits or re.search(r"24小時[:為]?\$?\d+元", normalized):
            return None, "請確認 24 小時費率是定額或上限。"
    daily = manual.get("daily_cap") is not None if manual else bool(DAILY.search(normalized))
    by_date = not manual and (DAY.search(s) or WEEK_RANGE.search(s))
    if arrival is None or (not daily and (WINDOW.search(s) or (not by_date and CAP.search(s)) or "跨日不" in s)):
        return _quote_period(s, hours, arrival, manual)
    end = arrival + timedelta(hours=hours)
    midnight = arrival.replace(hour=0, minute=0, second=0, microsecond=0) + timedelta(days=1)
    if end <= midnight:
        return _quote_period(s, hours, arrival, manual)
    reset = re.search(r"(?:跨日|隔日|翌日|次日)(?:則)?(?:重新|另行|另)(?:計|收)", normalized)
    if not reset and not WINDOW.search(s) and "當日當次" not in s:
        total = 0
        start = arrival
        while start < end:
            stop = min(end, midnight)
            part = weekly_terms(s, start) if WEEK_RANGE.search(s) else s
            if part is not None and DAY.search(part):
                part = day_terms(part, holiday(start.date()))
            if part is None:
                return None, UNCLEAR
            caps = CAP.findall(part)
            if len(set(caps)) > 1:
                return None, UNCLEAR
            base = CAP.sub("", part)
            fee = dict(manual, daily_cap=None) if manual else None
            # Use cumulative billing units so a unit already started before
            # midnight cannot be charged again on the next calendar date.
            elapsed = (stop-arrival).total_seconds()/3600
            prior = (start-arrival).total_seconds()/3600
            current, note = _quote_period(base, elapsed, start, fee)
            previous = _quote_period(base, prior, start, fee)[0] if prior else 0
            if current is None or previous is None:
                return None, UNCLEAR
            cap = manual.get("daily_cap") if manual else int(caps[0]) if caps else None
            delta = current - previous
            total += min(delta,cap) if cap is not None else delta
            start = stop
            midnight += timedelta(days=1)
        return total, "跨日連續計費 · 依各日公告費率與上限估算"
    if not manual and daily and not by_date and not WINDOW.search(s) and re.search(r"第一小時|前每半小時", s):
        # Attribute each started billing unit to its start date, preserving tier position.
        caps = CAP.findall(s)
        if len(caps) != 1:
            return None, UNCLEAR
        total = previous = 0
        while True:
            elapsed = (min(midnight, end) - arrival).total_seconds()/3600
            cumulative = _tier_cost(s, elapsed)
            if cumulative is None:
                return None, UNCLEAR
            total += min(int(caps[0]), cumulative - previous)
            if midnight >= end:
                return total, "首段只計一次 · 每日分別套用上限"
            previous = cumulative
            midnight += timedelta(days=1)
    if not manual and "當日當次" in normalized:
        return None, UNCLEAR
    total = 0
    details = []
    start = arrival
    while start < end:
        stop = min(end, midnight)
        duration = (stop-start).total_seconds() / 3600
        amount, note = _quote_period(s, duration, start, manual, stay_hours=hours)
        if amount is None:
            return None, f"{start:%m/%d} {note}"
        total += amount
        details.append(f"{start:%m/%d} {amount} 元")
        start = stop
        midnight += timedelta(days=1)
    return total, "一般小汽車臨停 · 跨日分段 · " + " ＋ ".join(details)


# A rate is (minutes per billing unit, dollars per unit). Round each tier separately.
UNITS = {"時": 60, "小時": 60, "hr": 60, "半小時": 30, "30分鐘": 30, "15分鐘": 15}
UNIT = "|".join(UNITS)


def _tier_rate(clause):
    clause = re.sub(r"^(半小時|15分鐘)計費[,、]?", "", clause)
    explicit = re.fullmatch(rf"以?每({UNIT})(?:收費)?(\d+)元", clause)
    if explicit:
        return UNITS[explicit[1]], int(explicit[2])
    price = re.fullmatch(rf"(\d+)元(?:/({UNIT}))?", clause)
    if price:
        return UNITS[price[2] or "小時"], int(price[1])
    return None


def _tier_cost(part, hours):
    text = re.sub(r"\s+", "", part).lower().translate(str.maketrans("一二三四五", "12345"))
    text = CAP.sub("", text).strip("。,;:、()")
    text = re.sub(r"^(?:臨時停車|計時收費|臨停|計時停車):?", "", text)
    half = re.search(r"前每半小時(\d+)元,後續每半小時(\d+)元", text)
    if half:
        return int(half[1]) + max(0, math.ceil(hours*2)-1)*int(half[2])
    text = text.replace("首小時", "第1小時").replace("第1小時", "前1小時")
    text = text.replace("爾後", "第2小時起").replace("之後", "第2小時起")
    match = re.fullmatch(r"(?:前(\d+)小時)?(.+?)[,、;。]?第(\d+)小時(起)?(.+)", text)
    if not match:
        return None
    first_hours = int(match[1] or 1)
    if first_hours < 1 or int(match[3]) != first_hours + 1:
        return None
    if not match[4] and hours > first_hours + 1:
        return None  # The price for later hours was not stated.
    first = _tier_rate(match[2])
    if first is None or (first_hours > 1 and re.fullmatch(r"\d+元", match[2])):
        return None
    later = _tier_rate(match[5])
    if match[5] == "以半小時計費" and first[0] == 60 and first[1] % 2 == 0:
        later = (30, first[1] // 2)
    if later is None:
        return None
    minutes = round(hours * 60, 8)
    boundary = first_hours * 60
    return (math.ceil(min(minutes, boundary) / first[0]) * first[1]
            + math.ceil(max(0, minutes - boundary) / later[0]) * later[1])


def _quote_period(s, hours, arrival, manual, *, stay_hours=None):
    if manual:
        return estimate_cost(manual, hours), "一般小汽車臨停 · 人工整理費率"
    end = arrival + timedelta(hours=hours) if arrival is not None else None
    season = re.search(r"\(1月,3-9月\)淡季(.+?)\(2月,10-12月\)旺季(.+)", s)
    if season:
        if not arrival:
            return None, UNCLEAR
        s = season[2 if arrival.month in (2,10,11,12) else 1]
    weekly = WEEK_RANGE.search(s)
    if weekly:
        if arrival is None or arrival.date() != (end - timedelta(microseconds=1)).date():
            return None, "請確認抵達日期及跨日費率。"
        s = weekly_terms(s, arrival)
        if s is None:
            return None, f"週{WEEKDAYS[arrival.weekday()]}適用費率未列明或無法確認。"
    dated = DAY.search(s)
    if (dated or WINDOW.search(s)) and arrival is None:
        return None, "請指定抵達時間，以確認適用費率。"
    off = holiday(arrival.date()) if dated else None
    if dated and off is None:
        return None, "抵達日期超出已收錄的假日行事曆。"
    if re.search(r"週[一二三四五六日]|星期|禮拜|累進|活動期間|演唱會|其餘時段|夜間|日間|時段\d|上午|下午|春節|連假|翌日|跨夜", s):
        return None, UNCLEAR
    if end and (end - timedelta(microseconds=1)).date() != arrival.date() and (dated or CAP.search(s)) and not WINDOW.search(s):
        return None, "跨日費率或上限可能重算，請查看收費說明。"
    day = day_terms(s, off)
    if day is None:
        return None, UNCLEAR
    part = day
    label = "一般小汽車臨停"
    if dated:
        label += " · 假日" if off else " · 平日"
    if weekly:
        label += f" · 週{WEEKDAYS[arrival.weekday()]}適用費率"
    if WINDOW.search(day):
        return _window_quote(day, arrival, end, label)
    free = re.search(r"(\d+)分鐘內(?:離場)?(?:者)?免費", part)
    if free and (hours if stay_hours is None else stay_hours)*60 <= int(free[1]):
        return 0, label + " · 免費時段"
    if re.fullmatch(r"[\s:。]*(?:未收費|不收費|免費|免費停車)[\s。]*", part):
        return 0, label + " · 免費"
    caps = set(CAP.findall(part))
    if DAILY.search(re.sub(r"\s+", "", part)) and not caps:
        return None, UNCLEAR
    if len(caps) > 1:
        return None, UNCLEAR
    # Some hourly lots waive a remainder shorter than half an hour after hour one.
    if re.search(r"每逾1小時者,停車時數未滿半小時免費,逾半小時以上者以1小時計費", part):
        hourly = _first(RE_HOUR, part)
        if hourly is None or stay_hours is not None:
            return None, UNCLEAR
        whole, extra = divmod(round(hours * 60, 8), 60)
        cost = hourly * max(1, int(whole) + int(extra >= 30))
        if caps:
            cost = min(cost, int(next(iter(caps))))
        return cost, label + f" · 每小時 {hourly} 元，續停未滿半小時免計"
    if re.search(r"前每半小時|第[一二三四五1-9]|首小時|爾後|前[一二三四五\d]+小時|前半小時免費|每逾|每增加|前\d+分鐘免費", part):
        cost = _tier_cost(part, hours)
        if cost is None or (stay_hours is not None and stay_hours != hours):
            return None, UNCLEAR
        if caps:
            cost = min(cost, int(next(iter(caps))))
        return cost, label + " · 首段及續停分段計費"
    fare = parse_fare(part)
    if caps:
        fare["daily_cap"] = int(caps.pop())
    block = re.search(r"(?:計次)?\s*(\d+)元/(\d+)小時", part)
    if block and int(block[2]) > 0:
        amount = math.ceil(hours/int(block[2]))*int(block[1])
        if fare["daily_cap"] is not None:
            amount = min(amount, fare["daily_cap"])
        return amount, label + " · " + block.group()
    for patterns in (RE_HALF, RE_HOUR, RE_ONCE):
        if len({m[1] for pat in patterns for m in pat.finditer(part)}) > 1:
            return None, UNCLEAR
    if fare["hourly"] is not None and fare["half_hour"] is not None and fare["hourly"] != 2 * fare["half_hour"]:
        return None, UNCLEAR
    if fare["per_entry"] is not None and (fare["hourly"] is not None or fare["half_hour"] is not None):
        return None, UNCLEAR
    if re.search(r"(?:未滿|不足)(?:一|1)小時(?:者)?以(?:一|1)小時(?:計|收)", part):
        hours = max(1, hours)
        label += " · 首小時最低收費"
    cost = estimate_cost(fare, hours)
    if cost is None:
        return None, UNCLEAR
    for key, unit in (("half_hour","每半小時"), ("hourly","每小時"), ("per_entry","每次")):
        if fare[key] is not None:
            label += f" · {unit} {fare[key]} 元"
            break
    if fare["daily_cap"] is not None:
        label += f" · 上限 {fare['daily_cap']} 元"
    return cost, label
