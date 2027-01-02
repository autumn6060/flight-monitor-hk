import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent / "src"))

from flight_monitor.alerts import find_deals
from flight_monitor.core import (
    Observation, build_routes, detect_baggage, load_config,
    parse_deal_text, route_season_stats, season_of,
)
from flight_monitor.sources import sample_date_pairs

CFG = load_config(Path(__file__).parent.parent / "config.yaml")
ROUTES = build_routes(CFG)
BY_DEST = {}
for r in ROUTES:
    BY_DEST.setdefault(r.dest, r)


def test_routes_cover_request():
    keys = {r.key for r in ROUTES}
    for dest in ["TPE", "BJS", "CTS", "SDJ", "TYO", "OSA", "NGO", "FUK", "KOJ", "OKA"]:
        assert f"HKG-{dest}" in keys and f"SZX-{dest}" in keys
    for dest in ["SEA", "YVR", "DFW", "IAH", "AUS"]:
        for origin in ["HKG", "SZX", "CAN"]:
            assert f"{origin}-{dest}" in keys


def test_seasons():
    assert season_of(CFG, date(2027, 7, 15), "日本") == "旺季"
    assert season_of(CFG, date(2027, 5, 12), "日本") == "淡季"
    assert season_of(CFG, date(2027, 2, 6), "台灣") == "旺季"
    assert season_of(CFG, date(2027, 3, 30), "日本") == "旺季"
    assert season_of(CFG, date(2027, 3, 30), "台灣") == "淡季"
    assert season_of(CFG, None, "日本") == "未定"


def test_baggage_detection():
    assert detect_baggage("來回連稅包20kg行李")[0] == "included"
    assert detect_baggage("包23kg寄艙行李")[0] == "included"
    assert detect_baggage("輕便飛，只包手提行李")[0] == "not_included"
    assert detect_baggage("不包行李，行李另購")[0] == "not_included"
    assert detect_baggage("來回連稅$1,999起")[0] == "unknown"


def test_parse_deal_title():
    obs = parse_deal_text(
        CFG, BY_DEST, source="flyagain", source_name="Flyagain",
        title="【台北】星宇航空來回台北連稅$1,543起！2027年1月至3月出發",
        url="https://example.com/1", today=date(2026, 12, 19))
    assert len(obs) == 1
    assert obs[0].dest == "TPE" and obs[0].price_hkd == 1543
    assert obs[0].baggage == "unknown"
    assert "20kg" in obs[0].baggage_remark(CFG)


def test_parse_multi_dest_and_skip_package():
    obs = parse_deal_text(
        CFG, BY_DEST, source="meethk", source_name="MeetHK",
        title="香港快運日本優惠：東京來回連稅$1,888起、大阪來回連稅$1,688起，包20kg行李",
        today=date(2026, 12, 19))
    by_dest = {o.dest: o.price_hkd for o in obs}
    assert by_dest == {"TYO": 1888, "OSA": 1688}
    assert all(o.baggage == "included" for o in obs)
    assert parse_deal_text(
        CFG, BY_DEST, source="flyday", source_name="Flyday",
        title="台北4日3夜套票包機票酒店每位$1,780起",
        today=date(2026, 12, 19)) == []


def test_parse_body_prices_pair_with_body_dests():
    # 2026-12-31 Issue #7 誤報：標題冇 $ 價、價格喺內文，舊 code 用標題
    # 嘅目的地位置配內文價格，沖繩 $1,308 配咗俾福岡。價格必須同內文
    # 入面佢前面最近嘅目的地配對。
    obs = parse_deal_text(
        CFG, BY_DEST, source="flyday", source_name="Flyday",
        title="〖大灣區航空日本優惠〗來回沖繩連稅1千3、來回福岡連稅1千6起",
        body=("大灣區航空日本線再劈價！使用Citi卡官網85折優惠碼，"
              "來回沖繩折後連稅低至$1,308 起，包20kg寄艙行李都只需$1,478 起！"
              "另外福岡1月中下旬出發，折後來回連稅低至$1,682 起，包20kg寄艙行李"),
        today=date(2026, 12, 31))
    by_dest = {o.dest: o.price_hkd for o in obs}
    # 沖繩 $1,308 唔包行李，明言包 20kg 價係 $1,478，觀察價要用
    # 包行李價，唔可以將 $1,308 標做已包行李。
    assert by_dest == {"OKA": 1478, "FUK": 1682}
    oka = next(o for o in obs if o.dest == "OKA")
    assert oka.baggage == "included"
    assert "1,308" in oka.baggage_note
    assert all(o.baggage == "included" for o in obs)


def test_parse_baggage_included_price_only():
    # 只有包行李價、冇平啲嘅唔包行李價時，照用嗰個價並標已包。
    obs = parse_deal_text(
        CFG, BY_DEST, source="flyday", source_name="Flyday",
        title="大灣區航空優惠：來回沖繩包20kg寄艙行李只需$1,478起",
        today=date(2026, 12, 31))
    assert len(obs) == 1
    assert obs[0].price_hkd == 1478 and obs[0].baggage == "included"


def test_parse_ignores_promo_amounts():
    obs = parse_deal_text(
        CFG, BY_DEST, source="flyday", source_name="Flyday",
        title="用優惠碼滿$2,000減$100，福岡來回連稅$2,199起",
        today=date(2026, 12, 19))
    assert len(obs) == 1 and obs[0].price_hkd == 2199


