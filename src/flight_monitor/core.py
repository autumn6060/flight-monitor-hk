"""核心邏輯：航線、淡旺季、優惠文解析、行李判斷、統計。"""
from __future__ import annotations

import hashlib
import re
import statistics
from dataclasses import dataclass, field, asdict
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import yaml

HKT = timezone(timedelta(hours=8))


def load_config(path: str | Path) -> dict:
    with open(path, encoding="utf-8") as f:
        return yaml.safe_load(f)


@dataclass
class Route:
    origin: str
    origin_name: str
    dest: str
    dest_name: str
    region: str
    reference_avg_hkd: int
    haul: str  # short | long

    @property
    def key(self) -> str:
        return f"{self.origin}-{self.dest}"

    @property
    def label(self) -> str:
        return f"{self.origin_name} → {self.dest_name}"


def build_routes(cfg: dict) -> list[Route]:
    routes: list[Route] = []
    for haul in ("short", "long"):
        for o in cfg[f"origins_{haul}"]:
            for d in cfg[f"destinations_{haul}"]:
                routes.append(Route(
                    origin=o["code"], origin_name=o["name"],
                    dest=d["code"], dest_name=d["name"], region=d["region"],
                    reference_avg_hkd=int(d["reference_avg_hkd"]), haul=haul,
                ))
    for r in cfg.get("extra_routes", []):
        routes.append(Route(
            origin=r["origin"], origin_name=r["origin_name"],
            dest=r["dest"], dest_name=r["dest_name"], region=r["region"],
            reference_avg_hkd=int(r["reference_avg_hkd"]), haul="long",
        ))
    return routes


# ---------------------------------------------------------------- 淡旺季
def _md_in_range(md: str, start: str, end: str) -> bool:
    if start <= end:
        return start <= md <= end
    return md >= start or md <= end  # 跨年


def season_of(cfg: dict, depart: date | None, region: str = "") -> str:
    """回傳 '旺季' / '淡季' / '未定'（冇出發日期）。"""
    if depart is None:
        return "未定"
    peak = cfg.get("peak_season", {})
    md = depart.strftime("%m-%d")
    for w in peak.get("recurring", []):
        if _md_in_range(md, w["start"], w["end"]):
            return "旺季"
    if region == "日本":
        for w in peak.get("japan_only", []):
            if _md_in_range(md, w["start"], w["end"]):
                return "旺季"
    for w in peak.get("dated", []):
        if date.fromisoformat(w["start"]) <= depart <= date.fromisoformat(w["end"]):
            return "旺季"
    return "淡季"


def peak_window_names(cfg: dict) -> list[str]:
    peak = cfg.get("peak_season", {})
    names = [w["name"] for w in peak.get("recurring", [])]
    names += [f"{w['name']}（日本）" for w in peak.get("japan_only", [])]
    names += [w["name"] for w in peak.get("dated", [])]
    return names


