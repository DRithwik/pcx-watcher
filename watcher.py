#!/usr/bin/env python3
"""
BookMyShow PCX seat watcher -> Telegram alert.

Watches Prasads Multiplex (Hyderabad) PCX Screen shows of Avengers: Doomsday
and pings you on Telegram the moment a show in your window becomes bookable.
It only WATCHES. You book (and pay) yourself on your phone.

Usage:
  python3 watcher.py --once     # one check, prints what it sees (use to test)
  python3 watcher.py            # loop forever (systemd runs this)
"""

import argparse
import datetime as dt
import json
import os
import random
import re
import sys
import time
from pathlib import Path
from zoneinfo import ZoneInfo

import requests
from playwright.sync_api import sync_playwright, TimeoutError as PWTimeout

IST = ZoneInfo("Asia/Kolkata")

# ----------------------------- CONFIG ---------------------------------------
CITY = "hyderabad"
SLUG = "avengers-doomsday"
# Known format pages. More (e.g. "HDR by Barco") are discovered automatically.
EVENT_IDS = ["ET00526306", "ET00439706"]   # MS-Infinity 3D, 2D

# date -> earliest show time to care about (24h "HH:MM"). "00:00" = all day.
# Any PCX variant counts ("PCX Screen", "PCX HDR by BARCO", ...).
WATCH = {
    "2026-12-17": "17:00",   # Thu evening (5:15 PM)
    "2026-12-18": "17:00",   # Fri evening (5:15 PM preferred)
    "2026-12-19": "00:00",   # Sat all day
    "2026-12-20": "00:00",   # Sun all day
}

INTERVAL_SEC = int(os.getenv("INTERVAL_SEC", "300"))   # 5 min
JITTER_SEC = 45
SOLD_OUT_GREY = (179, 179, 179)   # BMS greys out the time text when sold out
FAIL_ALERT_AFTER = 6              # consecutive failed rounds before warning you
STATE_FILE = Path(os.getenv("STATE_FILE", Path(__file__).with_name("state.json")))
STOP_AFTER = dt.datetime(2026, 12, 20, 23, 59, tzinfo=IST)
# -----------------------------------------------------------------------------

NTFY_TOPIC = os.getenv("NTFY_TOPIC", "")          # e.g. pcx-rithwik-8f3k2q
TG_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "")
TG_CHAT = os.getenv("TELEGRAM_CHAT_ID", "")

EXTRACT_JS = r"""
() => {
  const out = [];
  const re = /^(\d\d:\d\d [AP]M)\s*(PCX[^\n]{0,30})$/;
  document.querySelectorAll('div, button').forEach(e => {
    const s = (e.innerText || '').trim();
    const m = s.match(re);
    if (!m) return;
    const leaf = [...e.querySelectorAll('*')]
      .find(x => x.children.length === 0 && /\d\d:\d\d/.test(x.innerText || ''));
    const color = leaf ? getComputedStyle(leaf).color : '';
    out.push({ time: m[1], screen: m[2].trim(), color });
  });
  const venueOk = document.body.innerText.includes('Prasads');
  const ids = [...new Set((document.documentElement.innerHTML
      .match(/avengers-doomsday[^"'\s]{0,80}?(ET\d{8})/g) || [])
      .map(x => x.match(/ET\d{8}/)[0]))];
  return { shows: out, venueOk, title: document.title, ids };
}
"""


def log(*a):
    print(dt.datetime.now(IST).strftime("%d %b %H:%M:%S"), *a, flush=True)


def tg(text):
    """Send an alert via ntfy (if NTFY_TOPIC set) and/or Telegram."""
    if NTFY_TOPIC:
        try:
            requests.post(f"https://ntfy.sh/{NTFY_TOPIC}", data=text.encode("utf-8"),
                          headers={"Priority": "urgent" if "OPEN" in text else "default",
                                   "Title": "PCX watcher"}, timeout=15)
        except Exception as e:
            log("ntfy error:", e)
    if not (TG_TOKEN and TG_CHAT):
        if not NTFY_TOPIC:
            log("[no notifier configured]", text)
        return
    try:
        requests.post(
            f"https://api.telegram.org/bot{TG_TOKEN}/sendMessage",
            json={"chat_id": TG_CHAT, "text": text, "disable_web_page_preview": True},
            timeout=15,
        )
    except Exception as e:  # never crash the loop on a notify failure
        log("telegram error:", e)


def load_state():
    try:
        return json.loads(STATE_FILE.read_text())
    except Exception:
        return {"open": [], "fails": 0, "last_heartbeat": ""}


def save_state(st):
    STATE_FILE.write_text(json.dumps(st))


def to_24h(t12):
    return dt.datetime.strptime(t12, "%I:%M %p").strftime("%H:%M")


def is_grey(color):
    nums = tuple(int(n) for n in re.findall(r"\d+", color)[:3])
    return nums == SOLD_OUT_GREY or (len(nums) == 3 and min(nums) >= 170)


