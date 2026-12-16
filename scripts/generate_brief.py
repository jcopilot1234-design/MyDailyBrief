import os
import sys
import json
import urllib.request
import urllib.parse
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime

# ==========================================
# Configuration & Environment Secrets
# ==========================================
DEEPSEEK_API_KEY = os.environ.get("DEEPSEEK_API_KEY", "").strip()
TELEGRAM_BOT_TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
TELEGRAM_CHAT_ID = os.environ.get("TELEGRAM_CHAT_ID", "").strip()
MARKET = os.environ.get("MARKET", "HK").strip().upper()  # "HK" or "US"

HKT = timezone(timedelta(hours=8))
NOW_HKT = datetime.now(HKT)
CUTOFF_UTC = datetime.now(timezone.utc) - timedelta(hours=12)

# Public RSS feeds (reliable, no paywall blocks)
RSS_FEEDS = {
    "HK": [
        "https://news.google.com/rss/search?q=香港股市+OR+恒生指數+OR+港股&hl=zh-HK&gl=HK&ceid=HK:zh-Hant",
        "https://news.google.com/rss/search?q=Hong+Kong+stock+market+OR+Hang+Seng&hl=zh-HK&gl=HK&ceid=HK:zh-Hant",
    ],
    "US": [
        "https://news.google.com/rss/search?q=美股+OR+納斯達克+OR+標普500+OR+聯儲局&hl=zh-HK&gl=HK&ceid=HK:zh-Hant",
        "https://news.google.com/rss/search?q=US+stock+market+OR+Federal+Reserve+OR+Wall+Street&hl=en-US&gl=US&ceid=US:en",
    ],
}


def fetch_last_12h_news(market: str) -> list[dict]:
    """Fetch RSS items published within the last 12 hours."""
    urls = RSS_FEEDS.get(market, RSS_FEEDS["HK"])
    seen_titles = set()
    articles = []

    for url in urls:
        req = urllib.request.Request(
            url,
            headers={"User-Agent": "Mozilla/5.0 (compatible; MyDailyBriefBot/1.0)"},
        )
        try:
            with urllib.request.urlopen(req, timeout=20) as resp:
                xml_data = resp.read()
        except Exception as e:
            print(f"[WARN] Failed to fetch feed {url}: {e}", file=sys.stderr)
            continue

        try:
            root = ET.fromstring(xml_data)
        except ET.ParseError as e:
            print(f"[WARN] XML parse error for {url}: {e}", file=sys.stderr)
            continue

        for item in root.findall(".//item"):
            title_el = item.find("title")
            pub_el = item.find("pubDate")
            source_el = item.find("source")

            if title_el is None or pub_el is None or not title_el.text:
                continue

            title = title_el.text.strip()
            if title in seen_titles:
                continue

            try:
                pub_dt = parsedate_to_datetime(pub_el.text.strip())
                if pub_dt.tzinfo is None:
                    pub_dt = pub_dt.replace(tzinfo=timezone.utc)
                pub_dt_utc = pub_dt.astimezone(timezone.utc)
            except Exception:
                continue

            if pub_dt_utc >= CUTOFF_UTC:
                seen_titles.add(title)
                source = source_el.text.strip() if (source_el is not None and source_el.text) else ""
                articles.append(
                    {
                        "title": title,
                        "source": source,
                        "published_hkt": pub_dt_utc.astimezone(HKT).strftime("%Y-%m-%d %H:%M HKT"),
                    }
                )

    return articles[:15]


