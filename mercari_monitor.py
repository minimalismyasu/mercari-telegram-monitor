from __future__ import annotations

import html
import json
import os
import re
import sys
from dataclasses import dataclass, asdict
from pathlib import Path
from typing import Iterable
from urllib.request import Request, urlopen

from playwright.sync_api import sync_playwright


DEFAULT_SEARCH_URL = (
    "https://jp.mercari.com/search?"
    "keyword=tourpro2&item_condition_id=1%2C2&price_min=10009&status=on_sale&price_max=14000"
)
SEARCH_URL = os.getenv("MERCARI_URL", DEFAULT_SEARCH_URL)
STATE_FILE = Path(__file__).resolve().parent / "state" / "mercari_tourpro2.json"


@dataclass(frozen=True)
class Item:
    price: str
    title: str

    @property
    def key(self) -> str:
        normalized_title = re.sub(r"\s+", " ", self.title).strip().casefold()
        normalized_price = re.sub(r"\s+", "", self.price)
        return f"{normalized_price}|{normalized_title}"


def fetch_search_text(url: str) -> str:
    with sync_playwright() as p:
        browser = p.chromium.launch(
            headless=True,
            args=[
                "--no-sandbox",
                "--disable-dev-shm-usage",
            ],
        )
        context = browser.new_context(
            locale="ja-JP",
            timezone_id="Asia/Tokyo",
            viewport={"width": 1440, "height": 1600},
        )
        page = context.new_page()
        page.goto(url, wait_until="domcontentloaded", timeout=60000)
        page.wait_for_timeout(3000)
        text = page.locator("body").inner_text(timeout=15000)
        context.close()
        browser.close()
        return text


def extract_result_section(text: str) -> str:
    start_markers = [
        "この検索条件を保存する",
        "tourpro2 の検索結果",
    ]
    start = -1
    for marker in start_markers:
        start = text.find(marker)
        if start != -1:
            break
    if start == -1:
        start = 0

    end_markers = [
        "他のサイトの関連広告",
        "メルカリについて",
        "プライバシーと利用規約",
    ]
    end = len(text)
    for marker in end_markers:
        pos = text.find(marker, start)
        if pos != -1:
            end = min(end, pos)
    return text[start:end]


def extract_items(text: str) -> list[Item]:
    section = extract_result_section(text)
    lines = [line.strip() for line in section.splitlines()]
    lines = [line for line in lines if line]

    items: list[Item] = []

    # The Mercari page often renders a product card as:
    #   ¥
    #   13,000
    #   Item title
    bare_price_pattern = re.compile(r"^¥$")
    amount_pattern = re.compile(r"^[0-9][0-9,]*$")
    title_blacklist = {
        "ログイン",
        "会員登録",
        "出品",
        "日本語",
        "絞り込み",
        "クリア",
        "カテゴリー",
        "ブランド",
        "サイズ",
        "販売状況",
        "すべて",
        "販売中",
        "売り切れ",
        "出品者",
        "商品の状態",
        "価格",
        "割引オプション",
        "あんしん鑑定",
        "出品形式",
        "保証付き整備品",
        "色",
        "発送オプション",
        "配送料の負担",
        "除外キーワード",
        "tourpro2 の検索結果",
        "販売中のみ表示",
        "並び替え",
        "おすすめ順",
        "新しい順",
        "価格の安い順",
        "価格の高い順",
        "いいね！順",
        "この検索条件を保存する",
        "他のサイトの関連広告",
        "メルカリについて",
        "ヘルプ",
        "プライバシーと利用規約",
        "PR",
    }

    for index in range(len(lines) - 2):
        price_line = lines[index]
        amount_line = lines[index + 1]
        title_line = lines[index + 2]
        if not bare_price_pattern.match(price_line):
            continue
        if not amount_pattern.match(amount_line):
            continue
        if len(title_line) < 3:
            continue
        if title_line in title_blacklist:
            continue
        if title_line.startswith("¥"):
            continue

        price = f"¥{amount_line}"
        item = Item(price=price, title=title_line)
        if item.key not in {existing.key for existing in items}:
            items.append(item)

    # Fallback for pages that render the price and title on one line.
    one_line_pattern = re.compile(r"^現在 ¥\s*([0-9,]+)\s*(.+)$")
    for line in lines:
        match = one_line_pattern.match(line)
        if not match:
            continue
        price = f"¥{match.group(1)}"
        title = match.group(2).strip()
        if title and title not in title_blacklist:
            item = Item(price=price, title=title)
            if item.key not in {existing.key for existing in items}:
                items.append(item)

    return items


def load_state(path: Path) -> dict:
    if not path.exists():
        return {"initialized": False, "seen_keys": [], "items": []}
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return {"initialized": False, "seen_keys": [], "items": []}


def save_state(path: Path, items: Iterable[Item]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "initialized": True,
        "seen_keys": [item.key for item in items],
        "items": [asdict(item) for item in items],
    }
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


def telegram_enabled() -> bool:
    return bool(os.getenv("TELEGRAM_BOT_TOKEN")) and bool(os.getenv("TELEGRAM_CHAT_ID"))


def send_telegram(message: str) -> None:
    token = os.environ["TELEGRAM_BOT_TOKEN"]
    chat_id = os.environ["TELEGRAM_CHAT_ID"]
    url = f"https://api.telegram.org/bot{token}/sendMessage"
    payload = json.dumps(
        {
            "chat_id": chat_id,
            "text": message,
            "parse_mode": "HTML",
            "disable_web_page_preview": False,
        }
    ).encode("utf-8")
    request = Request(
        url,
        data=payload,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urlopen(request, timeout=30) as response:
        response.read()


def format_message(new_items: list[Item]) -> str:
    lines = [
        "Mercariで新着を見つけました。",
        "",
        f"検索: {html.escape(SEARCH_URL)}",
        "",
    ]
    for item in new_items:
        lines.append(f"・{html.escape(item.title)}")
        lines.append(f"  {html.escape(item.price)}")
    return "\n".join(lines)


def main() -> int:
    text = fetch_search_text(SEARCH_URL)
    current_items = extract_items(text)

    previous_state = load_state(STATE_FILE)
    previous_keys = set(previous_state.get("seen_keys", []))

    if not previous_state.get("initialized", False):
        save_state(STATE_FILE, current_items)
        print(f"Seeded state with {len(current_items)} items. No notification sent.")
        return 0

    new_items = [item for item in current_items if item.key not in previous_keys]
    save_state(STATE_FILE, current_items)

    if not new_items:
        print(f"No new items. Seen {len(current_items)} items.")
        return 0

    message = format_message(new_items)
    if telegram_enabled():
        send_telegram(message)
        print(f"Sent Telegram notification for {len(new_items)} new items.")
    else:
        print(message)
        print("Telegram secrets are missing, so the message was printed instead.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
