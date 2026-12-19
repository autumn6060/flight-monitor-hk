#!/usr/bin/env python3
"""主程式：抓價格 → 更新歷史 → 產生網站 → 有筍盤先發警報。

用法：
  python src/run.py              # 正常更新（GitHub Actions 每 8 小時行呢個）
  python src/run.py --offline    # 只用現有 data/ 重新產生網站（唔上網）
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

from flight_monitor import alerts, render, sources  # noqa: E402
from flight_monitor.core import (  # noqa: E402
    HKT, Observation, build_routes, load_config, route_season_stats,
)

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
DOCS = ROOT / "docs"


def load_history() -> list[Observation]:
    path = DATA / "history.jsonl"
    if not path.exists():
        return []
    out = []
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line:
            try:
                out.append(Observation.from_dict(json.loads(line)))
            except Exception:
                continue
    return out


def save_history(cfg: dict, history: list[Observation]) -> None:
    cutoff = datetime.now(HKT) - timedelta(days=cfg["history"]["keep_days"])
    kept = []
    seen = set()
    for o in history:
        try:
            if datetime.fromisoformat(o.observed_at) < cutoff:
                continue
        except Exception:
            pass
        key = (o.dedupe_id(), o.observed_at[:13])  # 同一小時內去重
        if key in seen:
            continue
        seen.add(key)
        kept.append(o)
    DATA.mkdir(exist_ok=True)
    with open(DATA / "history.jsonl", "w", encoding="utf-8") as f:
        for o in kept:
            f.write(json.dumps(o.to_dict(cfg), ensure_ascii=False) + "\n")


def load_json(path: Path, default):
    if path.exists():
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            return default
    return default


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--offline", action="store_true", help="唔上網，只重新產生網站")
    args = ap.parse_args()

    cfg = load_config(ROOT / "config.yaml")
    routes = build_routes(cfg)
    now = datetime.now(HKT)
    today = now.date()
    history = load_history()
    stats_before = route_season_stats(cfg, history)

    latest: list[Observation] = []
    statuses: dict[str, str] = {}

    if args.offline:
        # 用最近 7 日嘅紀錄當「最新」
        cutoff = now - timedelta(days=7)
        latest = [o for o in history
                  if datetime.fromisoformat(o.observed_at) >= cutoff]
        statuses["離線模式"] = "只用現有紀錄重新產生網站"
    else:
        rotation = int(now.timestamp()) // (8 * 3600)
        google_obs, statuses["Google Flights"] = sources.fetch_google_flights(
            cfg, routes, today, rotation)
        tp_obs, statuses["Travelpayouts"] = sources.fetch_travelpayouts(cfg, routes, today)
        blog_obs, blog_statuses = sources.fetch_deal_blogs(cfg, routes, today)
        statuses.update(blog_statuses)
        radar_obs, statuses["平機票雷達 CheapFlightRadar"] = \
            sources.fetch_cheapflightradar(cfg, routes, today)
        latest = google_obs + tp_obs + blog_obs + radar_obs
        history.extend(latest)
        save_history(cfg, history)

    stats = route_season_stats(cfg, history)
    deals = alerts.find_deals(cfg, routes, latest, stats_before)

    DOCS.mkdir(exist_ok=True)
    (DOCS / "index.html").write_text(
        render.render_index(cfg, routes, latest, stats, deals, statuses, now),
        encoding="utf-8")
    (DOCS / "seasons.html").write_text(
        render.render_seasons(cfg, routes, stats, now), encoding="utf-8")
    (DOCS / "data.json").write_text(json.dumps({
        "updated_at": now.isoformat(timespec="seconds"),
        "latest": [o.to_dict(cfg) for o in latest],
        "deals": [{"route": d["obs"].route_key, "price_hkd": d["obs"].price_hkd,
                   "average_hkd": d["average"], "discount_pct": d["discount_pct"],
                   "url": d["obs"].url, "source": d["obs"].source_name} for d in deals],
        "source_status": statuses,
    }, ensure_ascii=False, indent=2), encoding="utf-8")

    print(f"航線 {len(routes)} 條；今輪取得 {len(latest)} 個價格；"
          f"低於平均價嘅筍盤 {len(deals)} 個")
    for k, v in statuses.items():
        print(f"  {k}：{v}")

    if deals and not args.offline:
        sent_state = load_json(DATA / "alerts_sent.json", {})
        site_url = os.environ.get("SITE_URL", "")
        sent_state, used = alerts.send_alerts(cfg, deals, sent_state, site_url)
        (DATA / "alerts_sent.json").write_text(
            json.dumps(sent_state, ensure_ascii=False, indent=2), encoding="utf-8")
        if used:
            print(f"已發警報（{'、'.join(used)}）")
        else:
            print("有筍盤但未設定任何通知渠道／已通知過，冇發警報")
    elif args.offline:
        print("離線模式，唔發警報")
    else:
        print("冇筍盤，唔發警報")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
