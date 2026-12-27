#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import random
import re
import string
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from urllib.parse import urlparse

from curl_cffi.requests import Session

FOUND, MISSING, UNKNOWN = "found", "missing", "unknown"
local = threading.local()


@dataclass(frozen=True)
class Site:
    name: str
    url: str
    api: str | None = None
    present: str | None = None
    absent: str | None = None


SITES = [
    Site("GitHub", "https://github.com/{}"),
    Site("GitLab", "https://gitlab.com/{}",
         api="https://gitlab.com/api/v4/users?username={}", present='"username"'),
    Site("Codeberg", "https://codeberg.org/{}"),
    Site("Bitbucket", "https://bitbucket.org/{}/"),
    Site("Launchpad", "https://launchpad.net/~{}"),
    Site("npm", "https://www.npmjs.com/~{}"),
    Site("RubyGems", "https://rubygems.org/profiles/{}"),
    Site("DockerHub", "https://hub.docker.com/u/{}",
         api="https://hub.docker.com/v2/users/{}/"),
    Site("Dev.to", "https://dev.to/{}"),
    Site("CodePen", "https://codepen.io/{}"),
    Site("Replit", "https://replit.com/@{}"),
    Site("Kaggle", "https://www.kaggle.com/{}"),
    Site("HuggingFace", "https://huggingface.co/{}"),
    Site("LeetCode", "https://leetcode.com/u/{}/"),
    Site("Codeforces", "https://codeforces.com/profile/{}",
         api="https://codeforces.com/api/user.info?handles={}", present='"status":"OK"'),
    Site("HackerNews", "https://news.ycombinator.com/user?id={}",
         api="https://hacker-news.firebaseio.com/v0/user/{}.json", present='"id"'),
    Site("Keybase", "https://keybase.io/{}"),

    Site("Telegram", "https://t.me/{}", present='class="tgme_page_title"'),
    Site("VK", "https://vk.com/{}"),
    Site("Mastodon", "https://mastodon.social/@{}"),
    Site("Medium", "https://medium.com/@{}"),
    Site("Habr", "https://habr.com/ru/users/{}/"),
    Site("Pikabu", "https://pikabu.ru/@{}"),
    Site("Gravatar", "https://gravatar.com/{}"),
    Site("Linktree", "https://linktr.ee/{}"),
    Site("Patreon", "https://www.patreon.com/{}"),

    Site("YouTube", "https://www.youtube.com/@{}"),
    Site("Kick", "https://kick.com/{}"),
    Site("SoundCloud", "https://soundcloud.com/{}"),
    Site("Last.fm", "https://www.last.fm/user/{}"),
    Site("Vimeo", "https://vimeo.com/{}"),
    Site("Dribbble", "https://dribbble.com/{}"),
    Site("Letterboxd", "https://letterboxd.com/{}/"),

    Site("Steam", "https://steamcommunity.com/id/{}",
         absent="The specified profile could not be found"),
    Site("Chess.com", "https://www.chess.com/member/{}",
         api="https://api.chess.com/pub/player/{}"),
    Site("Lichess", "https://lichess.org/@/{}",
         api="https://lichess.org/api/user/{}"),
    Site("itch.io", "https://{}.itch.io/"),
    Site("osu!", "https://osu.ppy.sh/users/{}"),
    Site("Speedrun", "https://www.speedrun.com/users/{}",
         api="https://www.speedrun.com/api/v1/users/{}"),
    Site("Minecraft", "https://namemc.com/profile/{}",
         api="https://api.mojang.com/users/profiles/minecraft/{}"),
    Site("Modrinth", "https://modrinth.com/user/{}",
         api="https://api.modrinth.com/v2/user/{}"),
    Site("Gitea", "https://gitea.com/{}"),
    Site("SourceHut", "https://sr.ht/~{}/"),
    Site("Packagist", "https://packagist.org/users/{}/"),
    Site("crates.io", "https://crates.io/users/{}",
         api="https://crates.io/api/v1/users/{}"),
    Site("Codewars", "https://www.codewars.com/users/{}"),
    Site("Exercism", "https://exercism.org/profiles/{}"),
    Site("Scratch", "https://scratch.mit.edu/users/{}/",
         api="https://api.scratch.mit.edu/users/{}"),
    Site("Wikipedia", "https://en.wikipedia.org/wiki/User:{}",
         api="https://en.wikipedia.org/w/api.php?action=query&list=users&ususers={}&format=json",
         absent='"missing"'),
    Site("OpenStreetMap", "https://www.openstreetmap.org/user/{}"),
    Site("DeviantArt", "https://www.deviantart.com/{}"),
    Site("Bandcamp", "https://{}.bandcamp.com/"),
    Site("Mixcloud", "https://www.mixcloud.com/{}/",
         api="https://api.mixcloud.com/{}/"),
    Site("Freesound", "https://freesound.org/people/{}/"),
    Site("SlideShare", "https://www.slideshare.net/{}"),
    Site("Instructables", "https://www.instructables.com/member/{}/"),
    Site("BuyMeACoffee", "https://buymeacoffee.com/{}"),
]


