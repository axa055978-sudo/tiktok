"""
TikTok Views Engine v2 — Zefoy-powered delivery
Uses zefoy.com to send real views/likes that TikTok counts
Runs on GitHub Actions, triggered by Cloudflare Worker
"""
import asyncio
import os
import random
import sys
import time
import traceback
import httpx
from playwright.async_api import async_playwright

sys.stdout.reconfigure(line_buffering=True)
sys.stderr.reconfigure(line_buffering=True)

print(f"[{time.strftime('%H:%M:%S')}] Engine v2 loaded (zefoy)", flush=True)

# free OCR API keys (ocr.space free tier)
OCR_KEYS = ["K85624412288957", "K88926368388957", "K88015676988957"]

ZEFOY_URLS = ["https://zefoy.com", "https://zefoy.online"]

# known XPaths for service buttons — multiple versions since zefoy updates layout
VIEWS_XPATHS = [
    "/html/body/div[6]/div/div[2]/div/div/div[5]/div/button",
    "/html/body/div[6]/div/div[2]/div/div/div[6]/div/button",
    "/html/body/div[6]/div/div[2]/div/div/div[7]/div/button",
]
HEARTS_XPATHS = [
    "/html/body/div[6]/div/div[2]/div/div/div[3]/div/button",
    "/html/body/div[6]/div/div[2]/div/div/div[4]/div/button",
]
FAVORITES_XPATHS = [
    "/html/body/div[6]/div/div[2]/div/div/div[7]/div/button",
    "/html/body/div[6]/div/div[2]/div/div/div[8]/div/button",
    "/html/body/div[6]/div/div[2]/div/div/div[9]/div/button",
]


# ── OCR captcha ─────────────────────────────────────────
async def ocr_captcha(image_path: str) -> str:
    key = random.choice(OCR_KEYS)
    try:
        async with httpx.AsyncClient(timeout=30) as client:
            with open(image_path, "rb") as f:
                resp = await client.post(
                    "https://api.ocr.space/parse/image",
                    data={
                        "language": "eng",
                        "isOverlayRequired": "false",
                        "scale": "true",
                        "isTable": "false",
                        "filetype": "png",
                    },
                    headers={"apikey": key},
                    files={"file": ("captcha.png", f, "image/png")},
                )
            if resp.status_code != 200:
                print(f"  OCR API {resp.status_code}", flush=True)
                return ""
            result = resp.json()
            if result.get("ParsedResults") and result["ParsedResults"][0].get("ParsedText"):
                text = result["ParsedResults"][0]["ParsedText"].strip()
                text = text.replace("\n", "").replace("\r", "").replace(" ", "").strip()
                return text
    except Exception as e:
        print(f"  OCR error: {str(e)[:80]}", flush=True)
    return ""


# ── captcha solver ──────────────────────────────────────
async def solve_captcha(page) -> bool:
    for attempt in range(6):
        print(f"  captcha try {attempt + 1}/6...", flush=True)
        try:
            await asyncio.sleep(3)

            # find captcha image
            img = None
            for sel in ["div.ua-check form img", "form div div img", ".noscriptcheck img", "form img"]:
                loc = page.locator(sel).first
                try:
                    if await loc.is_visible(timeout=3000):
                        img = loc
                        break
                except:
                    pass

            if not img:
                print("  no captcha image, refreshing...", flush=True)
                await page.screenshot(path="captcha_miss.png")
                await page.reload()
                await asyncio.sleep(4)
                continue

            await img.screenshot(path="captcha.png")

            text = await ocr_captcha("captcha.png")
            if not text:
                print("  OCR empty, refreshing...", flush=True)
                await page.reload()
                await asyncio.sleep(4)
                continue

            print(f"  OCR result: '{text}'", flush=True)

            # find input
            captcha_input = None
            for sel in [
                "div.ua-check form input[type='text']",
                "form div div div input[type='text']",
                "form input[type='text']",
            ]:
                loc = page.locator(sel).first
                try:
                    if await loc.is_visible(timeout=2000):
                        captcha_input = loc
                        break
                except:
                    pass

            if not captcha_input:
                print("  input not found", flush=True)
                await page.reload()
                await asyncio.sleep(4)
                continue

            await captcha_input.fill(text)
            await asyncio.sleep(0.5)

            # submit
            submitted = False
            for sel in [
                "div.ua-check form button[type='submit']",
                "div.ua-check form button",
                "form div div div button",
                "form button[type='submit']",
            ]:
                try:
                    btn = page.locator(sel).first
                    if await btn.is_visible(timeout=1500):
                        await btn.click()
                        submitted = True
                        break
                except:
                    pass
            if not submitted:
                await captcha_input.press("Enter")

            await asyncio.sleep(6)

            # check if solved
            solved = False
            all_xpaths = VIEWS_XPATHS + HEARTS_XPATHS + FAVORITES_XPATHS
            for xpath in all_xpaths:
                try:
                    loc = page.locator(f"xpath={xpath}")
                    if await loc.count() > 0:
                        solved = True
                        break
                except:
                    pass

            if not solved:
                try:
                    cap = page.locator("div.ua-check form img, form div div img").first
                    if not await cap.is_visible(timeout=2000):
                        solved = True
                except:
                    solved = True

            if solved:
                print("  captcha solved!", flush=True)
                return True
            else:
                print("  wrong answer, retrying...", flush=True)
                await page.reload()
                await asyncio.sleep(4)

        except Exception as e:
            print(f"  captcha error: {str(e)[:100]}", flush=True)
            try:
                await page.reload()
            except:
                pass
            await asyncio.sleep(4)

    return False


