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

# 過濾無新聞價值的廣告、報價頁及技術分析報告
BLACKLIST_KEYWORDS = [
    "技術分析",
    "持倉清單",
    "TradingView",
    "交易所買賣基金單位",
    "ETF技術分析",
    "行情",
    "走勢圖",
    "實時報價",
    "股價查詢",
]

RSS_FEEDS = {
    "HK": [
        "https://news.google.com/rss/search?q=港股+OR+恒生指數+OR+科技股+OR+中概股&hl=zh-HK&gl=HK&ceid=HK:zh-Hant",
        "https://news.google.com/rss/search?q=香港股市+OR+財經+OR+恒指+OR+國企指數&hl=zh-HK&gl=HK&ceid=HK:zh-Hant",
        "https://news.google.com/rss/search?q=Hong+Kong+stock+market+OR+Hang+Seng&hl=zh-HK&gl=HK&ceid=HK:zh-Hant",
    ],
    "US": [
        "https://news.google.com/rss/search?q=美股+OR+納斯達克+OR+標普500+OR+道指+OR+聯儲局&hl=zh-HK&gl=HK&ceid=HK:zh-Hant",
        "https://news.google.com/rss/search?q=US+stock+market+OR+S%26P+500+OR+Nasdaq+OR+Federal+Reserve&hl=en-US&gl=US&ceid=US:en",
    ],
}


def get_feeds_for_market(market: str) -> list[tuple[str, str]]:
    if market == "WEEKLY":
        return [("港股", u) for u in RSS_FEEDS["HK"]] + [("美股", u) for u in RSS_FEEDS["US"]]
    tag = "港股" if market == "HK" else "美股"
    return [(tag, u) for u in RSS_FEEDS.get(market, RSS_FEEDS["HK"])]


def is_low_value_title(title: str) -> bool:
    return any(kw.lower() in title.lower() for kw in BLACKLIST_KEYWORDS)


def fetch_news(market: str) -> list[dict]:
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
            if not link or title in seen_titles or is_low_value_title(title):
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

    articles.sort(key=lambda x: x["published_hkt"], reverse=True)
    return articles[:20]


def summarize_with_deepseek(market: str, articles: list[dict]) -> list[dict]:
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

    weekly_rule = ""
    if market == "WEEKLY":
        weekly_rule = (
            "5. 本次為「本週財經週報」（涵蓋港股及美股）：\n"
            "   - 請務必額外在陣列最後多加 1 項 \"id\": 999，point 固定寫「本週核心」，"
            "detail 用 1 句點出本週港美股的核心矛盾或主線（例如：AI 業績撐場 vs 息口/通脹變數）。\n"
        )

    system_prompt = (
        "你是一位資深香港財經編輯。請為提供的每一條新聞撰寫適合 Instagram Story 卡片的兩層高密度內容：\n"
        "- point：簡短有力的粗體主標題（12 至 18 字，直指重點，不加句號）。\n"
        "- detail：簡潔紮實的內文（約 30 至 50 字），優先寫出具體數據、指數點數、漲跌幅及受影響焦點股（例如：升逾 X%、跌 Y%、焦點股代號）。\n"
        "嚴格規則：\n"
        "1. 全程必須使用標準香港繁體中文，絕對不可出現任何簡體字。\n"
        "2. 絕對不可寫「啟示：」、「值得關注」、「建議投資者…」等空泛廢話，只陳述硬核事實與市場數據。\n"
        "3. 只能根據新聞標題實際出現的事實撰寫，嚴禁自行編造未出現的股價或百分比。\n"
        "4. 必須嚴格按照 JSON 陣列格式輸出，每個元素包含 \"id\" (整數)、\"point\" (字串)、\"detail\" (字串)，不要輸出任何多餘文字或 Markdown 標記。\n"
        f"{weekly_rule}"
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
            "max_tokens": 1800,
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
    id_to_item = {int(item["id"]): item for item in parsed_items}

    enriched_items = []
    for i, art in enumerate(target_articles, start=1):
        entry = id_to_item.get(i)
        if not entry:
            continue
        point = str(entry.get("point", "")).strip()
        detail = str(entry.get("detail", "")).strip()
        if not point:
            continue
        enriched_items.append(
            {
                "index": i,
                "region": art["region"],
                "point": point,
                "detail": detail,
                "summary": f"{point} — {detail}" if detail else point,
                "source": art["source"],
                "published_hkt": art["published_hkt"],
                "url": art["url"],
            }
        )

    # 若為 WEEKLY 且 AI 有輸出 id=999「本週核心」，附加到清單最後供揀選
    core_entry = id_to_item.get(999)
    if market == "WEEKLY" and core_entry:
        core_point = str(core_entry.get("point", "本週核心")).strip() or "本週核心"
        core_detail = str(core_entry.get("detail", "")).strip()
        if core_detail:
            enriched_items.append(
                {
                    "index": len(enriched_items) + 1,
                    "region": "本週總結",
                    "point": core_point,
                    "detail": core_detail,
                    "summary": f"{core_point} — {core_detail}",
                    "source": "週報摘要",
                    "published_hkt": NOW_HKT.strftime("%Y-%m-%d %H:%M HKT"),
                    "url": "",
                }
            )

    return enriched_items


def get_market_header(market: str) -> str:
    if market == "WEEKLY":
        return "【本週財經週報｜港股及美股焦點】"
    if market == "US":
        return "【美股市場快訊｜過去12小時】"
    return "【港股市場快訊｜過去12小時】"


def format_telegram_approval_message(market: str, items: list[dict]) -> str:
    market_title = get_market_header(market)
    date_str = NOW_HKT.strftime("%Y-%m-%d %H:%M HKT")
    window_label = "本週（週一至週五）" if market == "WEEKLY" else "過去 12 小時"

    if not items:
        return (
            f"📝 【待審批簡報｜請確認內容後再出圖發佈】\n\n"
            f"{market_title}\n"
            f"🕒 {date_str}\n\n"
            f"{window_label}內未錄得符合條件的主要公開財經新聞更新。"
        )

    lines = [
        "📝 【待審批簡報｜請回覆想發佈的 5 條編號，例如：1,2,3,4,5】",
        "",
        market_title,
        f"🕒 {date_str}（共 {len(items)} 條供篩選）",
        "",
    ]

    for item in items:
        lines.append(f"{item['index']}. {item['point']}")
        if item.get("detail"):
            lines.append(f"   {item['detail']}")
        if item.get("url"):
            lines.append(f"   🔗 [{item['region']}] {item['source']} ({item['published_hkt']}): {item['url']}")
        lines.append("")

    return "\n".join(lines).strip()


def send_telegram_message(text: str) -> None:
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
    print(f"Successfully sent {len(items)} items to Telegram.")


if __name__ == "__main__":
    main()
