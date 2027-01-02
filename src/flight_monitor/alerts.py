"""筍盤警報：低於平均價先通知，冇筍盤就完全唔發。

渠道：GitHub Issue（預設，零設定）／Telegram／Email／Webhook，全部經環境變數設定。
同一優惠 dedupe_days 內唔重複通知。
"""
from __future__ import annotations

import json
import os
import smtplib
import urllib.request
from datetime import datetime, timedelta
from email.message import EmailMessage

from .core import HKT, Observation, Route, average_for, discount_pct


def find_deals(cfg: dict, routes: list[Route], observations: list[Observation],
               stats: dict) -> list[dict]:
    """搵出低於平均價指定 % 嘅優惠（用連 20kg 行李估計總價比較）。"""
    threshold = cfg["alert"]["below_average_pct"]
    route_by_key = {r.key: r for r in routes}
    deals = []
    for o in observations:
        if o.trip_type == "單程" and not cfg["alert"].get("include_one_way"):
            continue
        route = route_by_key.get(o.route_key)
        if route is None:
            continue
        season = o.season(cfg)
        avg, avg_source = average_for(cfg, route, season if season != "未定" else "淡季",
                                      o.trip_type, stats)
        total = o.est_total_with_baggage(cfg)
        pct = discount_pct(total, avg)
        if pct >= threshold:
            deals.append({
                "obs": o, "average": avg, "avg_source": avg_source,
                "discount_pct": pct, "season": season, "total": total,
            })
    deals.sort(key=lambda d: -d["discount_pct"])
    return deals


def format_deals(cfg: dict, deals: list[dict], site_url: str = "") -> str:
    lines = [f"✈️ 平機票警報：發現 {len(deals)} 個低於平均價嘅優惠", ""]
    for d in deals:
        o: Observation = d["obs"]
        lines.append(
            f"• {o.origin_name} → {o.dest_name}（{o.trip_type}）HK${o.price_hkd:,}"
            f"，低於平均價 {d['discount_pct']:.0f}%（平均約 HK${d['average']:,}，{d['avg_source']}）"
        )
        if o.depart_date:
            lines.append(f"  出發：{o.depart_date_label()}" + (f" 至 {o.return_date}" if o.return_date else "")
                         + (f"（{d['season']}）" if d["season"] != "未定" else ""))
        lines.append(f"  行李：{o.baggage_remark(cfg)}")
        lines.append(f"  來源：{o.source_name}" + (f" {o.url}" if o.url else ""))
    if site_url:
        lines += ["", f"詳情：{site_url}"]
    lines.append("\n價格隨時變動，落單前請到來源網站確認最終價錢同行李額。")
    return "\n".join(lines)


def _post_json(url: str, payload: dict, headers: dict | None = None) -> None:
    req = urllib.request.Request(
        url, data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json", **(headers or {})}, method="POST",
    )
    with urllib.request.urlopen(req, timeout=30) as r:
        r.read()


def send_alerts(cfg: dict, deals: list[dict], sent_state: dict,
                site_url: str = "") -> tuple[dict, list[str]]:
    """發送警報並更新已通知紀錄。回傳 (新狀態, 已用渠道清單)。"""
    now = datetime.now(HKT)
    dedupe_days = cfg["alert"]["dedupe_days"]
    fresh = []
    for d in deals:
        oid = d["obs"].dedupe_id()
        last = sent_state.get(oid)
        if last and datetime.fromisoformat(last) > now - timedelta(days=dedupe_days):
            continue
        fresh.append(d)
    if not fresh:
        return sent_state, []

    text = format_deals(cfg, fresh, site_url)
    channels_cfg = cfg["alert"]["channels"]
    used: list[str] = []

    # GitHub Issue（喺 Actions 入面用內建 GITHUB_TOKEN，GitHub 會 email 通知你）
    if channels_cfg.get("github_issue"):
        token = os.environ.get("GITHUB_TOKEN", "")
        repo = os.environ.get("GITHUB_REPOSITORY", "")
        if token and repo:
            try:
                _post_json(
                    f"https://api.github.com/repos/{repo}/issues",
                    {"title": f"✈️ 平機票警報：{len(fresh)} 個優惠低於平均價（{now:%Y-%m-%d %H:%M}）",
                     "body": text},
                    {"Authorization": f"Bearer {token}",
                     "Accept": "application/vnd.github+json"},
                )
                used.append("GitHub Issue")
            except Exception:
                pass

    # Telegram
    if channels_cfg.get("telegram"):
        bot = os.environ.get("TELEGRAM_BOT_TOKEN", "")
        chat = os.environ.get("TELEGRAM_CHAT_ID", "")
        if bot and chat:
            try:
                _post_json(f"https://api.telegram.org/bot{bot}/sendMessage",
                           {"chat_id": chat, "text": text})
                used.append("Telegram")
            except Exception:
                pass

    # Email (SMTP)
    if channels_cfg.get("email"):
        host = os.environ.get("SMTP_HOST", "")
        user = os.environ.get("SMTP_USER", "")
        password = os.environ.get("SMTP_PASSWORD", "")
        to = os.environ.get("ALERT_EMAIL_TO", "")
        if host and user and password and to:
            try:
                msg = EmailMessage()
                msg["Subject"] = f"✈️ 平機票警報：{len(fresh)} 個優惠低於平均價"
                msg["From"] = user
                msg["To"] = to
                msg.set_content(text)
                with smtplib.SMTP(host, int(os.environ.get("SMTP_PORT", "587")), timeout=30) as s:
                    s.starttls()
                    s.login(user, password)
                    s.send_message(msg)
                used.append("Email")
            except Exception:
                pass

    # 通用 Webhook（Discord／Slack／Make 等）
    if channels_cfg.get("webhook"):
        url = os.environ.get("ALERT_WEBHOOK_URL", "")
        if url:
            try:
                _post_json(url, {"content": text, "text": text})
                used.append("Webhook")
            except Exception:
                pass

    if used:
        for d in fresh:
            sent_state[d["obs"].dedupe_id()] = now.isoformat(timespec="seconds")
    # 清走過期紀錄
    cutoff = now - timedelta(days=max(dedupe_days * 4, 30))
    sent_state = {k: v for k, v in sent_state.items()
                  if datetime.fromisoformat(v) > cutoff}
    return sent_state, used