def summarize_with_deepseek(market: str, articles: list[dict]) -> str:
    """Summarize strictly in Traditional Chinese without inventing facts."""
    market_label = "港股市場快訊（過去12小時）" if market == "HK" else "美股市場快訊（過去12小時）"
    date_str = NOW_HKT.strftime("%Y年%m月%d日 %H:%M HKT")

    if not articles:
        return (
            f"📊 {market_label}\n"
            f"🕒 {date_str}\n\n"
            f"過去 12 小時內未錄得符合條件的主要公開財經新聞更新。\n"
            f"（本則訊息僅根據實際抓取結果生成，未作任何推斷或補充。）"
        )

    if not DEEPSEEK_API_KEY:
        raise RuntimeError("Missing DEEPSEEK_API_KEY environment variable.")

    news_list_text = "\n".join(
        f"- [{a['published_hkt']}] {a['title']} ({a['source']})" for a in articles
    )

    system_prompt = (
        "你是一位嚴謹的香港財經編輯。請根據提供的新聞列表，整理出一則適合發佈於 Instagram 的市場簡報。\n"
        "嚴格規則：\n"
        "1. 全程必須使用標準香港繁體中文，絕對不可出現任何簡體字。\n"
        "2. 只能根據提供的新聞事實撰寫，嚴禁自行編造、猜測或補充未在列表中出現的數據、股價或事件。\n"
        "3. 如果某個類別沒有相關新聞，直接省略該項，絕對不可寫「等待資料」、「暫無數據」或類似佔位字眼。\n"
        "4. 精選 3 至 5 條最重要的市場重點，每點用簡潔清晰的 bullet point 總結（約 25-45 字）。\n"
        "5. 語氣客觀冷靜，不作投資建議。"
    )

    user_prompt = (
        f"標題：{market_label}（{date_str}）\n"
        f"以下為過去 12 小時實際抓取的新聞標題：\n{news_list_text}\n\n"
        "請輸出可直接審批及用於製圖的繁體中文簡報正文："
    )

    payload = json.dumps(
        {
            "model": "deepseek-chat",
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            "temperature": 0.2,
            "max_tokens": 800,
        }
    ).encode("utf-8")

    req = urllib.request.Request(
        "https://api.deepseek.com/chat/completions",
        data=payload,
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {DEEPSEEK_API_KEY}",
        },
        method="POST",
    )

    with urllib.request.urlopen(req, timeout=45) as resp:
        result = json.loads(resp.read().decode("utf-8"))

    content = result["choices"][0]["message"]["content"].strip()
    return content


def send_telegram_message(text: str) -> None:
    """Send generated Traditional Chinese brief to Telegram for manual approval."""
    if not TELEGRAM_BOT_TOKEN or not TELEGRAM_CHAT_ID:
        raise RuntimeError("Missing TELEGRAM_BOT_TOKEN or TELEGRAM_CHAT_ID environment variable.")

    header = "📝 【待審批簡報｜請確認內容後再出圖發佈】\n\n"
    full_message = header + text

    url = f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendMessage"
    payload = urllib.parse.urlencode(
        {
            "chat_id": TELEGRAM_CHAT_ID,
            "text": full_message,
            "disable_web_page_preview": "true",
        }
    ).encode("utf-8")

    req = urllib.request.Request(url, data=payload, method="POST")
    with urllib.request.urlopen(req, timeout=20) as resp:
        body = json.loads(resp.read().decode("utf-8"))
        if not body.get("ok"):
            raise RuntimeError(f"Telegram API error: {body}")


def main() -> None:
    print(f"Running market brief for {MARKET} at {NOW_HKT.isoformat()}...")
    articles = fetch_last_12h_news(MARKET)
    print(f"Fetched {len(articles)} articles from last 12 hours.")

    brief_text = summarize_with_deepseek(MARKET, articles)

    # Save exact approved draft to latest_post.json so downstream PNG/IG step uses identical text
    draft_payload = {
        "market": MARKET,
        "generated_at_hkt": NOW_HKT.strftime("%Y-%m-%d %H:%M:%S HKT"),
        "status": "pending_approval",
        "text": brief_text,
    }
    with open("latest_post.json", "w", encoding="utf-8") as f:
        json.dump(draft_payload, f, ensure_ascii=False, indent=2)

    send_telegram_message(brief_text)
    print("Successfully sent Traditional Chinese brief to Telegram for approval.")


if __name__ == "__main__":
    main()