def test_not_included_adds_estimate():
    o = Observation(source="x", source_name="x", origin="HKG", origin_name="香港",
                    dest="TYO", dest_name="東京", region="日本", price_hkd=1500,
                    baggage="not_included")
    assert o.est_total_with_baggage(CFG) == 2100
    assert "不包寄艙行李" in o.baggage_remark(CFG)


def test_sample_dates_cover_both_seasons():
    route = BY_DEST["TYO"]
    pairs = sample_date_pairs(CFG, route, date(2026, 12, 19), rotation=0)
    seasons = {season_of(CFG, d, route.region) for d, _ in pairs}
    assert seasons == {"淡季", "旺季"}


def test_deal_detection_below_average():
    cheap = Observation(source="x", source_name="x", origin="HKG", origin_name="香港",
                        dest="FUK", dest_name="福岡", region="日本", price_hkd=1700,
                        depart_date="2027-01-17", baggage="included")
    normal = Observation(source="x", source_name="x", origin="HKG", origin_name="香港",
                         dest="FUK", dest_name="福岡", region="日本", price_hkd=2600,
                         depart_date="2027-01-17", baggage="included")
    deals = find_deals(CFG, ROUTES, [cheap, normal], {})
    assert len(deals) == 1 and deals[0]["obs"].price_hkd == 1700


def test_stats():
    history = [
        Observation(source="x", source_name="x", origin="HKG", origin_name="香港",
                    dest="TPE", dest_name="台北", region="台灣", price_hkd=p,
                    depart_date="2027-05-12", baggage="included")
        for p in (1400, 1600, 1800)
    ]
    stats = route_season_stats(CFG, history)
    s = stats[("HKG-TPE", "淡季", "來回")]
    assert s["min"] == 1400 and s["avg"] == 1600 and s["count"] == 3


def test_stats_dedupes_repeated_deal():
    # 同一個優惠每 8 小時喺 RSS 再出現，唔應該當 17 個獨立樣本
    deal = Observation(source="flyday", source_name="Flyday", origin="HKG",
                       origin_name="香港", dest="OSA", dest_name="大阪",
                       region="日本", price_hkd=1856,
                       depart_date="2027-01-15", baggage="included",
                       url="https://flyday.hk/example")
    stats = route_season_stats(CFG, [deal] * 17)
    s = stats[("HKG-OSA", "淡季", "來回")]
    assert s["count"] == 1 and s["avg"] == 1856 and s["min"] == 1856


def test_seasons_page_average_matches_alert_average():
    # 淡旺季頁平均欄要同警報判斷一致：樣本未夠 8 個顯示參考平均價，
    # 唔可以將筍盤樣本平均（福岡 HK$1,733）當航線平均，同首頁對唔上。
    from datetime import datetime

    from flight_monitor.render import render_seasons

    route = next(r for r in ROUTES if r.key == "HKG-FUK")
    stats = {("HKG-FUK", "淡季", "來回"):
             {"min": 1682, "avg": 1733, "median": 1733, "count": 4}}
    html = render_seasons(CFG, [route], stats, datetime(2026, 12, 31, 12, 0))
    assert "HK$2,600" in html  # 參考平均價做平均欄
    assert "實測平均 HK$1,733（4 個樣本，未夠 8 個）" in html


def test_month_only_depart_date_is_labelled_approx():
    # 來源只講月份範圍時，15 號只係分淡旺季嘅代表，唔係平飛日子：
    # 2027-01-01 沖繩／福岡平飛日子冇 1 月 15 號，網站唔可以寫
    # 「出發 2027-01-15」。顯示要講約邊個月指定日子，淡旺季照分。
    obs = parse_deal_text(
        CFG, BY_DEST, source="flyday", source_name="Flyday",
        title="【札幌】長榮航空來回札幌連稅$2,969起！2027年3月至6月指定日子出發，包20kg行李",
        today=date(2027, 1, 2))
    assert len(obs) == 1
    assert obs[0].depart_date == "2027-03-15"  # 內部分類代表日不變
    assert obs[0].depart_date_approx is True
    assert obs[0].depart_date_label() == "約 2027 年 3 月（指定日子）"
    assert obs[0].season(CFG) == "淡季"


def test_exact_depart_date_is_not_approx():
    obs = parse_deal_text(
        CFG, BY_DEST, source="flyday", source_name="Flyday",
        title="福岡來回連稅$1,682起，1月17日出發，包20kg行李",
        today=date(2027, 1, 2))
    assert len(obs) == 1
    assert obs[0].depart_date == "2027-01-17"
    assert obs[0].depart_date_approx is False
    assert obs[0].depart_date_label() == "2027-01-17"


def test_taipei_west_coast_extra_routes():
    keys = {r.key for r in ROUTES}
    assert {"TPE-SEA", "TPE-SFO", "TPE-LAX"} <= keys
    # extra_routes 唔應該擴散成全組合（例如 TPE 飛德州、香港飛舊金山唔喺清單）
    assert "TPE-DFW" not in keys and "HKG-SFO" not in keys
    assert len(ROUTES) == 47
    obs = parse_deal_text(
        CFG, BY_DEST, source="flyday", source_name="Flyday",
        title="台北飛西雅圖來回連稅$5,530起，包23kg行李，3月指定日子出發",
        today=date(2027, 1, 2))
    assert len(obs) == 1
    assert obs[0].origin == "TPE" and obs[0].dest == "SEA"