# ---------------------------------------------------------------- 觀察紀錄
@dataclass
class Observation:
    source: str                 # google_flights / travelpayouts / meethk / flyday / flyagain / cheapflightradar / seed
    source_name: str
    origin: str
    origin_name: str
    dest: str
    dest_name: str
    region: str
    price_hkd: int
    trip_type: str = "來回"      # 來回 / 單程
    depart_date: str | None = None
    # True = 來源只講月份／月份範圍，depart_date 係用月中（15 號）
    # 做代表嚟分淡旺季，唔係真係嗰日有平飛，顯示時唔可以寫到實一實。
    depart_date_approx: bool = False
    return_date: str | None = None
    airline: str = ""
    stops: str = ""
    # included = 已包 >=20kg 寄艙；not_included = 明確不包；unknown = 未註明
    baggage: str = "unknown"
    baggage_note: str = ""
    url: str = ""
    title: str = ""
    observed_at: str = field(default_factory=lambda: datetime.now(HKT).isoformat(timespec="seconds"))

    @property
    def route_key(self) -> str:
        return f"{self.origin}-{self.dest}"

    def season(self, cfg: dict) -> str:
        d = date.fromisoformat(self.depart_date) if self.depart_date else None
        return season_of(cfg, d, self.region)

    def depart_date_label(self) -> str:
        """顯示用出發日期。推測日期只講月份，唔扮有實日。"""
        if not self.depart_date:
            return ""
        if self.depart_date_approx:
            d = date.fromisoformat(self.depart_date)
            return f"約 {d.year} 年 {d.month} 月（指定日子）"
        return self.depart_date

    def est_total_with_baggage(self, cfg: dict) -> int:
        """連 20kg 行李嘅估計總價（比較基準）。"""
        if self.baggage == "not_included":
            addon = cfg["baggage"]["estimated_addon_roundtrip_hkd"].get(self.region, 600)
            if self.trip_type == "單程":
                addon = addon // 2
            return self.price_hkd + int(addon)
        return self.price_hkd

    def baggage_remark(self, cfg: dict) -> str:
        kg = cfg["baggage"]["required_checked_kg"]
        if self.baggage == "included":
            return self.baggage_note or f"已包寄艙行李（≥{kg}kg）"
        if self.baggage == "not_included":
            addon = self.est_total_with_baggage(cfg) - self.price_hkd
            return (f"⚠️ 不包寄艙行李，需另加 {kg}kg"
                    f"（估計加 HK${addon:,}，連行李約 HK${self.est_total_with_baggage(cfg):,}）")
        return f"⚠️ 未註明行李，落單前要確認是否包 {kg}kg 寄艙行李"

    def dedupe_id(self) -> str:
        raw = f"{self.source}|{self.route_key}|{self.price_hkd}|{self.trip_type}|{self.depart_date}|{self.url}"
        return hashlib.sha1(raw.encode()).hexdigest()[:16]

    def to_dict(self, cfg: dict) -> dict:
        d = asdict(self)
        d["season"] = self.season(cfg)
        d["est_total_hkd"] = self.est_total_with_baggage(cfg)
        d["baggage_remark"] = self.baggage_remark(cfg)
        d["id"] = self.dedupe_id()
        return d

    @classmethod
    def from_dict(cls, d: dict) -> "Observation":
        keep = {k: d[k] for k in cls.__dataclass_fields__ if k in d}
        return cls(**keep)


# ---------------------------------------------------------------- 行李判斷
_INCLUDED_PATTERNS = [
    r"包\s*(?:埋)?\s*(?:\d+\s*kg\s*)?(?:寄艙)?行李",
    r"連\s*(?:\d+\s*kg\s*)?(?:寄艙)?行李",
    r"含\s*(?:\d+\s*kg\s*)?(?:寄艙)?行李",
    r"包\s*\d+\s*kg",
    r"\d+\s*kg\s*(?:寄艙)?行李",
    r"checked baggage included",
]
_NOT_INCLUDED_PATTERNS = [
    r"不包(?:寄艙)?行李", r"無(?:寄艙)?行李", r"沒有寄艙行李",
    r"只包手提", r"僅包手提", r"輕便飛", r"light\s*(?:fare|flight)",
    r"行李另購", r"行李需另加", r"no checked baggage",
]


def _baggage_included_price_positions(text: str) -> dict[int, int | None]:
    """搵出明言係「包行李價」嘅價格位置：{價格位置: kg 或 None}。

    例：「包20kg寄艙行李都只需$1,478」入面嘅 $1,478。呢種寫法通常
    代表前面嗰個平啲嘅價唔包行李（2026-12-31 沖繩 $1,308 就係咁，
    包 20kg 要 $1,478），唔可以將成篇文章嘅「包行李」標示套落
    最平嗰個價度。
    """
    out: dict[int, int | None] = {}
    pat = re.compile(
        r"(?:包|連|含)\s*(?:埋)?\s*(\d+)?\s*(?:kg)?\s*(?:寄艙)?行李"
        r"\s*(?:價)?\s*(?:都只需|只需|都係|低至|為)?\s*[:：]?\s*"
        r"(?:HK\$|\$|港幣)\s*[\d,]{3,6}", re.I)
    for m in pat.finditer(text or ""):
        kg = int(m.group(1)) if m.group(1) else None
        if kg is not None and kg < 20:
            continue  # 包嘅行李唔夠 20kg，唔當包行李價
        price_at = re.search(r"(?:HK\$|\$|港幣)", m.group(0))
        if price_at:
            out[m.start() + price_at.start()] = kg
    return out


