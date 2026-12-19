"""數據來源：Google Flights、Travelpayouts、優惠網站 RSS、CheapFlightRadar。

每個來源失敗都只會記錄狀態、唔會令成個更新中斷，
狀態會顯示喺網站底部，方便知邊個來源出事。
"""
from __future__ import annotations

import json
import os
import re
import time
import urllib.request
import xml.etree.ElementTree as ET
from datetime import date, datetime, timedelta

from .core import HKT, Observation, Route, parse_deal_text, season_of

UA = "Mozilla/5.0 (compatible; FlightPriceMonitor/1.0; personal use)"


def _http_get(url: str, timeout: int = 30, headers: dict | None = None) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": UA, **(headers or {})})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


# ---------------------------------------------------------------- 日期抽樣
def _nth_weekday(year: int, month: int, weekday: int, n: int) -> date:
    d = date(year, month, 1)
    offset = (weekday - d.weekday()) % 7
    return d + timedelta(days=offset + 7 * (n - 1))


def sample_date_pairs(cfg: dict, route: Route, today: date, rotation: int) -> list[tuple[date, date]]:
    """每條航線抽 2 組日期：1 組淡季、1 組旺季；月份隨 rotation 輪換。

    rotation 每輪 +1（每 8 小時），幾日內就會覆蓋晒未來幾個月。
    """
    g = cfg["sources"]["google_flights"]
    trip_days = g["trip_days_short"] if route.haul == "short" else g["trip_days_long"]
    candidates: list[date] = []
    for i in range(1, g["months_ahead"] + 1):
        y = today.year + (today.month - 1 + i) // 12
        m = (today.month - 1 + i) % 12 + 1
        candidates.append(_nth_weekday(y, m, 2, 2))   # 每月第 2 個星期三
        candidates.append(_nth_weekday(y, m, 4, 3))   # 每月第 3 個星期五
    candidates = [d for d in candidates if d > today + timedelta(days=7)]
    if not candidates:
        return []
    off = rotation % len(candidates)
    ordered = candidates[off:] + candidates[:off]
    picked: dict[str, date] = {}
    for d in ordered:
        s = season_of(cfg, d, route.region)
        if s not in picked:
            picked[s] = d
        if len(picked) == 2:
            break
    return [(d, d + timedelta(days=trip_days)) for d in picked.values()]


# ---------------------------------------------------------------- Google Flights
def fetch_google_flights(cfg: dict, routes: list[Route], today: date,
                         rotation: int) -> tuple[list[Observation], str]:
    g = cfg["sources"]["google_flights"]
    if not g.get("enabled"):
        return [], "已停用"
    try:
        from fast_flights import FlightQuery, Passengers, create_query, get_flights
    except ImportError:
        return [], "未安裝 fast-flights"

    obs: list[Observation] = []
    errors = 0
    queries = 0
    for route in routes:
        for depart, ret in sample_date_pairs(cfg, route, today, rotation):
            if queries >= g["max_queries_per_run"]:
                break
            queries += 1
            try:
                q = create_query(
                    flights=[
                        FlightQuery(date=depart.isoformat(), from_airport=route.origin, to_airport=route.dest),
                        FlightQuery(date=ret.isoformat(), from_airport=route.dest, to_airport=route.origin),
                    ],
                    trip="round-trip", seat="economy",
                    passengers=Passengers(adults=1),
                    language="zh-TW", currency="HKD",
                    carry_on_bags=1, checked_bags=1,  # 價錢已連 1 件寄艙行李估計費
                )
                result = get_flights(q)
                flights = [f for f in result if getattr(f, "price", 0)]
                if flights:
                    best = min(flights, key=lambda f: f.price)
                    obs.append(Observation(
                        source="google_flights", source_name="Google Flights",
                        origin=route.origin, origin_name=route.origin_name,
                        dest=route.dest, dest_name=route.dest_name, region=route.region,
                        price_hkd=int(best.price), trip_type="來回",
                        depart_date=depart.isoformat(), return_date=ret.isoformat(),
                        airline="／".join(best.airlines or []),
                        baggage="included",
                        baggage_note="已連 1 件寄艙行李估計費（Google Flights）",
                        url="https://www.google.com/travel/flights?hl=zh-TW&curr=HKD",
                        title=f"{route.label} 來回（{depart} 出發）",
                    ))
            except Exception:
                errors += 1
            time.sleep(g["delay_seconds"])
    status = f"查咗 {queries} 組日期，取得 {len(obs)} 個價格"
    if errors:
        status += f"，{errors} 組失敗（可能被 Google 限流，下輪再試）"
    return obs, status


