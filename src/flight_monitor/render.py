"""產生靜態網站（繁體中文）：index.html + seasons.html。"""
from __future__ import annotations

import html
from datetime import datetime

from .core import Observation, Route, average_for, discount_pct, peak_window_names

CSS = """
:root{--bg:#f6f7f9;--card:#fff;--ink:#17202a;--muted:#68707a;--line:#e3e7ec;
--accent:#0b6bcb;--good:#0a7d42;--warn:#b45309;--warnbg:#fff7e8;--goodbg:#e9f7ef}
*{box-sizing:border-box}body{margin:0;font-family:-apple-system,"PingFang TC","Microsoft JhengHei","Noto Sans TC",sans-serif;
background:var(--bg);color:var(--ink);line-height:1.55}
header{background:linear-gradient(135deg,#0b3d66,#0b6bcb);color:#fff;padding:28px 20px 22px}
.wrap{max-width:1080px;margin:0 auto;padding:0 16px}
header h1{margin:0 0 4px;font-size:28px}header p{margin:2px 0;opacity:.92}
nav{margin-top:14px;display:flex;gap:10px;flex-wrap:wrap}
nav a{color:#fff;text-decoration:none;border:1px solid rgba(255,255,255,.55);
padding:6px 14px;border-radius:999px;font-size:14px}
nav a.active{background:#fff;color:#0b3d66;font-weight:700}
main{padding:20px 0 40px}h2{font-size:20px;margin:26px 0 12px}
.note{color:var(--muted);font-size:14px}
.filters{display:flex;gap:10px;flex-wrap:wrap;margin:14px 0}
.filters select,.filters input{padding:8px 10px;border:1px solid var(--line);
border-radius:8px;background:#fff;font-size:15px}
.grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(300px,1fr));gap:14px}
.card{background:var(--card);border:1px solid var(--line);border-radius:14px;padding:16px}
.card .route{font-size:17px;font-weight:700}
.card .price{font-size:26px;font-weight:800;color:var(--accent);margin:6px 0 2px}
.card .meta{color:var(--muted);font-size:14px}
.badge{display:inline-block;padding:2px 9px;border-radius:999px;font-size:13px;font-weight:700}
.badge.good{background:var(--goodbg);color:var(--good)}
.badge.warn{background:var(--warnbg);color:var(--warn)}
.badge.plain{background:#eef2f6;color:var(--muted)}
.remark{font-size:14px;margin-top:8px}
.remark.warn{color:var(--warn)}
a.src{color:var(--accent);text-decoration:none;font-size:14px}
table{width:100%;border-collapse:collapse;background:#fff;border-radius:12px;overflow:hidden}
th,td{padding:10px 12px;border-bottom:1px solid var(--line);text-align:left;font-size:15px}
th{background:#eef3f8}.num{text-align:right;font-variant-numeric:tabular-nums}
footer{color:var(--muted);font-size:13px;padding:24px 0 40px}
.deal{border-left:5px solid var(--good)}
@media(max-width:640px){th,td{padding:8px 6px;font-size:14px}header h1{font-size:23px}}
"""

JS = """
function applyFilters(){
  const o=document.getElementById('f-origin').value;
  const r=document.getElementById('f-region').value;
  const q=document.getElementById('f-q').value.trim();
  document.querySelectorAll('[data-route-card]').forEach(c=>{
    const ok=(!o||c.dataset.origin===o)&&(!r||c.dataset.region===r)
      &&(!q||c.dataset.search.includes(q));
    c.style.display=ok?'':'none';
  });
}
['f-origin','f-region','f-q'].forEach(id=>{
  const el=document.getElementById(id);
  if(el){el.addEventListener('input',applyFilters);el.addEventListener('change',applyFilters);}
});
"""


def _esc(s) -> str:
    return html.escape(str(s or ""))


def _money(n) -> str:
    return f"HK${int(n):,}" if n else "—"


def _page(cfg: dict, title: str, active: str, body: str, updated: str) -> str:
    site = cfg["site"]
    nav = ""
    for href, label, key in [("index.html", "最新價格", "index"),
                             ("seasons.html", "淡季／旺季比較", "seasons")]:
        cls = ' class="active"' if key == active else ""
        nav += f'<a href="{href}"{cls}>{label}</a>'
    return f"""<!DOCTYPE html>
<html lang="zh-Hant">
<head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{_esc(title)}｜{_esc(site['title'])}</title>
<style>{CSS}</style></head>
<body>
<header><div class="wrap">
<h1>✈️ {_esc(site['title'])}</h1>
<p>{_esc(site['subtitle'])}</p>
<p class="note" style="color:#dbeafe">最後更新：{_esc(updated)}（香港時間）· 價格以港幣、來回、經濟艙計，並以包 20kg 寄艙行李為比較基準</p>
<nav>{nav}</nav>
</div></header>
<main><div class="wrap">
{body}
</div></main>
<footer><div class="wrap">
<p>資料來源：Google Flights、Travelpayouts（Aviasales 快取價）、MeetHK、Flyday.hk、又飛啦 Flyagain.la、平機票雷達 CheapFlightRadar。
機票價格隨時變動，顯示價錢只係監察時嘅紀錄，落單前請到來源網站確認最終價錢、日期同行李額。</p>
</div></footer>
<script>{JS}</script>
</body></html>"""