def classify(site: Site, handle: str, status: int, final_url: str, body: str) -> str:
    if status in (404, 410):
        return MISSING
    if site.name == "Codeforces" and status == 400:
        return MISSING
    if status != 200:
        return UNKNOWN

    path = urlparse(final_url).path.lower()
    if any(word in path and word not in handle.lower() for word in ("login", "signin", "signup")):
        return UNKNOWN

    if site.absent and site.absent in body:
        return MISSING
    if site.present and site.present not in body:
        return MISSING
    return FOUND


def get_session() -> Session:
    if not hasattr(local, "session"):
        local.session = Session()
    return local.session


def fetch(url: str, timeout: float, retries: int = 1):
    for attempt in range(retries + 1):
        try:
            response = get_session().get(
                url, impersonate="chrome", timeout=timeout, allow_redirects=True
            )
        except Exception:
            if attempt == retries:
                raise
        else:
            if response.status_code != 429 or attempt == retries:
                return response
        time.sleep(2)


def probe(site: Site, handle: str, timeout: float) -> dict:
    result = {"platform": site.name, "url": site.url.format(handle)}

    if site.url.startswith("https://{}.") and "." in handle:
        return {**result, "state": UNKNOWN, "reason": "точка в нике"}

    try:
        response = fetch((site.api or site.url).format(handle), timeout)
    except Exception as exc:
        return {**result, "state": UNKNOWN, "reason": type(exc).__name__}

    state = classify(site, handle, response.status_code, str(response.url), response.text)
    return {**result, "state": state, "reason": f"HTTP {response.status_code}"}


def check(site: Site, handle: str, timeout: float) -> dict:
    result = probe(site, handle, timeout)
    if result["state"] != FOUND:
        return result

    fake = "".join(random.choices(string.ascii_lowercase, k=16))
    if probe(site, fake, timeout)["state"] != MISSING:
        return {**result, "state": UNKNOWN, "reason": "не подтверждено"}
    return result


def show_progress(done: int, total: int, width: int = 30) -> None:
    if not sys.stderr.isatty():
        return
    filled = width * done // total
    bar = "#" * filled + "-" * (width - filled)
    end = "\n" if done == total else ""
    print(f"\r[{bar}] {done}/{total}", end=end, file=sys.stderr, flush=True)


def scan(handle: str, threads: int, timeout: float) -> dict:
    with ThreadPoolExecutor(max_workers=threads) as pool:
        futures = [pool.submit(check, site, handle, timeout) for site in SITES]
        for done, _ in enumerate(as_completed(futures), 1):
            show_progress(done, len(futures))
        results = [future.result() for future in futures]

    return {
        "username": handle,
        "found": [r for r in results if r["state"] == FOUND],
        "unknown": [r for r in results if r["state"] == UNKNOWN],
    }


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Поиск никнейма по площадкам")
    parser.add_argument("username", nargs="?", help="никнейм (с @ или без)")
    parser.add_argument("--threads", type=int, default=16, help="число потоков")
    parser.add_argument("--timeout", type=float, default=15.0, help="таймаут в секундах")
    parser.add_argument("--json", action="store_true", help="вывод в JSON")
    return parser.parse_args()


def main() -> int:
    args = parse_args()

    try:
        raw = args.username or input("Никнейм: ")
    except (EOFError, KeyboardInterrupt):
        return 1

    handle = raw.strip().lstrip("@")
    if not re.fullmatch(r"[A-Za-z0-9_.-]{1,64}", handle):
        print("Ник может содержать только латиницу, цифры, «_», «.» и «-»", file=sys.stderr)
        return 2

    data = scan(handle, max(1, args.threads), args.timeout)

    if args.json:
        print(json.dumps(data, ensure_ascii=False, indent=2))
        return 0

    print(f"\nНик: {handle}")

    print(f"\nНайдено ({len(data['found'])}):")
    for item in data["found"]:
        print(f"  {item['platform']:<12} {item['url']}")

    if data["unknown"]:
        print(f"\nНе удалось проверить ({len(data['unknown'])}):")
        for item in data["unknown"]:
            print(f"  {item['platform']:<12} {item['reason']:<16} {item['url']}")

    return 0


if __name__ == "__main__":
    sys.exit(main())