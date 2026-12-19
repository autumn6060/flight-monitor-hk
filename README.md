# ✈️ 平機票監察站

自動監察機票價格嘅靜態網站（繁體中文），放上 GitHub 之後每 8 小時自動更新一次，
發現低於平均價嘅筍盤先會通知你，冇筍盤就靜靜地更新網站、唔騷擾你。

## 監察範圍

- **香港／深圳出發** → 台北、北京、札幌、仙台、東京、大阪、名古屋、福岡、鹿兒島、沖繩
- **香港／深圳／廣州出發** → 西雅圖、溫哥華（連附近嘅波特蘭、貝靈漢、阿博茨福德）、
  德州（達拉斯、休斯頓、奧斯汀）

合共 44 條航線，全部喺 `config.yaml` 改得（加減航點、改參考平均價、改淡旺季定義等）。

## 網站兩版

| 頁面 | 內容 |
|---|---|
| `index.html` 最新價格 | 低於平均價嘅筍盤、各航線最新最低來回價（可按出發地／地區篩選）、優惠網站最新情報、數據來源狀態 |
| `seasons.html` 淡季／旺季比較 | 每條航線淡季同旺季各自嘅**最低價**同**平均價**（連樣本數） |

## 行李點處理（需要 20kg）

所有比較以「包 20kg 寄艙行李」為基準：

- Google Flights 查詢時已設定連 1 件寄艙行李，顯示價已包行李估計費；
- 優惠文寫明包行李 → 標示「已包 XXkg 寄艙行李」；
- 優惠文寫明不包／輕便飛／只包手提 → 標示 **⚠️ 不包寄艙行李，需另加 20kg**，
  並按 `config.yaml` 嘅估計加購價計出「連行李約 HK$X」先同平均價比較；
- 未註明行李 → 標示 **⚠️ 未註明行李，落單前要確認是否包 20kg**。

## 數據來源

1. **Google Flights**（經開源 `fast-flights`）：每輪每條航線抽樣 1 組淡季 + 1 組旺季日期，
   月份逐輪輪換，幾日內覆蓋未來 7 個月。呢個係淡旺季平均價嘅主要數據。
2. **Travelpayouts / Aviasales 快取價**（可選）：免費 API，補充各月份最低價。
   需要 token，見下面設定。
3. **MeetHK、Flyday.hk、又飛啦 Flyagain.la**：讀佢哋嘅 RSS，自動抽取符合監察航線嘅
   優惠（目的地、價格、行李、單程／來回），套票同酒店優惠會過濾走。