# ── find service button ─────────────────────────────────
async def find_service_button(page, service: str):
    xpaths = VIEWS_XPATHS
    if service == "likes":
        xpaths = HEARTS_XPATHS
    elif service == "favorites":
        xpaths = FAVORITES_XPATHS

    for xpath in xpaths:
        try:
            btn = page.locator(f"xpath={xpath}")
            if await btn.count() > 0:
                disabled = await btn.is_disabled()
                if not disabled:
                    txt = ""
                    try:
                        txt = await btn.inner_text()
                    except:
                        pass
                    print(f"  found via xpath: '{txt.strip()}'", flush=True)
                    return btn, xpath
                else:
                    print(f"  found but OFFLINE", flush=True)
        except:
            pass

    # fallback: text scan
    print("  xpath miss — scanning buttons...", flush=True)
    keywords = {
        "views": ["view", "مشاهد"],
        "likes": ["heart", "like", "إعجاب"],
        "favorites": ["favorite", "fav", "مفضل"],
    }
    target_words = keywords.get(service, keywords["views"])
    all_buttons = page.locator("button")
    n = await all_buttons.count()
    for i in range(n):
        btn = all_buttons.nth(i)
        try:
            txt = (await btn.inner_text()).lower().strip()
            for word in target_words:
                if word in txt:
                    disabled = await btn.is_disabled()
                    if not disabled:
                        print(f"  found by text: '{txt}'", flush=True)
                        return btn, None
                    else:
                        print(f"  '{txt}' OFFLINE", flush=True)
        except:
            pass

    return None, None


# ── guess panel div ──────────────────────────────────────
def guess_panel_div(xpath: str) -> int:
    if not xpath:
        return 10
    try:
        parts = xpath.split("/div[")
        if len(parts) >= 4:
            last_div = int(parts[3].split("]")[0])
            return last_div + 5
    except:
        pass
    return 10


# ── parse cooldown ───────────────────────────────────────
def parse_cooldown(text: str) -> int:
    minutes = 0
    seconds = 0
    parts = text.split()
    for i, part in enumerate(parts):
        if "minute" in part.lower() and i > 0:
            try:
                minutes = int(parts[i - 1])
            except:
                pass
        if "second" in part.lower() and i > 0:
            try:
                seconds = int(parts[i - 1])
            except:
                pass
    return minutes * 60 + seconds


