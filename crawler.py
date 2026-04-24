import json
from collections import deque
from pathlib import Path
from urllib.parse import urldefrag, urljoin, urlparse

from playwright.sync_api import Error, sync_playwright


USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/123.0.0.0 Safari/537.36"
)


def normalize_url(url: str) -> str:
    cleaned, _ = urldefrag(url.strip())
    parsed = urlparse(cleaned)
    path = parsed.path or "/"
    normalized = parsed._replace(path=path, fragment="", params="", query=parsed.query)
    return normalized.geturl()


def is_same_domain(base_netloc: str, url: str) -> bool:
    return urlparse(url).netloc == base_netloc


def sanitize_name(name: str) -> str:
    return "".join(char if char.isalnum() or char in {"-", "_", "."} else "_" for char in name)


def is_blocked_page(page) -> bool:
    content = page.content().lower()
    title = page.title().lower()
    markers = [
        "just a moment",
        "enable javascript and cookies to continue",
        "cf-challenge",
        "attention required",
        "captcha",
    ]
    return any(marker in title or marker in content for marker in markers)


def extract_links(page, current_url: str, base_netloc: str) -> list[str]:
    hrefs = page.eval_on_selector_all(
        "a[href]",
        """elements => elements
            .map(element => element.getAttribute('href'))
            .filter(Boolean)""",
    )

    links = []
    seen = set()
    for href in hrefs:
        absolute = normalize_url(urljoin(current_url, href))
        parsed = urlparse(absolute)
        if parsed.scheme not in {"http", "https"}:
            continue
        if not is_same_domain(base_netloc, absolute):
            continue
        if absolute in seen:
            continue
        seen.add(absolute)
        links.append(absolute)
    return links


def open_with_retry(page, url: str, error_log: list[str]) -> bool:
    for attempt in range(3):
        try:
            page.goto(url, wait_until="domcontentloaded", timeout=30000)
            page.wait_for_timeout(3000)
            if is_blocked_page(page):
                page.wait_for_timeout(5000 * (attempt + 1))
                if is_blocked_page(page):
                    continue
            return True
        except Error as exc:
            error_log.append(f"[goto:{attempt + 1}] {url} -> {exc}")
        except Exception as exc:
            error_log.append(f"[goto:{attempt + 1}] {url} -> {exc}")
    return False


def build_tree(start_url: str, max_depth: int) -> tuple[dict, list[str]]:
    start_url = normalize_url(start_url)
    base_netloc = urlparse(start_url).netloc
    visited = set()
    nodes = {}
    error_log = []
    root = {"url": start_url, "children": []}
    nodes[start_url] = root
    queue = deque([(start_url, 0)])

    with sync_playwright() as p:
        browser = p.chromium.launch(
            headless=True,
            args=[
                "--disable-blink-features=AutomationControlled",
                "--disable-dev-shm-usage",
                "--no-sandbox",
            ],
        )
        context = browser.new_context(
            user_agent=USER_AGENT,
            viewport={"width": 1366, "height": 768},
            locale="ja-JP",
            timezone_id="Asia/Tokyo",
            java_script_enabled=True,
            ignore_https_errors=True,
            extra_http_headers={
                "Accept-Language": "ja,en-US;q=0.9,en;q=0.8",
                "Upgrade-Insecure-Requests": "1",
            },
        )
        context.add_init_script(
            """
            Object.defineProperty(navigator, 'webdriver', { get: () => undefined });
            Object.defineProperty(navigator, 'platform', { get: () => 'Win32' });
            Object.defineProperty(navigator, 'language', { get: () => 'ja-JP' });
            Object.defineProperty(navigator, 'languages', { get: () => ['ja-JP', 'ja', 'en-US', 'en'] });
            window.chrome = { runtime: {} };
            """
        )
        page = context.new_page()

        while queue:
            current_url, depth = queue.popleft()
            if current_url in visited:
                continue
            visited.add(current_url)

            current_node = nodes.setdefault(current_url, {"url": current_url, "children": []})

            if depth >= max_depth:
                continue

            if not open_with_retry(page, current_url, error_log):
                error_log.append(f"[skip] {current_url} -> page could not be opened")
                continue

            try:
                child_urls = extract_links(page, current_url, base_netloc)
            except Error as exc:
                error_log.append(f"[extract] {current_url} -> {exc}")
                continue
            except Exception as exc:
                error_log.append(f"[extract] {current_url} -> {exc}")
                continue

            for child_url in child_urls:
                child_node = nodes.setdefault(child_url, {"url": child_url, "children": []})
                if all(existing["url"] != child_url for existing in current_node["children"]):
                    current_node["children"].append(child_node)
                if child_url not in visited:
                    queue.append((child_url, depth + 1))

        context.close()
        browser.close()

    return root, error_log


def save_results(start_url: str, tree: dict, error_log: list[str]) -> Path:
    site_name = sanitize_name(urlparse(start_url).netloc or "site")
    site_dir = Path(__file__).resolve().parent / "logs" / site_name
    info_dir = site_dir / "site_info"
    info_dir.mkdir(parents=True, exist_ok=True)

    tree_path = info_dir / "link_structure.json"
    tree_path.write_text(json.dumps(tree, ensure_ascii=False, indent=2), encoding="utf-8")

    error_path = info_dir / "errors.log"
    error_path.write_text("\n".join(error_log), encoding="utf-8")

    return tree_path


def main() -> None:
    start_url = input("URL: ").strip()
    depth_text = input("Max depth (default 2): ").strip()

    max_depth = 2
    if depth_text:
        try:
            max_depth = max(0, int(depth_text))
        except ValueError:
            max_depth = 2

    tree, error_log = build_tree(start_url, max_depth)
    output_path = save_results(start_url, tree, error_log)
    print(json.dumps(tree, ensure_ascii=False, indent=2))
    print(f"Saved: {output_path}")


if __name__ == "__main__":
    main()
