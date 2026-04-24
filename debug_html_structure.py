import json
import os
import random
import shutil
import tempfile
from pathlib import Path
from urllib.parse import urlparse

from playwright.sync_api import Error, sync_playwright
from playwright_stealth import Stealth

SKIP_TAGS = {"script", "style", "noscript"}
MAX_TEXT_LENGTH = 80
STEALTH = Stealth()
COPY_IGNORE_NAMES = {
    "SingletonCookie",
    "SingletonLock",
    "SingletonSocket",
    "lockfile",
    "LOCK",
}
SECURITY_MARKERS = [
    "セキュリティ検証",
    "security verification",
    "confirm you are not a bot",
    "protecting your connection",
    "悪意のあるボット",
    "botではないことを確認",
]


def sanitize_name(name: str) -> str:
    return "".join(char if char.isalnum() or char in {"-", "_", "."} else "_" for char in name)


def build_output_dir(target_url: str) -> Path:
    parsed = urlparse(target_url)
    site_name = sanitize_name(parsed.netloc or "site")
    page_name = sanitize_name(parsed.path.strip("/") or "root")
    output_dir = Path(__file__).resolve().parent / "logs" / site_name / page_name
    output_dir.mkdir(parents=True, exist_ok=True)
    return output_dir


def resolve_chrome_executable() -> Path:
    candidates = [
        Path(os.environ.get("LOCALAPPDATA", "")) / r"Google\Chrome\Application\chrome.exe",
        Path(r"C:\Program Files\Google\Chrome\Application\chrome.exe"),
        Path(r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe"),
    ]

    for candidate in candidates:
        if candidate.exists():
            return candidate

    raise SystemExit("Google Chrome was not found. Install Chrome or update the path in this script.")


def resolve_chrome_user_data_dir() -> Path:
    local_appdata = os.environ.get("LOCALAPPDATA")
    if not local_appdata:
        raise SystemExit("LOCALAPPDATA is not available.")

    user_data_dir = Path(local_appdata) / r"Google\Chrome\User Data"
    if not user_data_dir.exists():
        raise SystemExit(f"Chrome user data dir was not found: {user_data_dir}")

    return user_data_dir


def list_chrome_profiles(user_data_dir: Path) -> list[str]:
    profiles = []
    for child in user_data_dir.iterdir():
        if not child.is_dir():
            continue
        if child.name == "Default" or child.name.startswith("Profile "):
            profiles.append(child.name)
    return sorted(profiles, key=lambda name: (name != "Default", name))


def copy_chrome_profile_for_automation(user_data_dir: Path, profile_name: str) -> Path:
    source_profile_dir = user_data_dir / profile_name
    if not source_profile_dir.exists():
        raise SystemExit(f"Chrome profile was not found: {source_profile_dir}")

    temp_root = Path(tempfile.mkdtemp(prefix="playwright_chrome_profile_"))
    copied_user_data_dir = temp_root / "User Data"
    copied_user_data_dir.mkdir(parents=True, exist_ok=True)

    local_state = user_data_dir / "Local State"
    if local_state.exists():
        shutil.copy2(local_state, copied_user_data_dir / "Local State")

    first_run = user_data_dir / "First Run"
    if first_run.exists():
        shutil.copy2(first_run, copied_user_data_dir / "First Run")

    def ignore_names(_src: str, names: list[str]) -> set[str]:
        ignored = set(COPY_IGNORE_NAMES)
        ignored.update(name for name in names if name.endswith(".lock"))
        return {name for name in names if name in ignored}

    shutil.copytree(
        source_profile_dir,
        copied_user_data_dir / profile_name,
        dirs_exist_ok=True,
        ignore=ignore_names,
    )

    return copied_user_data_dir


def extract_dom_structure(page) -> dict:
    return page.evaluate(
        f"""
        () => {{
          const SKIP_TAGS = new Set({json.dumps(sorted(SKIP_TAGS))});
          const MAX_TEXT_LENGTH = {MAX_TEXT_LENGTH};

          const collectAttributes = (element) => {{
            const picked = {{}};
            for (const name of ["id", "class", "name", "role", "type", "href", "src", "alt"]) {{
              const value = element.getAttribute(name);
              if (value) {{
                picked[name] = value;
              }}
            }}
            return picked;
          }};

          const collectText = (element) => {{
            const raw = Array.from(element.childNodes)
              .filter((node) => node.nodeType === Node.TEXT_NODE)
              .map((node) => node.textContent || "")
              .join(" ")
              .replace(/\\s+/g, " ")
              .trim();

            if (!raw) {{
              return null;
            }}

            return raw.length > MAX_TEXT_LENGTH
              ? raw.slice(0, MAX_TEXT_LENGTH) + "..."
              : raw;
          }};

          const walk = (element) => {{
            const tag = element.tagName.toLowerCase();
            if (SKIP_TAGS.has(tag)) {{
              return null;
            }}

            const children = [];
            for (const child of element.children) {{
              const walked = walk(child);
              if (walked) {{
                children.push(walked);
              }}
            }}

            return {{
              tag,
              attributes: collectAttributes(element),
              text: collectText(element),
              children,
            }};
          }};

          return walk(document.documentElement);
        }}
        """
    )


def apply_human_like_actions(page) -> None:
    for _ in range(3):
        page.mouse.move(random.randint(100, 800), random.randint(100, 600))
        page.evaluate("window.scrollBy(0, window.innerHeight * 0.3)")
        page.wait_for_timeout(random.randint(800, 2000))


def is_security_verification_page(page) -> bool:
    try:
        title = page.title().lower()
        content = page.content().lower()
    except Error:
        return False

    return any(marker.lower() in title or marker.lower() in content for marker in SECURITY_MARKERS)


def wait_for_manual_verification(page) -> None:
    if not is_security_verification_page(page):
        return

    print("Security verification page detected.")
    print("Complete the challenge manually in the browser, then press Enter here to continue.")
    input()

    for _ in range(30):
        if not is_security_verification_page(page):
            print(f"Verification cleared. Current URL: {page.url}")
            return
        page.wait_for_timeout(2000)

    print("Verification page still appears to be active. Continuing anyway so you can inspect the page state.")


def save_results(target_url: str, page) -> tuple[Path, Path]:
    output_dir = build_output_dir(target_url)
    html_path = output_dir / "page.html"
    structure_path = output_dir / "dom_structure.json"

    html_path.write_text(page.content(), encoding="utf-8")
    structure_path.write_text(
        json.dumps(extract_dom_structure(page), ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    return html_path, structure_path


def main() -> None:
    target_url = input("URL: ").strip()
    if not target_url:
        raise SystemExit("URL is required.")
    if "://" not in target_url:
        target_url = "https://" + target_url

    browser_executable = resolve_chrome_executable()
    user_data_dir = resolve_chrome_user_data_dir()
    available_profiles = list_chrome_profiles(user_data_dir)

    if available_profiles:
        print("Available Chrome profiles: " + ", ".join(available_profiles))
    profile_name = input("Chrome profile (default Default): ").strip() or "Default"
    apply_human_actions = (input("Run human-like actions? [y/N]: ").strip().lower() == "y")
    profile_dir = user_data_dir / profile_name
    if not profile_dir.exists():
        raise SystemExit(f"Chrome profile was not found: {profile_dir}")
    automation_user_data_dir = copy_chrome_profile_for_automation(user_data_dir, profile_name)

    print("Browser started. Interact with the page until it reaches the state you want to inspect.")
    print("When ready, return to this terminal and press Enter to save HTML and DOM structure.")
    print(f"Browser executable: {browser_executable}")
    print(f"Chrome user data dir: {user_data_dir}")
    print(f"Chrome profile directory: {profile_name}")
    print(f"Copied user data dir: {automation_user_data_dir}")
    print(f"Target URL: {target_url}")

    with sync_playwright() as p:
        context = p.chromium.launch_persistent_context(
            user_data_dir=str(automation_user_data_dir),
            executable_path=str(browser_executable),
            headless=False,
            ignore_default_args=["--enable-automation"],
            args=[
                f"--profile-directory={profile_name}",
                "--disable-blink-features=AutomationControlled",
                "--disable-dev-shm-usage",
            ],
            slow_mo=100,
            viewport={"width": 1400, "height": 900},
            locale="ja-JP",
            timezone_id="Asia/Tokyo",
            java_script_enabled=True,
            ignore_https_errors=True,
        )
        STEALTH.apply_stealth_sync(context)
        page = context.new_page()
        page.bring_to_front()

        try:
            print(f"Navigating to: {target_url}")
            response = page.goto(target_url, wait_until="domcontentloaded", timeout=60000)
            page.wait_for_timeout(5000)
            print(f"Current URL: {page.url}")
            print(f"Page title: {page.title()}")
            if response is not None:
                print(f"Response status: {response.status}")
        except Error as exc:
            context.close()
            raise SystemExit(f"Failed to open page: {exc}") from exc

        wait_for_manual_verification(page)

        if apply_human_actions:
            apply_human_like_actions(page)

        input()

        html_path, structure_path = save_results(target_url, page)
        print(f"HTML saved: {html_path}")
        print(f"Structure saved: {structure_path}")

        context.close()
        shutil.rmtree(automation_user_data_dir.parent, ignore_errors=True)


if __name__ == "__main__":
    main()