def detect_baggage(text: str) -> tuple[str, str]:
    """由優惠文判斷行李：回傳 (included/not_included/unknown, 備註)。"""
    t = text or ""
    for pat in _NOT_INCLUDED_PATTERNS:
        if re.search(pat, t, re.I):
            return "not_included", ""
    m = re.search(r"(\d+)\s*kg", t, re.I)
    for pat in _INCLUDED_PATTERNS:
        if re.search(pat, t, re.I):
            if m and int(m.group(1)) >= 20:
                return "included", f"已包 {m.group(1)}kg 寄艙行李"
            if m and int(m.group(1)) < 20:
                return "not_included", ""
            return "included", "已包寄艙行李（重量未註明，確認是否 ≥20kg）"
    return "unknown", ""


# ---------------------------------------------------------------- 優惠文解析
# 目的地關鍵字 -> 城市代碼（只認監察清單入面嘅目的地）
DEST_KEYWORDS: dict[str, list[str]] = {
    "TPE": ["台北", "臺北", "桃園"],
    "BJS": ["北京"],
    "CTS": ["札幌", "新千歲", "北海道"],
    "SDJ": ["仙台"],
    "TYO": ["東京", "成田", "羽田"],
    "OSA": ["大阪", "關西"],
    "NGO": ["名古屋", "中部國際"],
    "FUK": ["福岡"],
    "KOJ": ["鹿兒島"],
    "OKA": ["沖繩", "那霸"],
    "SEA": ["西雅圖"],
    "SFO": ["舊金山", "三藩市"],
    "LAX": ["洛杉磯"],
    "YVR": ["溫哥華"],
    "PDX": ["波特蘭"],
    "BLI": ["貝靈漢"],
    "YXX": ["阿博茨福德"],
    "DFW": ["達拉斯", "dallas"],
    "IAH": ["休斯頓", "houston"],
    "AUS": ["奧斯汀", "austin"],
}
ORIGIN_KEYWORDS = {"SZX": ["深圳出發", "深圳飛"], "CAN": ["廣州出發", "廣州飛"],
                   "TPE": ["台北出發", "桃園出發", "台灣出發", "台北飛", "桃園飛"]}

# 來回價合理範圍（過濾優惠碼金額、單程 segment 價等雜訊）
PRICE_FLOOR_ROUNDTRIP = {"台灣": 600, "中國內地": 700, "日本": 800, "北美西岸": 2500, "德州": 2500}
PRICE_CEIL_ROUNDTRIP = {"台灣": 6000, "中國內地": 8000, "日本": 12000, "北美西岸": 20000, "德州": 20000}

_SKIP_TITLE = ["套票", "酒店", "住宿", "商務艙", "頭等", "郵輪", "旅行團", "門票", "eSIM", "優惠碼整合"]


def _extract_prices(text: str) -> list[tuple[int, int]]:
    """回傳 [(價格, 位置)]，排除「減$100」「滿$1000減」等優惠碼金額。"""
    out = []
    for m in re.finditer(r"(?:HK\$|\$|港幣)\s*([\d,]{3,6})", text):
        before = text[max(0, m.start() - 4):m.start()]
        after = text[m.end():m.end() + 2]
        if any(k in before for k in ("減", "滿", "折", "回贈", "賺")):
            continue
        if after.startswith("折"):
            continue
        out.append((int(m.group(1).replace(",", "")), m.start()))
    return out


