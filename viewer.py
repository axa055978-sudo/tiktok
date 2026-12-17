"""
TikTok Views Engine — parallel viewer with callback
Runs on GitHub Actions, triggered by Cloudflare Worker
"""
import asyncio
import json
import os
import random
import sys
import httpx
from playwright.async_api import async_playwright

# ── Config ─────────────────────────────────────────────
PARALLEL = 5          # concurrent browser tabs
WATCH_MIN = 8         # min seconds to watch
WATCH_MAX = 20        # max seconds to watch
RETRY_FAILS = 2       # retry failed views

MOBILE_UAS = [
    "Mozilla/5.0 (iPhone; CPU iPhone OS 17_4_1 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.4.1 Mobile/15E148 Safari/604.1",
    "Mozilla/5.0 (iPhone; CPU iPhone OS 16_6 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/16.6 Mobile/15E148 Safari/604.1",
    "Mozilla/5.0 (Linux; Android 14; Pixel 8 Pro) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/121.0.6167.143 Mobile Safari/537.36",
    "Mozilla/5.0 (Linux; Android 13; SM-S908B) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.6099.230 Mobile Safari/537.36",
    "Mozilla/5.0 (Linux; Android 14; SM-S918B) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.6261.64 Mobile Safari/537.36",
    "Mozilla/5.0 (iPhone; CPU iPhone OS 17_3 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) CriOS/122.0.6261.62 Mobile/15E148 Safari/604.1",
    "Mozilla/5.0 (Linux; Android 13; Redmi Note 12 Pro) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/119.0.6045.193 Mobile Safari/537.36",
    "Mozilla/5.0 (iPhone; CPU iPhone OS 17_2_1 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.2 Mobile/15E148 Safari/604.1",
    "Mozilla/5.0 (Linux; Android 14; Samsung SM-A546B) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/121.0.6167.178 Mobile Safari/537.36",
    "Mozilla/5.0 (iPhone; CPU iPhone OS 16_7_2 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/16.6.1 Mobile/15E148 Safari/604.1",
]

REFERRERS = [
    "https://www.google.com/",
    "https://www.google.com/search?q=tiktok+trending",
    "https://t.co/",
    "https://www.instagram.com/",
    "https://www.facebook.com/",
    "https://www.snapchat.com/",
    "",  # direct
    "",
]

TIMEZONES = [
    "Asia/Riyadh", "Asia/Dubai", "Asia/Kuwait", "Asia/Bahrain",
    "America/New_York", "America/Chicago", "America/Los_Angeles",
    "Europe/London", "Europe/Paris", "Europe/Berlin",
    "Asia/Tokyo", "Asia/Singapore", "Asia/Jakarta",
    "Africa/Cairo", "America/Sao_Paulo",
]

STEALTH_JS = """
Object.defineProperty(navigator, 'webdriver', {get: () => undefined});
Object.defineProperty(navigator, 'plugins', {get: () => [1,2,3,4,5]});
Object.defineProperty(navigator, 'languages', {get: () => ['en-US','en','ar']});
window.chrome = { runtime: {} };
delete navigator.__proto__.webdriver;
"""

# ── Cookies for likes (load from file if exists) ──────
COOKIES = []
COOKIES_FILE = "cookies.json"
if os.path.exists(COOKIES_FILE):
    with open(COOKIES_FILE) as f:
        COOKIES = json.load(f)
    print(f"🔑 Loaded {len(COOKIES)} cookie sets for likes")


