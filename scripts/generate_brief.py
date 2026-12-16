import os
import sys
import json
import re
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
    """Fetch up to 15 RSS items published within the last 12 hours, including URLs."""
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
            link_el = item.find("link")
            pub_el = item.find("pubDate")
            source_el = item.find("source")

            if title_el is None or pub_el is None or not title_el.text:
                continue

            title = title_el.text.strip()
            link = link_el.text.strip() if (link_el is not None and link_el.text) else ""
            if not link or title in seen_titles:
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
                source = source_el.text.strip() if (source_el is not None and source_el.text) else "新聞來源"
                articles.append(
                    {
                        "title": title,
                        "url": link,
                        "source": source,
                        "published_hkt": pub_dt_utc.astimezone(HKT).strftime("%Y-%m-%d %H:%M HKT"),
                    }
                )

    return articles[:15]


def summarize_with_deepseek(market: str, articles: list[dict]) -> list[dict]:
    """
    Summarize up to 10 distinct items in Traditional Chinese and pair each summary
    with its exact source URL from the fetched list.
    """
    if not articles:
        return []

    if not DEEPSEEK_API_KEY:
        raise RuntimeError("Missing DEEPSEEK_API_KEY environment variable.")

    target_articles = articles[:10]
    indexed_news_text = "\n".join(
        f"[{i}] ({a['published_hkt']} | {a['source']}) {a['title']}"
        for i, a in enumerate(target_articles, start=1)
    )

    system_prompt = (
        "你是一位嚴謹的香港財經編輯。請為提供的每一條新聞撰寫一句簡潔、客觀的繁體中文重點摘要。\n"
        "嚴格規則：\n"
        "1. 全程必須使用標準香港繁體中文，絕對不可出現任何簡體字。\n"
        "2. 只能根據該條新聞標題的事實撰寫，嚴禁自行編造、猜測或補充未在標題中出現的數據、股價或事件。\n"
        "3. 絕對不可寫「等待資料」、「暫無數據」或類似佔位字眼。\n"
        "4. 每條摘要約 25 至 45 字，適合直接用於 Instagram 財經簡報。\n"
        "5. 必須嚴格按照 JSON 陣列格式輸出，每個元素包含 \"id\" (整數，對應輸入編號) 與 \"summary\" (繁體中文摘要字串)，不要輸出任何多餘文字或 Markdown 標記。"
    )

    user_prompt = (
        f"以下為過去 12 小時實際抓取的 {len(target_articles)} 條新聞：\n"
        f"{indexed_news_text}\n\n"
        "請輸出 JSON 陣列："
    )

    payload = json.dumps(
        {
            "model": "deepseek-chat",
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            "temperature": 0.1,
            "max_tokens": 1200,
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

    raw_content = result["choices"][0]["message"]["content"].strip()
    # Strip markdown code fences if present
    raw_content = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw_content, flags=re.MULTILINE).strip()

    parsed_items = json.loads(raw_content)
    id_to_summary = {int(item["id"]): str(item["summary"]).strip() for item in parsed_items}

    enriched_items = []
    for i, art in enumerate(target_articles, start=1):
        summary = id_to_summary.get(i)
        if not summary:
            continue
        enriched_items.append(
            {
                "index": i,
                "summary": summary,
                "source": art["source"],
                "published_hkt": art["published_hkt"],
                "url": art["url"],
            }
        )

    return enriched_items


def format_telegram_approval_message(market: str, items: list[dict]) -> str:
    """Format 10 numbered items with clickable verification links for Telegram."""
    market_title = "【港股市場快訊｜過去12小時】" if market == "HK" else "【美股市場快訊｜過去12小時】"
    date_str = NOW_HKT.strftime("%Y-%m-%d %H:%M HKT")

    if not items:
        return (
            f"📝 【待審批簡報｜請確認內容後再出圖發佈】\n\n"
            f"{market_title}\n"
            f"🕒 {date_str}\n\n"
            f"過去 12 小時內未錄得符合條件的主要公開財經新聞更新。\n"
            f"（本則訊息僅根據實際抓取結果生成，未作任何推斷或補充。）"
        )

    lines = [
        "📝 【待審批簡報｜請回覆想發佈的 5 條編號，例如：1,2,3,4,5】",
        "",
        market_title,
        f"🕒 {date_str}（共 {len(items)} 條供篩選）",
        "",
    ]

    for item in items:
        lines.append(f"{item['index']}. {item['summary']}")
        lines.append(f"   🔗 {item['source']} ({item['published_hkt']}): {item['url']}")
        lines.append("")

    return "\n".join(lines).strip()


def send_telegram_message(text: str) -> None:
    """Send message to Telegram (auto-splits if message exceeds Telegram's 4096-char limit)."""
    if not TELEGRAM_BOT_TOKEN or not TELEGRAM_CHAT_ID:
        raise RuntimeError("Missing TELEGRAM_BOT_TOKEN or TELEGRAM_CHAT_ID environment variable.")

    url = f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendMessage"
    max_len = 3900
    chunks = [text[i : i + max_len] for i in range(0, len(text), max_len)]

    for chunk in chunks:
        payload = urllib.parse.urlencode(
            {
                "chat_id": TELEGRAM_CHAT_ID,
                "text": chunk,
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

    items = summarize_with_deepseek(MARKET, articles)

    # Save structured 10 candidates + default top-5 clean IG text to latest_post.json
    market_title = "【港股市場快訊｜過去12小時】" if MARKET == "HK" else "【美股市場快訊｜過去12小時】"
    top5_lines = [market_title, ""] + [f"- {item['summary']}" for item in items[:5]]

    draft_payload = {
        "market": MARKET,
        "generated_at_hkt": NOW_HKT.strftime("%Y-%m-%d %H:%M:%S HKT"),
        "status": "pending_approval",
        "candidates": items,
        "text": "\n".join(top5_lines).strip(),
    }
    with open("latest_post.json", "w", encoding="utf-8") as f:
        json.dump(draft_payload, f, ensure_ascii=False, indent=2)

    tg_message = format_telegram_approval_message(MARKET, items)
    send_telegram_message(tg_message)
    print(f"Successfully sent {len(items)} items with verification URLs to Telegram.")


if __name__ == "__main__":
    main()