# ── send views/likes ─────────────────────────────────────
async def send_service(page, url: str, panel_div: int, target: int) -> int:
    total_sent = 0
    sends_needed = max(target // 1000 + 1, 1)
    max_attempts = sends_needed + 5

    for attempt in range(max_attempts):
        print(f"\n  --- send #{attempt + 1} ---", flush=True)
        try:
            # find URL input
            url_input = None
            for sel in [
                f"xpath=/html/body/div[{panel_div}]/div/form/div/input",
                f"xpath=/html/body/div[{panel_div}]//input",
            ]:
                try:
                    loc = page.locator(sel).first
                    if await loc.is_visible(timeout=3000):
                        url_input = loc
                        break
                except:
                    pass

            if not url_input:
                # broader fallback
                inputs = page.locator("input[type='text']:visible, input:not([type]):visible")
                n = await inputs.count()
                if n > 0:
                    url_input = inputs.nth(n - 1)
                    print(f"  fallback input #{n}", flush=True)
                else:
                    print("  no input found", flush=True)
                    await page.screenshot(path=f"no_input_{attempt}.png")
                    break

            await url_input.fill("")
            await asyncio.sleep(0.5)
            await url_input.fill(url)
            await asyncio.sleep(2)

            # click search/validate
            search_btn = None
            for sel in [
                f"xpath=/html/body/div[{panel_div}]/div/form/div/div/button",
                f"xpath=/html/body/div[{panel_div}]//form//button",
            ]:
                try:
                    loc = page.locator(sel).first
                    if await loc.is_visible(timeout=2000):
                        search_btn = loc
                        break
                except:
                    pass

            if search_btn:
                await search_btn.click()
            else:
                await url_input.press("Enter")

            await asyncio.sleep(5)

            # check cooldown
            try:
                span = page.locator(f"xpath=/html/body/div[{panel_div}]/div/div/span[1]").first
                if await span.is_visible(timeout=3000):
                    span_text = await span.inner_text()
                    if "wait" in span_text.lower() or "please" in span_text.lower():
                        wait_secs = parse_cooldown(span_text)
                        if wait_secs > 0:
                            print(f"  cooldown {wait_secs}s...", flush=True)
                            await asyncio.sleep(wait_secs + 3)
                            # re-submit
                            if search_btn:
                                await search_btn.click()
                            else:
                                await url_input.press("Enter")
                            await asyncio.sleep(5)
            except:
                pass

            # find SEND button
            send_btn = None
            for sel in [
                f"xpath=/html/body/div[{panel_div}]/div/div/div[1]/div/form/button",
                f"xpath=/html/body/div[{panel_div}]//div//form/button",
            ]:
                try:
                    loc = page.locator(sel).first
                    if await loc.is_visible(timeout=5000):
                        send_btn = loc
                        break
                except:
                    pass

            if send_btn:
                btn_text = ""
                try:
                    btn_text = await send_btn.inner_text()
                except:
                    pass
                await send_btn.click()
                total_sent += 1000
                print(f"  SENT! total ~{total_sent} | btn='{btn_text.strip()}'", flush=True)

                if total_sent >= target:
                    break

                await asyncio.sleep(4)
            else:
                print("  send button not found", flush=True)
                await page.screenshot(path=f"no_send_{attempt}.png")

                # fallback: any button in the panel
                await asyncio.sleep(5)
                try:
                    forms = page.locator(f"xpath=/html/body/div[{panel_div}]//form/button")
                    if await forms.count() > 0:
                        btn = forms.last
                        await btn.click()
                        total_sent += 1000
                        print(f"  SENT (fallback)! total ~{total_sent}", flush=True)
                except:
                    pass

        except Exception as e:
            print(f"  error: {str(e)[:120]}", flush=True)
            await asyncio.sleep(3)

    return total_sent


# ── main ─────────────────────────────────────────────────
async def main():
    print(f"[{time.strftime('%H:%M:%S')}] main() started", flush=True)

    url = os.environ.get("INPUT_URL", "")
    count = int(os.environ.get("INPUT_COUNT", "100"))
    job_type = os.environ.get("INPUT_TYPE", "views")
    order_id = os.environ.get("INPUT_ORDER_ID", "")
    callback = os.environ.get("INPUT_CALLBACK", "")

    if not url:
        print("ERROR: No URL", flush=True)
        return

    print(f"Order: #{order_id}", flush=True)
    print(f"URL: {url}", flush=True)
    print(f"Target: {count} {job_type}", flush=True)

    service = "views"
    if job_type == "likes":
        service = "likes"

    total_delivered = 0

    print(f"[{time.strftime('%H:%M:%S')}] Starting Playwright...", flush=True)
    try:
        async with async_playwright() as p:
            print(f"[{time.strftime('%H:%M:%S')}] Launching browser...", flush=True)
            browser = await p.chromium.launch(
                headless=True,
                args=[
                    "--disable-blink-features=AutomationControlled",
                    "--disable-dev-shm-usage",
                    "--no-sandbox",
                    "--disable-setuid-sandbox",
                    "--disable-gpu",
                ],
            )

            page = await browser.new_page(
                user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.6261.94 Safari/537.36",
                viewport={"width": 1280, "height": 800},
            )

            await page.add_init_script("""
                Object.defineProperty(navigator, 'webdriver', {get: () => undefined});
                Object.defineProperty(navigator, 'plugins', {get: () => [1,2,3,4,5]});
                Object.defineProperty(navigator, 'languages', {get: () => ['en-US','en']});
                window.chrome = { runtime: {} };
            """)

            # 1) navigate to zefoy
            loaded = False
            for zefoy_url in ZEFOY_URLS:
                try:
                    print(f"[{time.strftime('%H:%M:%S')}] Trying {zefoy_url}...", flush=True)
                    await page.goto(zefoy_url, wait_until="domcontentloaded", timeout=30000)
                    loaded = True
                    break
                except Exception as e:
                    print(f"  failed: {str(e)[:60]}", flush=True)

            if not loaded:
                print("FATAL: cannot reach zefoy", flush=True)
                await browser.close()
                return

            await asyncio.sleep(3)
            await page.screenshot(path="01_landing.png")

            # 2) solve captcha
            print(f"[{time.strftime('%H:%M:%S')}] Solving captcha...", flush=True)
            if not await solve_captcha(page):
                print("FATAL: captcha failed", flush=True)
                await page.screenshot(path="captcha_fatal.png")
                await browser.close()
                if callback and order_id:
                    try:
                        async with httpx.AsyncClient() as client:
                            await client.post(callback, json={"status": "failed", "delivered": 0})
                    except:
                        pass
                return

            await page.screenshot(path="02_main.png")

            # 3) find service button
            print(f"[{time.strftime('%H:%M:%S')}] Finding {service}...", flush=True)
            btn, btn_xpath = await find_service_button(page, service)

            if not btn:
                if service == "likes":
                    print("  likes offline — trying favorites...", flush=True)
                    btn, btn_xpath = await find_service_button(page, "favorites")

                if not btn:
                    print(f"FATAL: {service} not available", flush=True)
                    await page.screenshot(path="service_offline.png")
                    await browser.close()
                    if callback and order_id:
                        try:
                            async with httpx.AsyncClient() as client:
                                await client.post(callback, json={"status": "failed", "delivered": 0})
                        except:
                            pass
                    return

            await btn.click()
            await asyncio.sleep(3)
            await page.screenshot(path="03_panel.png")

            # 4) find panel div
            panel_div = guess_panel_div(btn_xpath)
            print(f"  panel div guess: {panel_div}", flush=True)

            found_panel = False
            for try_div in [panel_div, panel_div - 1, panel_div + 1, panel_div - 2, panel_div + 2]:
                try:
                    loc = page.locator(f"xpath=/html/body/div[{try_div}]//input")
                    if await loc.count() > 0:
                        panel_div = try_div
                        found_panel = True
                        print(f"  confirmed div: {panel_div}", flush=True)
                        break
                except:
                    pass

            if not found_panel:
                print(f"  using guess: div[{panel_div}]", flush=True)

            # 5) deliver
            print(f"[{time.strftime('%H:%M:%S')}] Sending {service}...", flush=True)
            total_delivered = await send_service(page, url, panel_div, count)

            await browser.close()
            print(f"[{time.strftime('%H:%M:%S')}] Browser closed", flush=True)

    except Exception as e:
        print(f"FATAL: {e}", flush=True)
        traceback.print_exc()
        sys.stdout.flush()
        sys.stderr.flush()

    print(f"\nDONE: ~{total_delivered} {job_type} delivered", flush=True)

    if callback and order_id:
        try:
            async with httpx.AsyncClient() as client:
                resp = await client.post(callback, json={
                    "status": "done" if total_delivered > 0 else "failed",
                    "delivered": total_delivered,
                })
            print(f"Callback ({resp.status_code})", flush=True)
        except Exception as e:
            print(f"Callback failed: {e}", flush=True)


if __name__ == "__main__":
    print(f"[{time.strftime('%H:%M:%S')}] __main__ entry", flush=True)
    asyncio.run(main())