def _obs_card(cfg: dict, o: Observation, route: Route, stats: dict, deal: bool = False) -> str:
    season = o.season(cfg)
    avg, _ = average_for(cfg, route, season if season != "未定" else "淡季", o.trip_type, stats)
    total = o.est_total_with_baggage(cfg)
    pct = discount_pct(total, avg)
    badges = f'<span class="badge plain">{_esc(o.trip_type)}</span> '
    if season != "未定":
        badges += f'<span class="badge plain">{season}</span> '
    if o.trip_type == "來回" and pct >= cfg["alert"]["below_average_pct"]:
        badges += f'<span class="badge good">低於平均價 {pct:.0f}%</span>'
    elif o.trip_type == "來回" and pct > 0:
        badges += f'<span class="badge plain">平過平均 {pct:.0f}%</span>'
    dates = ""
    if o.depart_date:
        dates = f"出發 {o.depart_date_label()}" + (f" → 回程 {o.return_date}" if o.return_date else "")
    warn = " warn" if o.baggage != "included" else ""
    src = f'<a class="src" href="{_esc(o.url)}" target="_blank" rel="noopener">{_esc(o.source_name)} ↗</a>' if o.url else _esc(o.source_name)
    title = f'<div class="meta">{_esc(o.title)}</div>' if o.title else ""
    return f"""<article class="card{' deal' if deal else ''}" data-route-card
 data-origin="{_esc(o.origin_name)}" data-region="{_esc(o.region)}"
 data-search="{_esc(o.origin_name + o.dest_name + o.region + o.airline)}">
<div class="route">{_esc(o.origin_name)} → {_esc(o.dest_name)}</div>
<div class="price">{_money(o.price_hkd)}</div>
<div>{badges}</div>
<div class="meta">{_esc(dates)}{' · ' + _esc(o.airline) if o.airline else ''}{' · ' + _esc(o.stops) if o.stops else ''}</div>
{title}
<div class="remark{warn}">{_esc(o.baggage_remark(cfg))}</div>
<div class="meta">平均價約 {_money(avg)} · 來源：{src}</div>
</article>"""