# ── Single view ───────────────────────────────────────
async def do_view(browser, url, idx, total, do_like=False):
    w = random.choice([375, 390, 393, 412, 414, 360])
    h = random.choice([812, 844, 852, 896, 915, 780])

    ctx = await browser.new_context(
        viewport={"width": w, "height": h},
        user_agent=random.choice(MOBILE_UAS),
        locale=random.choice(["en-US", "ar-SA", "en-GB", "ar-AE", "fr-FR"]),
        timezone_id=random.choice(TIMEZONES),
        color_scheme=random.choice(["light", "dark"]),
        is_mobile=True,
        has_touch=True,
    )

    ref = random.choice(REFERRERS)
    if ref:
        await ctx.set_extra_http_headers({"Referer": ref})

    # inject cookies for likes
    if do_like and COOKIES:
        cookie_set = COOKIES[idx % len(COOKIES)]
        await ctx.add_cookies(cookie_set)

    page = await ctx.new_page()
    await page.add_init_script(STEALTH_JS)

    ok = False
    liked = False
    try:
        await page.goto(url, wait_until="domcontentloaded", timeout=25000)
        await asyncio.sleep(random.uniform(2, 5))

        # dismiss popups
        for sel in [
            'button:has-text("Accept")', 'button:has-text("Accept all")',
            'button:has-text("Allow")', '[data-e2e="modal-close-inner-button"]',
        ]:
            try:
                btn = page.locator(sel).first
                if await btn.is_visible(timeout=1500):
                    await btn.click()
                    await asyncio.sleep(0.5)
            except:
                pass

        # click video to play
        try:
            vid = page.locator("video").first
            if await vid.is_visible(timeout=4000):
                await vid.click()
        except:
            pass

        # watch
        watch_time = random.uniform(WATCH_MIN, WATCH_MAX)
        await asyncio.sleep(watch_time)

        # try to like
        if do_like and COOKIES:
            for sel in [
                '[data-e2e="like-icon"]', '[data-e2e="browse-like-icon"]',
                'button[aria-label="Like"]', 'span[data-e2e="like-icon"]',
            ]:
                try:
                    lb = page.locator(sel).first
                    if await lb.is_visible(timeout=2000):
                        await lb.click()
                        liked = True
                        await asyncio.sleep(random.uniform(1, 2))
                        break
                except:
                    pass

        # natural scroll
        for _ in range(random.randint(1, 3)):
            await page.mouse.wheel(0, random.randint(60, 250))
            await asyncio.sleep(random.uniform(0.3, 1.5))

        ok = True
        like_txt = " ❤️" if liked else ""
        print(f"  ✓ [{idx}/{total}] {watch_time:.0f}s{like_txt}")

    except Exception as e:
        print(f"  ✗ [{idx}/{total}] {str(e)[:60]}")
    finally:
        await ctx.close()

    return ok


# ── Parallel batch ────────────────────────────────────
async def run_batch(browser, url, start, batch_size, total, do_like):
    tasks = []
    for i in range(batch_size):
        idx = start + i + 1
        if idx > total:
            break
        tasks.append(do_view(browser, url, idx, total, do_like))

    results = await asyncio.gather(*tasks, return_exceptions=True)
    successes = sum(1 for r in results if r is True)
    return successes


# ── Main ──────────────────────────────────────────────
async def main():
    url = os.environ.get("INPUT_URL", "")
    count = int(os.environ.get("INPUT_COUNT", "100"))
    job_type = os.environ.get("INPUT_TYPE", "views")
    order_id = os.environ.get("INPUT_ORDER_ID", "")
    callback = os.environ.get("INPUT_CALLBACK", "")
    secret = os.environ.get("CALLBACK_SECRET", "")

    if not url:
        print("❌ No URL provided")
        return

    do_like = (job_type == "likes")
    if do_like and not COOKIES:
        print("⚠️ Likes requested but no cookies.json — doing views only")
        do_like = False

    print(f"🎬 Order #{order_id}")
    print(f"📹 {url}")
    print(f"📦 {count} {'likes' if do_like else 'views'}")
    print(f"⚡ {PARALLEL} parallel\n")

    total_ok = 0

    async with async_playwright() as p:
        browser = await p.chromium.launch(
            headless=True,
            args=[
                "--disable-blink-features=AutomationControlled",
                "--disable-dev-shm-usage",
                "--no-sandbox",
                "--disable-setuid-sandbox",
            ],
        )

        done = 0
        while done < count:
            batch = min(PARALLEL, count - done)
            ok = await run_batch(browser, url, done, batch, count, do_like)
            total_ok += ok
            done += batch

            # progress
            pct = int(done / count * 100)
            print(f"  📊 {done}/{count} ({pct}%)")

            # gap between batches
            if done < count:
                await asyncio.sleep(random.uniform(2, 6))

        await browser.close()

    print(f"\n✅ Done — {total_ok}/{count} successful")

    # callback to Cloudflare Worker
    if callback and secret and order_id:
        try:
            async with httpx.AsyncClient() as client:
                await client.post(callback, json={
                    "secret": secret,
                    "order_id": order_id,
                    "status": "done",
                    "delivered": total_ok,
                })
            print("📡 Callback sent")
        except Exception as e:
            print(f"📡 Callback failed: {e}")


if __name__ == "__main__":
    asyncio.run(main())