# ---------------------------------------------------------------- Travelpayouts
def fetch_travelpayouts(cfg: dict, routes: list[Route], today: date) -> tuple[list[Observation], str]:
    t = cfg["sources"]["travelpayouts"]
    token = os.environ.get("TRAVELPAYOUTS_TOKEN", "").strip()
    if not t.get("enabled"):
        return [], "已停用"
    if not token:
        return [], "未設定 TRAVELPAYOUTS_TOKEN，已跳過（見 README）"

    obs: list[Observation] = []
    errors = 0
    months = []
    for i in range(0, t["months_ahead"]):
        y = today.year + (today.month - 1 + i) // 12
        m = (today.month - 1 + i) % 12 + 1
        months.append(f"{y:04d}-{m:02d}")

    for route in routes:
        for month in months:
            url = (
                "https://api.travelpayouts.com/aviasales/v3/prices_for_dates"
                f"?origin={route.origin}&destination={route.dest}"
                f"&departure_at={month}&one_way=false&sorting=price"
                f"&currency=hkd&limit=5"
            )
            try:
                raw = _http_get(url, headers={"X-Access-Token": token})
                data = json.loads(raw)
                for item in (data.get("data") or [])[:3]:
                    price = item.get("price")
                    if not price:
                        continue
                    depart = (item.get("departure_at") or "")[:10] or None
                    ret = (item.get("return_at") or "")[:10] or None
                    obs.append(Observation(
                        source="travelpayouts", source_name="Travelpayouts（Aviasales 快取價）",
                        origin=route.origin, origin_name=route.origin_name,
                        dest=route.dest, dest_name=route.dest_name, region=route.region,
                        price_hkd=int(price), trip_type="來回",
                        depart_date=depart, return_date=ret,
                        airline=item.get("airline", ""),
                        stops=f"轉機 {item['transfers']} 次" if item.get("transfers") else "直航",
                        baggage="unknown",  # 快取價冇行李資料
                        url="https://www.aviasales.com" + item["link"] if item.get("link") else "",
                        title=f"{route.label} 來回快取價（{month}）",
                    ))
            except Exception:
                errors += 1
            time.sleep(t["delay_seconds"])
    status = f"取得 {len(obs)} 個快取價格"
    if errors:
        status += f"，{errors} 個查詢失敗"
    return obs, status


# ---------------------------------------------------------------- 優惠網站 RSS
def _strip_html(html: str) -> str:
    text = re.sub(r"<[^>]+>", " ", html or "")
    return re.sub(r"\s+", " ", text).strip()


def _parse_rss(raw: bytes) -> list[dict]:
    root = ET.fromstring(raw)
    items = []
    for item in root.iter("item"):
        def text_of(tag: str) -> str:
            el = item.find(tag)
            return (el.text or "").strip() if el is not None and el.text else ""
        content = ""
        for el in item:
            if el.tag.endswith("encoded"):
                content = el.text or ""
        items.append({
            "title": _strip_html(text_of("title")),
            "link": text_of("link"),
            "body": _strip_html(content or text_of("description")),
        })
    return items


def fetch_deal_blogs(cfg: dict, routes: list[Route], today: date) -> tuple[list[Observation], dict[str, str]]:
    d = cfg["sources"]["deal_blogs"]
    if not d.get("enabled"):
        return [], {}
    routes_by_dest = {}
    for r in routes:
        routes_by_dest.setdefault(r.dest, r)  # 以香港出發版本做目的地資料
    obs: list[Observation] = []
    statuses: dict[str, str] = {}
    for site in d["sites"]:
        try:
            items = _parse_rss(_http_get(site["feed"]))[: d["max_posts_per_site"]]
            found = 0
            for it in items:
                parsed = parse_deal_text(
                    cfg, routes_by_dest, source=site["id"], source_name=site["name"],
                    title=it["title"], body=it["body"], url=it["link"], today=today,
                )
                obs.extend(parsed)
                found += len(parsed)
            statuses[site["name"]] = f"讀咗 {len(items)} 篇，符合監察航線 {found} 個優惠"
        except Exception as e:
            statuses[site["name"]] = f"抓取失敗（{type(e).__name__}），下輪再試"
    return obs, statuses


# ---------------------------------------------------------------- CheapFlightRadar
def fetch_cheapflightradar(cfg: dict, routes: list[Route], today: date) -> tuple[list[Observation], str]:
    c = cfg["sources"]["cheapflightradar"]
    if not c.get("enabled"):
        return [], "已停用"
    routes_by_dest = {}
    for r in routes:
        routes_by_dest.setdefault(r.dest, r)

    rss_url = os.environ.get("CHEAPFLIGHTRADAR_RSS_URL", "").strip()
    if rss_url:
        try:
            items = _parse_rss(_http_get(rss_url))[:40]
            obs: list[Observation] = []
            for it in items:
                obs.extend(parse_deal_text(
                    cfg, routes_by_dest, source="cheapflightradar",
                    source_name="平機票雷達 CheapFlightRadar",
                    title=it["title"], body=it["body"], url=it["link"], today=today,
                ))
            return obs, f"經 RSS 讀咗 {len(items)} 則，符合監察航線 {len(obs)} 個優惠"
        except Exception as e:
            return [], f"RSS 抓取失敗（{type(e).__name__}）"

    # 未設定 RSS：嘗試公開 Threads 頁面（經常被登入牆擋，屬 best-effort）
    try:
        html = _http_get(c["threads_url"]).decode("utf-8", "ignore")
        texts = re.findall(r'"text"\s*:\s*"((?:[^"\\]|\\.){10,300})"', html)
        obs = []
        seen = set()
        for raw in texts:
            try:
                text = json.loads(f'"{raw}"')
            except Exception:
                continue
            if text in seen or "$" not in text:
                continue
            seen.add(text)
            obs.extend(parse_deal_text(
                cfg, routes_by_dest, source="cheapflightradar",
                source_name="平機票雷達 CheapFlightRadar（Threads）",
                title=text[:200], body=text, url=c["threads_url"], today=today,
            ))
        if obs:
            return obs, f"經 Threads 公開頁取得 {len(obs)} 個優惠"
        return [], "Threads 公開頁冇讀到優惠（建議設定 CHEAPFLIGHTRADAR_RSS_URL，見 README）"
    except Exception as e:
        return [], f"Threads 抓取失敗（{type(e).__name__}）；建議設定 CHEAPFLIGHTRADAR_RSS_URL（見 README）"