def render_index(cfg: dict, routes: list[Route], latest: list[Observation],
                 stats: dict, deals: list[dict], statuses: dict[str, str],
                 updated: datetime) -> str:
    route_by_key = {r.key: r for r in routes}
    # 每條航線顯示最新一輪入面連行李估計總價最低嗰個來回價
    best: dict[str, Observation] = {}
    for o in latest:
        if o.trip_type != "來回":
            continue
        cur = best.get(o.route_key)
        if cur is None or o.est_total_with_baggage(cfg) < cur.est_total_with_baggage(cfg):
            best[o.route_key] = o
    cards = []
    for route in routes:
        o = best.get(route.key)
        if o:
            cards.append(_obs_card(cfg, o, route, stats))
        else:
            cards.append(f"""<article class="card" data-route-card
 data-origin="{_esc(route.origin_name)}" data-region="{_esc(route.region)}"
 data-search="{_esc(route.origin_name + route.dest_name + route.region)}">
<div class="route">{_esc(route.label)}</div>
<div class="price">—</div>
<div class="meta">暫時未有價格數據（來源可能被限流，下一輪會再試）<br>
參考平均價約 {_money(route.reference_avg_hkd)}（淡季、連 20kg 行李）</div>
</article>""")

    deal_html = ""
    if deals:
        deal_cards = "".join(
            _obs_card(cfg, d["obs"], route_by_key[d["obs"].route_key], stats, deal=True)
            for d in deals[:12] if d["obs"].route_key in route_by_key)
        deal_html = f"<h2>🔥 低於平均價嘅筍盤</h2><div class=\"grid\">{deal_cards}</div>"
    else:
        deal_html = ("<h2>🔥 低於平均價嘅筍盤</h2>"
                     "<p class=\"note\">今輪未發現低於平均價 "
                     f"{cfg['alert']['below_average_pct']}% 或以上嘅優惠，有筍盤時會自動通知你。</p>")

    blog_obs = [o for o in latest if o.source not in ("google_flights", "travelpayouts")]
    blog_obs.sort(key=lambda o: o.est_total_with_baggage(cfg))
    blog_html = ""
    if blog_obs:
        blog_cards = "".join(
            _obs_card(cfg, o, route_by_key[o.route_key], stats)
            for o in blog_obs[:24] if o.route_key in route_by_key)
        blog_html = (f"<h2>📰 優惠網站最新情報</h2>"
                     f"<p class=\"note\">來自 MeetHK／Flyday／Flyagain／平機票雷達，"
                     f"只列符合監察航線嘅優惠；套票同酒店優惠已過濾。</p>"
                     f"<div class=\"grid\">{blog_cards}</div>")

    origins = sorted({r.origin_name for r in routes})
    regions = sorted({r.region for r in routes})
    filters = f"""<div class="filters">
<select id="f-origin"><option value="">全部出發地</option>
{''.join(f'<option>{_esc(o)}</option>' for o in origins)}</select>
<select id="f-region"><option value="">全部地區</option>
{''.join(f'<option>{_esc(r)}</option>' for r in regions)}</select>
<input id="f-q" type="search" placeholder="搜尋目的地／航空公司">
</div>"""

    status_rows = "".join(
        f"<tr><td>{_esc(k)}</td><td>{_esc(v)}</td></tr>" for k, v in statuses.items())
    status_html = (f"<h2>數據來源狀態</h2><table><tr><th>來源</th><th>今輪狀態</th></tr>"
                   f"{status_rows}</table>") if statuses else ""

    legend = ("<p class=\"note\">行李基準：需要 20kg 寄艙行李。"
              "不包行李嘅優惠會標示 ⚠️ 並估計連行李總價；未註明行李嘅會標示 ⚠️ 提醒確認。</p>")
    body = (legend + deal_html + "<h2>各航線最新最低價（來回）</h2>" + filters
            + f"<div class=\"grid\">{''.join(cards)}</div>" + blog_html + status_html)
    return _page(cfg, "最新價格", "index", body, updated.strftime("%Y-%m-%d %H:%M"))


def render_seasons(cfg: dict, routes: list[Route], stats: dict,
                   updated: datetime) -> str:
    rows = []
    for route in routes:
        cells = [f"<td>{_esc(route.label)}</td><td>{_esc(route.region)}</td>"]
        for season in ("淡季", "旺季"):
            s = stats.get((route.key, season, "來回"))
            # 平均欄要同警報判斷用同一個平均（average_for）：獨立樣本未夠
            # min_samples_for_measured_avg 之前用參考平均價，唔好將 1–7 個
            # 筍盤樣本嘅平均當成航線平均，否則同首頁嘅折扣百分比對唔上
            # （例：福岡首頁話低平均 32%，呢頁平均卻貼住筍盤價）。
            avg, _ = average_for(cfg, route, season, "來回", stats)
            min_samples = cfg["alert"]["min_samples_for_measured_avg"]
            if s and s["count"] >= min_samples:
                note = f'實測平均，{s["count"]} 個樣本'
            elif s:
                note = (f'參考價；實測平均 {_money(s["avg"])}'
                        f'（{s["count"]} 個樣本，未夠 {min_samples} 個）')
            else:
                note = "參考價，未有實測"
            cells.append(f'<td class="num">{_money(s["min"]) if s else "—"}</td>'
                         f'<td class="num">{_money(avg)}<br>'
                         f'<span class="note">{note}</span></td>')
        rows.append("<tr>" + "".join(cells) + "</tr>")

    peak_names = "、".join(peak_window_names(cfg))
    body = f"""<h2>淡季／旺季價格比較（來回，連 20kg 行李估計總價）</h2>
<p class="note">旺季定義：出發日期落入 { _esc(peak_names) } 等時段（喺 config.yaml 可修改）；
其餘日子為淡季。最低價嚟自系統累積嘅實測紀錄；平均欄同警報判斷用同一個平均——
獨立樣本未夠 {cfg["alert"]["min_samples_for_measured_avg"]} 個之前顯示參考平均價
（實測平均同樣本數會喺下面註明），夠數先改用實測平均。單程優惠唔計入此表。</p>
<table>
<tr><th>航線</th><th>地區</th><th class="num">淡季最低</th><th class="num">淡季平均</th>
<th class="num">旺季最低</th><th class="num">旺季平均</th></tr>
{''.join(rows)}
</table>"""
    return _page(cfg, "淡季／旺季比較", "seasons", body, updated.strftime("%Y-%m-%d %H:%M"))
