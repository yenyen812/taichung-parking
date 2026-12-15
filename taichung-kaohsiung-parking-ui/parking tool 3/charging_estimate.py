"""EV energy, duration and visitor fees based on the selected connector."""
from datetime import timedelta
import math
import re
import unicodedata

from fares import holiday, quote


def normalized(text):
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", text or "")).strip("。")


NUMBER = r"\d+(?:\.\d+)?"
CLOCK = r"\d{1,2}:\d{2}"


def scheduled_cost(rate, start, hours, kw):
    """Intersect the actual charging session with each applicable tariff period."""
    if start is None or hours is None:
        return None
    pattern = rf"計度/(?:(平日|假日|週末)/)?(?:非尖峰|離峰|尖峰|半尖峰|一般時段|一般|固定)?(?:\((假日)\))?/?([*\d:~\-]+)?/?({NUMBER})元(?:每度)?"
    clauses = re.split(r"[,;、]?(?=計度/)", rate)
    windows = []
    for clause in filter(None,clauses):
        match = re.fullmatch(pattern,clause.rstrip(",;、"))
        if not match:
            return None
        day, special, times, price = match.groups()
        for period in (times or "00:00-24:00").strip("*").split("*"):
            clock = re.fullmatch(r"(\d{1,2}):(\d\d)[~-](\d{1,2}):(\d\d)",period)
            if not clock:
                return None
            h1,m1,h2,m2 = map(int,clock.groups())
            if m1>=60 or m2>=60 or h1>=24 or h2>24 or (h2==24 and m2):
                return None
            windows.append((day or special,h1*60+m1,h2*60+m2,float(price)))
    # Adjacent periods written 14:59 / 15:00 include the final minute.
    midnight = start.replace(hour=0, minute=0, second=0, microsecond=0)
    finish = start + timedelta(hours=hours)
    boundaries = {start,finish}
    spans = []
    date = midnight-timedelta(days=1)
    while date < finish:
        off = holiday(date.date())
        if off is None and any(w[0] in ("平日","假日") for w in windows):
            return None
        applicable = [w for w in windows if (w[0]=="週末" and date.weekday()>=5)
                      or (w[0]=="假日" and off) or (w[0]=="平日" and not off)]
        if not applicable:
            applicable = [w for w in windows if w[0] is None]
        begins = {w[1] for w in applicable}
        for _,begin,end,price in applicable:
            if end%1440 not in begins and (end+1)%1440 in begins:
                end += 1
            if end<=begin:
                end += 1440
            a=max(start,date+timedelta(minutes=begin))
            b=min(finish,date+timedelta(minutes=end))
            if a<b:
                spans.append((a,b,price))
                boundaries.update((a,b))
        date+=timedelta(days=1)
    total=0
    ordered=sorted(boundaries)
    for a,b in zip(ordered,ordered[1:]):
        prices={price for lo,hi,price in spans if lo<=a and b<=hi}
        if len(prices)!=1:
            return None
        total+=(b-a).total_seconds()/3600*kw*prices.pop()
    return total


def select_charge_clause(rate, kw, modes):
    rate = re.sub(r"(AC|DC)樁以[度分]計費:",r"\1:",rate)
    rate = re.sub(r"(?:計度/(?:固定|00:00-24:00)/)?(超快充|慢充|快充)[,:]?",r";\1:",rate)
    rate = re.sub(r"[/;,、。]+(?=(?:AC|DC|超快充|快充|慢充):)", ";",rate).strip(";")
    parts=re.split(r"(?:^|;)(AC|DC|慢充|快充|超快充):",rate)
    if len(parts)>1 and not parts[0]:
        labels = list(zip(parts[1::2],parts[2::2]))
        selected=[v for k,v in labels if modes==({1} if k in ("AC","慢充") else {2})]
        if len(set(selected))!=1:
            return None
        rate=selected[0]
    power_rows = re.split(r"[;。]",rate)
    if len(power_rows)>1 and all(re.match(r"\d+(?:\.\d+)?kw",p,re.I) for p in power_rows):
        selected=[p for p in power_rows if float(re.match(NUMBER,p)[0])==kw]
        return selected[0] if len(selected)==1 else None
    return rate


