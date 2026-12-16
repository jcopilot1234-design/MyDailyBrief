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
MARKET = os.environ.get("MARKET", "HK").strip().upper()  # "HK", "US", or "WEEKLY"

HKT = timezone(timedelta(hours=8))
NOW_HKT = datetime.now(HKT)
LOOKBACK_HOURS = 120 if MARKET == "WEEKLY" else 12
CUTOFF_UTC = datetime.now(timezone.utc) - timedelta(hours=LOOKBACK_HOURS)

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


def get_feeds_for_market(market: str) -> list[tuple[str, str]]:
    """Return list of (region_tag, feed_url) pairs for the requested mode."""
    if market == "WEEKLY":
        return [("港股", u) for u in RSS_FEEDS["HK"]] + [("美股", u) for u in RSS_FEEDS["US"]]
    tag = "港股" if market == "HK" else "美股"
    return [(tag, u) for u in RSS_FEEDS.get(market, RSS_FEEDS["HK"])]


def fetch_news(market: str) -> list[dict]:
    """Fetch RSS items within the lookback window (12h for HK/US, 120h Mon-Fri for WEEKLY)."""
    feed_pairs = get_feeds_for_market(market)
    seen_titles = set()
    articles = []

    for region_tag, url in feed_pairs:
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
                        "region": region_tag,
                        "title": title,
                        "url": link,
                        "source": source,
                        "published_hkt": pub_dt_utc.astimezone(HKT).strftime("%Y-%m-%d %H:%M HKT"),
                    }
                )

    # Sort newest first and cap at 20 candidates before selecting top 10
    articles.sort(key=lambda x: x["published_hkt"], reverse=True)
    return articles[:20]


def summarize_with_deepseek(market: str, articles: list[dict]) -> list[dict]:
    """
    Summarize up to 10 distinct items in Traditional Chinese and pair each summary
    with its exact source URL from the fetched list.
    """
    if not articles:
        return []

    if not DEEPSEEK_API_KEY:
        raise RuntimeError("Missing DEEPSEEK_API_KEY environment variable.")

    if market == "WEEKLY":
        hk_pool = [a for a in articles if a["region"] == "港股"][:5]
        us_pool = [a for a in articles if a["region"] == "美股"][:5]
        target_articles = hk_pool + us_pool
        if len(target_articles) < 10:
            used_urls = {a["url"] for a in target_articles}
            for a in articles:
                if a["url"] not in used_urls:
                    target_articles.append(a)
                if len(target_articles) >= 10:
                    break
    else:
        target_articles = articles[:10]

    indexed_news_text = "\n".join(
        f"[{i}] ({a['region']} | {a['published_hkt']} | {a['source']}) {a['title']}"
        for i, a in enumerate(target_articles, start=1)
    )

    scope_note = (
        "本週（週一至週五）港股及美股焦點回顧"
        if market == "WEEKLY"
        else "過去 12 小時市場快訊"
    )

    system_prompt = (
        f"你是一位嚴謹的香港財經編輯。請為提供的每一條新聞撰寫一句簡潔、客觀的繁體中文重點摘要（用於{scope_note}）。\n"
        "嚴格規則：\n"
        "1. 全程必須使用標準香港繁體中文，絕對不可出現任何簡體字。\n"
        "2. 只能根據該條新聞標題的事實撰寫，嚴禁自行編造、猜測或補充未在標題中出現的數據、股價或事件。\n"
        "3. 絕對不可寫「等待資料」、「暫無數據」或類似佔位字眼。\n"
        "4. 若為週報項目，可在句首保留簡短市場標記（如「【港股】」或「【美股】」），每條摘要約 25 至 45 字。\n"
        "5. 必須嚴格按照 JSON 陣列格式輸出，每個元素包含 \"id\" (整數，對應輸入編號) 與 \"summary\" (繁體中文摘要字串)，不要輸出任何多餘文字或 Markdown 標記。"
    )

    user_prompt = (
        f"以下為實際抓取的 {len(target_articles)} 條新聞：\n"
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
            "max_tokens": 1300,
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
                "region": art["region"],
                "summary": summary,
                "source": art["source"],
                "published_hkt": art["published_hkt"],
                "url": art["url"],
            }
        )

    return enriched_items


def get_market_header(market: str) -> str:
    if market == "WEEKLY":
        return "【每週財經週報｜港股及美股一週焦點】"
    if market == "US":
        return "【美股市場快訊｜過去12小時】"
    return "【港股市場快訊｜過去12小時】"


def format_telegram_approval_message(market: str, items: list[dict]) -> str:
    """Format 10 numbered items with clickable verification links for Telegram."""
    market_title = get_market_header(market)
    date_str = NOW_HKT.strftime("%Y-%m-%d %H:%M HKT")
    window_label = "本週（週一至週五）" if market == "WEEKLY" else "過去 12 小時"

    if not items:
        return (
            f"📝 【待審批簡報｜請確認內容後再出圖發佈】\n\n"
            f"{market_title}\n"
            f"🕒 {date_str}\n\n"
            f"{window_label}內未錄得符合條件的主要公開財經新聞更新。\n"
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
        lines.append(f"   🔗 [{item['region']}] {item['source']} ({item['published_hkt']}): {item['url']}")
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
    print(f"Running market brief for {MARKET} (lookback {LOOKBACK_HOURS}h) at {NOW_HKT.isoformat()}...")
    articles = fetch_news(MARKET)
    print(f"Fetched {len(articles)} articles.")

    items = summarize_with_deepseek(MARKET, articles)

    market_title = get_market_header(MARKET)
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