def _extract_depart_date(text: str, today: date) -> tuple[date | None, bool]:
    """由「2027年1月至3月出發」「12月17日出發」等估計最早出發日期。

    回傳 (日期, 是否推測)。只講月份時用月中做代表（分淡旺季用），
    推測標記要跟住，顯示時只可以講約邊個月，唔可以寫成實日——
    2027-01-01 沖繩／福岡來源平飛日子冇 1 月 15 號，網站就寫咗
    「出發 2027-01-15」。
    """
    m = re.search(r"(20\d{2})\s*年\s*(\d{1,2})\s*月", text)
    if m:
        y, mo = int(m.group(1)), int(m.group(2))
        if 1 <= mo <= 12:
            cand = date(y, mo, 15)
            # 已過去嘅月份多數係推廣起始日，唔係出發日，當未定
            return (cand, True) if cand >= today else (None, False)
    m = re.search(r"(\d{1,2})\s*月\s*(\d{1,2})\s*日", text)
    if m:
        mo, d = int(m.group(1)), int(m.group(2))
        if 1 <= mo <= 12 and 1 <= d <= 28:
            cand = date(today.year, mo, d)
            if cand < today - timedelta(days=30):
                cand = date(today.year + 1, mo, d)
            elif cand < today:
                # 最近過去嘅日期多數係推廣起始日，當未定
                return None, False
            return cand, False
    m = re.search(r"(\d{1,2})\s*月(?:至|-|–|—)\s*(\d{1,2})\s*月", text)
    if m:
        mo = int(m.group(1))
        if 1 <= mo <= 12:
            y = today.year if mo >= today.month else today.year + 1
            return date(y, mo, 15), True
    return None, False


def parse_deal_text(
    cfg: dict, routes_by_dest: dict[str, Route], *,
    source: str, source_name: str, title: str, body: str = "",
    url: str = "", today: date | None = None,
) -> list[Observation]:
    """將一篇優惠文（標題+內文）解析成 0..n 個價格觀察。

    只保留監察清單內目的地；套票／酒店／商務艙等跳過。
    一篇文章提多個目的地時，將每個價格配對到佢前面最近嘅目的地關鍵字。
    """
    today = today or datetime.now(HKT).date()
    text = f"{title} {body}"
    if any(k in title for k in _SKIP_TITLE):
        return []

    # 出發地：預設香港，標題明言深圳／廣州出發先改
    origin, origin_name = "HKG", "香港"
    for code, kws in ORIGIN_KEYWORDS.items():
        if any(k in title for k in kws):
            origin, origin_name = code, {"SZX": "深圳", "CAN": "廣州", "TPE": "台北"}[code]

    trip_type = "單程" if ("單程" in title and "來回" not in title) else "來回"
    baggage, baggage_note = detect_baggage(text)
    depart, depart_approx = _extract_depart_date(text, today)

    # 目的地關鍵字出現位置。價格同目的地必須喺同一段文字入面配對：
    # 標題冇 $ 價、要落內文攞價時，唔可以用標題嘅位置去配內文嘅價格，
    # 否則內文每個價嘅位置都大過標題所有目的地，全部會配晒俾標題最後
    # 一個目的地（2026-12-31 福岡 HK$1,308 誤報就係咁嚟，嗰個係沖繩價）。
    def dest_hits(s: str) -> list[tuple[int, str]]:
        found: list[tuple[int, str]] = []
        for code, kws in DEST_KEYWORDS.items():
            if code not in routes_by_dest:
                continue
            for kw in kws:
                for m in re.finditer(re.escape(kw), s, re.I):
                    found.append((m.start(), code))
        return sorted(found)

    title_hits = dest_hits(title)
    if not title_hits:
        return []

    prices = _extract_prices(title)
    hits = title_hits
    segment = title
    if not prices:
        body_slice = body[:2000]
        prices = _extract_prices(body_slice)
        hits = dest_hits(body_slice)
        segment = body_slice
        if not hits:
            # 內文冇再提目的地：標題只有一個目的地先配得準，多過一個就
            # 唔知邊個價屬邊度，寧願唔報都唔好誤配。
            if len({code for _, code in title_hits}) == 1:
                hits = [(0, title_hits[0][1])]
            else:
                return []
    if not prices:
        return []

    included_at = _baggage_included_price_positions(segment)
    best: dict[str, int] = {}
    best_included: dict[str, tuple[int, int | None]] = {}
    for price, pos in prices:
        # 配對到價格之前最近嘅目的地；冇就用第一個
        code = hits[0][1]
        for hpos, hcode in hits:
            if hpos <= pos:
                code = hcode
        route = routes_by_dest[code]
        floor = PRICE_FLOOR_ROUNDTRIP.get(route.region, 600)
        ceil = PRICE_CEIL_ROUNDTRIP.get(route.region, 15000)
        if trip_type == "單程":
            floor, ceil = floor // 2, ceil // 2 + 1000
        if not (floor <= price <= ceil):
            continue
        if code not in best or price < best[code]:
            best[code] = price
        if pos in included_at and (
                code not in best_included or price < best_included[code][0]):
            best_included[code] = (price, included_at[pos])

    obs = []
    for code, price in best.items():
        route = routes_by_dest[code]
        obs_baggage, obs_note = baggage, baggage_note
        if code in best_included:
            inc_price, kg = best_included[code]
            kg_text = f" {kg}kg" if kg else ""
            if inc_price > price:
                # 明言包行李價貴過最平價，即最平價唔包行李。用包行李價
                # 做觀察價（比較基準係包 20kg），唔好將唔包行李嘅平價
                # 標做已包行李。
                obs_note = (f"已包{kg_text}寄艙行李"
                            f"（唔包行李價 HK${price:,}）")
                price = inc_price
            else:
                obs_note = f"已包{kg_text}寄艙行李"
            obs_baggage = "included"
        obs.append(Observation(
            source=source, source_name=source_name,
            origin=origin, origin_name=origin_name,
            dest=code, dest_name=route.dest_name.split("（")[0], region=route.region,
            price_hkd=price, trip_type=trip_type,
            depart_date=depart.isoformat() if depart else None,
            depart_date_approx=depart_approx,
            baggage=obs_baggage, baggage_note=obs_note,
            url=url, title=title.strip(),
        ))
    return obs