def charging_cost(text, kwh, hours, kw, modes, start=None):
    rate = normalized(text)
    rate = rate.replace("〜","~").replace("計量","計度").removeprefix("依電表")
    rate = rate.replace("充電費率依市府公告","").replace("每度電費","每度電")
    rate = re.sub(r"計度/非會員/([^,;]+)[,;]計度/會員/[^,;]+",r"\1",rate)
    rate = rate.replace("固定/計度/","計度/固定/").replace("每度/","每度")
    rate = re.sub(r"^(?:NT|\$)("+NUMBER+r")/(度|kwh)$",r"\1元/\2",rate,flags=re.I)
    rate = re.sub(r"^(計度/固定/)("+NUMBER+r")每度$",r"\1\2元每度",rate)
    rate = re.sub(r"^(?:計度/固定/)?("+NUMBER+r")元(AC|DC)(\d+kw)?每度$",
                  lambda m: m[2]+":"+(m[3] or "")+m[1]+"元/度",rate,flags=re.I)
    rate = rate.replace("週末離峰/","週末/離峰/").removeprefix("浮動費率,")
    rate = re.sub(r"(\d{2}:\d{2})(?=\d{2}:\d{2})",r"\1-",rate)
    rate = select_charge_clause(rate,kw,modes)
    if rate is None:
        return None
    rate = re.split(r"(?:[/(,]*充電完成未離開|[,/]?久佔費另計|/充飽未離場)",rate)[0].rstrip(",/")
    if re.match(r"計度/(?:非尖峰|離峰|尖峰|一般|週末|平日|假日)", rate):
        return scheduled_cost(rate, start, hours, kw)
    if rate in ("免費", "免收費", "尚未收費", "充電免費","不收費"):
        return 0
    rate = re.sub(r"^(?:計度|計分|計時)/?(?:固定/|每日/|00:00-24:00/)?", "", rate)
    rate = rate.removeprefix("充電費率依市府公告").removeprefix("以度收費")
    power = re.match(r"(\d+(?:\.\d+)?)kw", rate, re.I)
    if power:
        if kw != float(power[1]):
            return None
        rate = rate[power.end():]
    for label, code in [("快充", 2), ("慢充", 1)]:
        if rate.startswith(label):
            if modes != {code}:
                return None
            rate = rate[len(label):]
    price = r"(\d+(?:\.\d+)?)"
    for unit, quantity in [(r"(?:度電?|kwh)", kwh),
                           (r"分(?:鐘)?", None if hours is None else math.ceil(round(hours*60, 8))),
                           (r"(?:小時|時)", None if hours is None else math.ceil(round(hours, 8)))]:
        for pattern in [rf"(?:每1?|一|1){unit}{price}元", rf"{price}元(?:每|/每?)1?{unit}"]:
            match = re.fullmatch(pattern, rate, re.I)
            if match and quantity is not None:
                return float(match[1])*quantity
    return None


def parking_cost(text, hours, start):
    rate = normalized(text)
    if rate in ("免費", "免停車費", "停車免費", "免收停車費"):
        return 0
    if hours is None or not rate:
        return None
    rate = re.sub(r"^(.+?)&館內消費折抵https?://.*$", r"\1", rate)
    rate = re.sub(r"(?:計時|計次)/(?:固定/|每日/)?", "", rate)
    rate = re.sub(r"/每日最高/(\d+)元每日", r",每日上限\1元", rate)
    rate = rate.replace("平日/", "平日").replace("假日/", "假日").removesuffix("/每日")
    rate = re.sub(r"(\d+)元每(半小時|小時)", r"\1元/\2", rate)
    rate = re.sub(r"(\d+)元/每(\d+)小時", r"\1元/\2小時", rate)
    rate = re.sub(r"30分鐘(\d+)元", r"每半小時\1元", rate)
    if re.search(r"依現場|依公告|依場域|月租車位|元[/每]度", rate):
        return None
    return quote(rate, hours, start)[0]


def estimate(current, target, capacity, kw, modes, energy_rate, parking_rate, start):
    kwh = capacity*(target-current)/100
    if kwh < 0:
        raise ValueError("目標電量需大於或等於目前電量")
    if kwh == 0:
        return 0, 0, 0, 0
    hours = kwh/kw if kw else None
    return kwh, hours, charging_cost(energy_rate,kwh,hours,kw,modes,start), parking_cost(parking_rate,hours,start)