4. **平機票雷達 CheapFlightRadar**：佢冇公開網站／RSS，主要喺 Instagram／Threads 發布，
   GitHub 伺服器直接抓通常會被登入牆擋。程式會先試公開 Threads 頁面；
   想穩定啲，建議用 [RSSHub](https://docs.rsshub.app/) 或 rss.app 整一條
   `@cheapflightradar` 嘅 RSS，再將網址放喺 Secret `CHEAPFLIGHTRADAR_RSS_URL`。
   抓唔到嗰陣網站底部「數據來源狀態」會如實標示，唔會扮有數據。

> 注意：Google Flights 冇官方公開 API，抓取有機會被限流；程式已做輪換抽樣同
> 失敗跳過，某一輪查唔到某條航線，下一輪會再試，網站會保留歷史平均價。

## 筍盤點定義、點通知

- 價格（連 20kg 行李估計總價）低於該航線該季節平均價 **15%** 或以上 = 筍盤
  （`config.yaml` 嘅 `alert.below_average_pct` 可改；設 0 即低於平均就通知）。
- 初期用 `config.yaml` 入面嘅「參考平均價」判斷；累積夠 8 個實測樣本後，
  自動改用實測平均價。
- 同一個優惠 7 日內唔重複通知。**冇筍盤就完全唔發通知。**
- 通知渠道（可多選，全部經 GitHub Secrets 設定）：
  - **GitHub Issue**（預設開，零設定）：有筍盤時喺你個 repo 開 Issue，
    GitHub 會 email 通知你；
  - **Telegram**：`TELEGRAM_BOT_TOKEN` + `TELEGRAM_CHAT_ID`；
  - **Email**：`SMTP_HOST` / `SMTP_PORT` / `SMTP_USER` / `SMTP_PASSWORD` / `ALERT_EMAIL_TO`
    （Gmail 要用 App Password）；
  - **Webhook**：`ALERT_WEBHOOK_URL`（POST JSON，Discord／Slack／Make 都接得）。

## 部署到 GitHub（約 5 分鐘）

1. 喺 GitHub 開一個新 repo（例如 `flight-price-monitor`），將呢個資料夾所有檔案 push 上去：
   ```bash
   git init
   git add .
   git commit -m "平機票監察站"
   git branch -M main
   git remote add origin https://github.com/<你嘅帳號>/flight-price-monitor.git
   git push -u origin main
   ```
2. 開 GitHub Pages：repo → **Settings → Pages** → Source 揀
   **Deploy from a branch**，Branch 揀 `main`、資料夾揀 `/docs`，Save。
   幾分鐘後網站會喺 `https://<你嘅帳號>.github.io/flight-price-monitor/` 出現。
3. （可選）喺 **Settings → Secrets and variables → Actions** 加上面嘅 Secrets；
   另外可加 Variable `SITE_URL` = 你個 Pages 網址，警報入面會附連結。
4. 去 **Actions** 頁面，揀「更新機票價格」→ **Run workflow** 手動行第一次；
   之後會每 8 小時（香港時間 08:00／16:00／00:00）自動行，
   更新 `data/`（歷史紀錄）同 `docs/`（網站）並 commit 返 repo。

> GitHub 免費帳號嘅 Actions 排程有時會遲幾分鐘至幾十分鐘，屬正常。
> Repo 連續 60 日冇活動，排程會被 GitHub 自動停用，去 Actions 頁面重新啟用就得
> （本程式每輪都會 commit，正常唔會觸發）。

### Travelpayouts token（可選，免費）

去 [travelpayouts.com](https://www.travelpayouts.com/) 註冊，
喺 Profile → API token 拎 token，加做 Secret `TRAVELPAYOUTS_TOKEN`。
佢係快取價（其他用戶最近 48 小時搜尋過嘅價格），冇行李資料，
網站會標示「未註明行李」；冇 token 就自動跳過，唔影響其他來源。

## 本地運行

```bash
pip install -r requirements.txt
python src/run.py            # 抓取 + 產生網站 + 有筍盤先通知
python src/run.py --offline  # 唔上網，只用 data/ 現有紀錄重新產生網站
python -m pytest tests -q    # 測試（需要 pip install pytest）
```

## 檔案結構

```
config.yaml                  # 所有設定：航線、淡旺季、行李估計、警報門檻
src/run.py                   # 主程式
src/flight_monitor/
  core.py                    # 航線、淡旺季、優惠文解析、行李判斷、統計
  sources.py                 # Google Flights / Travelpayouts / RSS / CheapFlightRadar
  alerts.py                  # 筍盤判斷 + GitHub Issue / Telegram / Email / Webhook
  render.py                  # 產生繁體中文網站
data/history.jsonl           # 歷史價格紀錄（自動累積，淡旺季平均靠佢）
data/alerts_sent.json        # 已通知紀錄（去重用，自動產生）
docs/                        # 網站輸出（GitHub Pages 指去呢度）
.github/workflows/update.yml # 每 8 小時自動更新
tests/                       # 測試
```

## 免責

價格係監察時嘅紀錄，隨時會變；優惠文嘅價格同行李資料由程式自動抽取，
可能有誤。落單前請到來源網站確認最終價錢、日期、行李額同條款。