# ---------------------------------------------------------------- 統計
def route_season_stats(cfg: dict, history: list[Observation]) -> dict[tuple[str, str, str], dict]:
    """key = (route_key, season, trip_type) -> {min, avg, median, count}，用連行李估計總價。

    同一個優惠每輪（8 小時）都會喺 RSS 再出現一次，history 會累積大量
    重複紀錄。統計前先用 dedupe_id 去重，否則同一個筍盤重複出現 8 次
    就會令「實測平均」跌到等於筍盤價本身，之後同價嘅優惠永遠唔會再
    低過平均 15%，警報等於自己熄咗自己。count 係去重後嘅獨立樣本數。
    """
    groups: dict[tuple[str, str, str], list[int]] = {}
    seen: set[str] = set()
    for o in history:
        season = o.season(cfg)
        if season == "未定":
            continue
        if o.dedupe_id() in seen:
            continue
        seen.add(o.dedupe_id())
        groups.setdefault((o.route_key, season, o.trip_type), []).append(o.est_total_with_baggage(cfg))
    return {
        k: {"min": min(v), "avg": round(statistics.mean(v)),
            "median": round(statistics.median(v)), "count": len(v)}
        for k, v in groups.items()
    }


def average_for(cfg: dict, route: Route, season: str, trip_type: str,
                stats: dict) -> tuple[int, str]:
    """回傳 (平均價, 來源說明)。實測樣本夠就用實測，否則用參考平均價。"""
    s = stats.get((route.key, season, trip_type))
    if s and s["count"] >= cfg["alert"]["min_samples_for_measured_avg"]:
        return s["avg"], f"實測平均（{s['count']} 個樣本）"
    base = route.reference_avg_hkd
    if season == "旺季":
        base = round(base * cfg["peak_season"]["reference_multiplier"])
    if trip_type == "單程":
        base = round(base * 0.6)
    # 深圳／廣州出發長途通常平少少，參考價打 95 折（只影響初期判斷）
    if route.origin in ("SZX", "CAN") and route.haul == "long":
        base = round(base * 0.95)
    return base, "參考平均價（累積數據後自動改用實測）"


def discount_pct(price: int, average: int) -> float:
    return round((1 - price / average) * 100, 1) if average else 0.0
