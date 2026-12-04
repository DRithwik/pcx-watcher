# PCX seat watcher (runs without your laptop or phone)

This checks Prasads PCX shows of *Avengers: Doomsday* on BookMyShow every ~5 min and sends an **urgent ntfy notification** to your phone the moment one opens:

- Thu 17 Dec and Fri 18 Dec: 5 PM onwards (the 5:15 PM show)
- Sat 19 Dec and Sun 20 Dec: any PCX show, all day
- Any PCX variant counts ("PCX Screen", "PCX HDR by BARCO" and so on)

You book and pay yourself (rows G–K, seats 20–28, I23 ideal). It stops after 20 Dec.

## Step 1: Alerts on your phone (1 min)
1. Install **ntfy** from the Play Store or App Store.
2. Tap **+**, then subscribe to topic **`YOUR-PRIVATE-TOPIC`** (keep this name private).
3. To test, open `https://ntfy.sh/YOUR-PRIVATE-TOPIC` in a browser, type "hi" and send. Your phone should buzz.

## Step 2, option A: GitHub Actions (free, no server)
GitHub's computers run the check every ~5 min.
1. Create a **public** repo on GitHub, e.g. `pcx-watcher`. It must be public, because private repos run out of free minutes within a few days.
2. Upload every file from this folder, including `.github/workflows/watch.yml`.
3. In the repo, go to **Settings → Secrets and variables → Actions → New repository secret**. Set the name to `NTFY_TOPIC` and the value to `YOUR-PRIVATE-TOPIC`.
4. Go to **Actions → PCX watcher → Run workflow** for a test run. Open the run's log: lines like `2026-12-18 08:00 AM PCX Screen [...] SOLD OUT` mean it can read BookMyShow.

Notes: GitHub sometimes delays scheduled runs by 5–15 min, and BookMyShow may block GitHub's (US) servers. If the test log shows "odd page" or timeouts, use option B.

## Step 2, option B: any Ubuntu VPS (more reliable)
Oracle Cloud's Always Free tier has Mumbai and Hyderabad regions. Any paid VPS with 1 GB of RAM or more also works.
```bash
scp -r bms-pcx-watcher root@SERVER_IP:~
ssh root@SERVER_IP
cd bms-pcx-watcher && bash setup.sh      # when asked, enter: YOUR-PRIVATE-TOPIC
```
Logs: `journalctl -u bms-pcx-watcher -f`. In this mode it also sends a daily "alive" ping, and warns you if BookMyShow blocks it.

## Changing what it watches
Edit the `WATCH` block at the top of `watcher.py`.