def url_for(event_id, date_iso):
    return (f"https://in.bookmyshow.com/movies/{CITY}/{SLUG}/buytickets/"
            f"{event_id}/{date_iso.replace('-', '')}")


def check_once(page):
    """Returns (bookable list, all-seen list, errors list)."""
    bookable, seen, errors = [], [], []
    for date_iso, from_time in WATCH.items():
        done = set()
        queue = list(EVENT_IDS)
        while queue:
            ev = queue.pop(0)
            if ev in done or len(done) >= 8:
                continue
            done.add(ev)
            url = url_for(ev, date_iso)
            try:
                page.goto(url, wait_until="domcontentloaded", timeout=45000)
                page.wait_for_timeout(3500)
                data = page.evaluate(EXTRACT_JS)
            except PWTimeout:
                errors.append(f"timeout {date_iso} {ev}")
                continue
            except Exception as e:
                errors.append(f"{date_iso} {ev}: {e.__class__.__name__}")
                continue

            if "Showtimes" not in data["title"] and not data["shows"]:
                # probably a bot-check / captcha / error page
                errors.append(f"odd page {date_iso} {ev}: {data['title'][:60]}")
                continue

            for new_id in data.get("ids", []):      # other formats, e.g. HDR by Barco
                if new_id not in done and new_id not in queue:
                    queue.append(new_id)
                    if new_id not in EVENT_IDS:
                        EVENT_IDS.append(new_id)
                        log("discovered format page", new_id)

            for s in {(x["time"], x["screen"], x["color"]) for x in data["shows"]}:
                t24 = to_24h(s[0])
                if t24 < from_time:
                    continue
                key = f"{date_iso} {s[0]} {s[1]}"
                status = "SOLD OUT" if is_grey(s[2]) else "OPEN"
                seen.append(f"{key} [{ev}] {status}")
                if status == "OPEN":
                    bookable.append((key, url))
    return bookable, seen, errors


def round_(page, st, verbose):
    bookable, seen, errors = check_once(page)
    if verbose or seen:
        for line in sorted(set(seen)):
            log("  ", line)

    # Bot-block / breakage watchdog
    if errors and not seen:
        st["fails"] += 1
        log("errors:", errors)
        if st["fails"] == FAIL_ALERT_AFTER:
            tg("⚠️ PCX watcher: BookMyShow pages failing for ~30 min "
               "(maybe blocked). Check the server logs.\n" + "\n".join(errors[:4]))
    else:
        if st["fails"] >= FAIL_ALERT_AFTER:
            tg("✅ PCX watcher is reading BookMyShow again.")
        st["fails"] = 0

    # Alert only on newly-opened shows (and again if it re-opens after selling out)
    now_open = sorted({k for k, _ in bookable})
    new = [b for b in bookable if b[0] not in st["open"]]
    seen_keys = set()
    for key, url in new:
        if key in seen_keys:
            continue
        seen_keys.add(key)
        tg(f"🎬 PCX OPEN: Avengers Doomsday {key} at Prasads\n"
           f"Book now (rows G–K, seats 20–28, I23 ideal):\n{url}")
        log("ALERT", key)
    st["open"] = now_open

    # Daily heartbeat at ~9 AM so you know it's alive
    today = dt.datetime.now(IST).strftime("%Y-%m-%d")
    if not verbose and dt.datetime.now(IST).hour >= 9 and st.get("last_heartbeat") != today:
        tg(f"🟢 PCX watcher alive. Open now: {', '.join(now_open) or 'none'}")
        st["last_heartbeat"] = today
    save_state(st)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--once", action="store_true", help="single check, verbose")
    args = ap.parse_args()

    if dt.datetime.now(IST) >= STOP_AFTER:
        log("Past 20 Dec, nothing to watch.")
        return
    st = load_state()
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True, args=["--no-sandbox"])
        ctx = browser.new_context(
            locale="en-IN",
            timezone_id="Asia/Kolkata",
            viewport={"width": 1280, "height": 900},
            user_agent=("Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
                        "(KHTML, like Gecko) Chrome/131.0 Safari/537.36"),
        )
        page = ctx.new_page()

        if args.once:
            round_(page, st, verbose=True)
            browser.close()
            return

        tg("🚀 PCX watcher started (every ~5 min until 20 Dec).")
        while dt.datetime.now(IST) < STOP_AFTER:
            try:
                round_(page, st, verbose=False)
            except Exception as e:
                log("round crashed:", e)
                try:
                    page.close()
                except Exception:
                    pass
                page = ctx.new_page()
            time.sleep(INTERVAL_SEC + random.randint(-JITTER_SEC, JITTER_SEC))
        tg("🏁 PCX watcher finished (past 20 Dec).")
        browser.close()


if __name__ == "__main__":
    sys.exit(main())
