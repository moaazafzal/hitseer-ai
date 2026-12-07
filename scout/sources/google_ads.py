"""Ads on Google (Play, YouTube, Search, other apps and sites): the data files of the Google Ads Transparency Center.

Because of the EU Digital Services Act, Google publishes every ad it showed in the EEA and Turkey in the last 12 months,
as files for free download without a login (storage.googleapis.com/ads-transparency-center/api-data/README.txt). On
2026-12-07 these were 164 million ads in 2,500 files, 426 GB, written the same day. An ad has its advertiser, format,
topic and, per country, its first and last day and how often it was shown: a range, counted until 90 days before the
export, so an ad has no number in its first 90 days. It has no text, picture or video and does not name the advertised
app: for that a person opens the ad's page at Google. So the ads belong to a studio, matched by company name, and never
to one game.

`scan()` reads all files once a week on a GitHub runner (.github/workflows/google-ads.yml). It streams them, stores
nothing and writes one small file: the advertisers with ads about games, what they run and their most shown ads. The job
google_ads matches that file with our studios every 6 hours, so a studio found on Tuesday has its ads the same day.
98% of the ads of known game studios are filed under TOPIC (sample of 2026-12-07), so only these are counted.

Google's terms (adstransparency.google.com/terms) allow information and research only: never sell or monetize this data.
"""
from __future__ import annotations

import gzip
import heapq
import json
import logging
import pickle
import re
import tempfile
import time
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor, as_completed
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from sys import intern
from typing import Iterable, Iterator

from ..analysis.companies import HOME, company, same_form
from ..http import HttpError, fetch, lines

log = logging.getLogger("scout.google_ads")

SOURCE = "google_ads"
LIST = "https://storage.googleapis.com/storage/v1/b/ads-transparency-center/o"
FILES = "https://storage.googleapis.com/ads-transparency-center/"
FOLDER = "api-data/creative-stats/"
TOPIC = "Hobbies, Games & Leisure"  # Google's topic for games; also toys, books and hobby shops
RUNNING_DAYS = 7  # an ad shown in the last 7 days of the data counts as running
TOP_ADS = 20  # the most shown ads kept per advertiser, running ones first
NEW_ADS = 10  # and the newest ones
ATTEMPTS = 5  # per file
BATCH = 20  # files per task of a process


# ------------------------------------------------------------------------------------------------ Google's files
def export() -> tuple[datetime, list[dict]]:
    """When Google wrote its newest export, and its files. The folder also keeps files of older exports, which had more."""
    items: list[dict] = []
    page = None
    while True:
        d = fetch(LIST, SOURCE, params={"prefix": FOLDER, "maxResults": 1000, **({"pageToken": page} if page else {}),
                                        "fields": "nextPageToken,items(name,size,updated,generation)"}).json()
        items += [i for i in d.get("items", []) if re.search(r"/data-\d+\.json$", i["name"])]
        page = d.get("nextPageToken")
        if not page:
            break
    if not items:
        raise HttpError("Google's folder has no data files: has the download moved?")
    written = {i["name"]: datetime.fromisoformat(i["updated"]) for i in items}
    newest = max(written.values())
    current = sorted((i for i in items if newest - written[i["name"]] < timedelta(hours=3)), key=lambda i: i["name"])
    if [int(re.findall(r"\d+", i["name"])[-1]) for i in current] != list(range(len(current))):
        raise HttpError("Google's newest export is not complete: it is probably being written")
    return newest, current


# ------------------------------------------------------------------------------------------------ counting
OPEN = 10 ** 15  # an upper end from here on means "or more": Google's last step is "10 million to 2^63 - 1"


def _range(stats: dict) -> tuple[int, int] | None:
    """How often an ad was shown. None: Google does not say yet."""
    high = int(stats.get("times_shown_upper_bound") or 0)
    return (int(stats.get("times_shown_lower_bound") or 0), min(OPEN, high)) if high else None


def _ends(low: int, high: int) -> list[int | None]:
    return [low, None if high >= OPEN else high]


def best(ads: list[dict], week: str) -> list[dict]:
    """The TOP_ADS most shown ads, those that still run first, and the NEW_ADS newest."""
    most = heapq.nlargest(TOP_ADS, ads, key=lambda a: (a["last"] >= week, (a["views"] or [0])[0], a["last"], a["id"]))
    new = heapq.nlargest(NEW_ADS, ads, key=lambda a: (a["first"], a["n"], a["id"]))
    return list({a["id"]: a for a in most + new}.values())


class Advertiser:
    """The ads of one advertiser about games. `merge` adds what another file or process counted."""
    __slots__ = ("name", "legal", "country", "ads", "month", "new", "before", "formats", "running", "views", "shown_on",
                 "countries", "months", "first", "last", "kept")
    SUMS = ("ads", "month", "new", "before")
    COUNTERS = ("formats", "running", "shown_on", "countries", "months")

    def __init__(self, row: dict):
        self.name, self.legal, self.country = (row.get(k) or None for k in (
            "advertiser_disclosed_name", "advertiser_legal_name", "advertiser_location"))
        self.ads = self.month = self.new = self.before = 0
        self.formats, self.running, self.shown_on, self.countries, self.months = (Counter() for _ in range(5))
        self.views = [0, 0]
        self.first, self.last = "9999", ""
        self.kept: list[dict] = []

    def add(self, row: dict, days: dict[str, str]) -> None:
        regions = [r for r in row["region_stats"] if r.get("first_shown") and r.get("last_shown")]
        if not regions:
            return
        fmt = intern(row["ad_format_type"].lower())  # the same few strings in millions of ads: one copy of each
        first, last = intern(min(r["first_shown"] for r in regions)), intern(max(r["last_shown"] for r in regions))
        # "EEA" is Google's own sum of its countries; Turkey comes on top.
        whole = [r for r in regions if r["region_code"] in ("EEA", "TR")] or regions
        ranges = [r for r in map(_range, whole) if r]
        low, high = sum(r[0] for r in ranges), sum(r[1] for r in ranges)
        on: Counter = Counter()
        for r in whole:
            for s in (r.get("surface_serving_stats") or {}).get("surface_serving_stats") or []:
                if n := (_range(s) or [0])[0]:  # every ad has "0 to 1,000" for every place, also where it never ran
                    on[intern(s["surface"].lower())] += n
        places = sorted(((_range(r) or (0, 0), intern(r["region_code"]), r["last_shown"]) for r in regions if r["region_code"] != "EEA"),
                        reverse=True)
        runs = last >= days["week"]
        self.ads += 1
        self.formats[fmt] += 1
        if first > days["year"]:  # older ads are only in the files when they still ran in the last 12 months
            self.months[first[:7]] += 1
        self.views[0] += low
        self.views[1] += high
        self.shown_on.update(on)
        self.month += last >= days["month"]
        self.new += first >= days["month"]
        self.before += days["months"] <= first < days["month"]
        if runs:
            self.running[fmt] += 1
            self.countries.update(code for _, code, until in places if until >= days["week"])
        self.first, self.last = min(self.first, first), max(self.last, last)
        ad = {"id": row["creative_id"], "format": fmt, "first": first, "last": last, "views": _ends(low, high) if ranges else None,
              "countries": [code for _, code, _ in places[:6]], "n": len(places), **({"on": dict(on)} if on else {})}
        self._keep([ad], days)

    def _keep(self, ads: list[dict], days: dict[str, str]) -> None:
        self.kept += ads
        if len(self.kept) >= 4 * TOP_ADS:
            self.kept = best(self.kept, days["week"])

    def merge(self, other: Advertiser, days: dict[str, str]) -> None:
        for k in self.SUMS:
            setattr(self, k, getattr(self, k) + getattr(other, k))
        for k in self.COUNTERS:
            getattr(self, k).update(getattr(other, k))
        self.views = [a + b for a, b in zip(self.views, other.views)]
        self.first, self.last = min(self.first, other.first), max(self.last, other.last)
        self._keep(other.kept, days)

    def record(self, id: str, all_ads: int, days: dict[str, str]) -> dict:
        return {"id": id, "name": self.name, "legal": self.legal if self.legal != self.name else None, "country": self.country,
                "all_ads": all_ads, "ads": self.ads, "running": sum(self.running.values()), "month": self.month, "new": self.new,
                "before": self.before, "views": _ends(*self.views), "first": self.first, "last": self.last,
                "formats": dict(self.running or self.formats), "shown_on": dict(self.shown_on.most_common()),
                "countries": dict(self.countries.most_common()),
                "months": dict(sorted(self.months.items())), "top": best(self.kept, days["week"])}


def count(rows: Iterable[bytes], days: dict[str, str]) -> tuple[Counter, dict[bytes, Advertiser]]:
    """Ads per advertiser, and the advertisers with ads about games. A line is only parsed when its topic is games: the
    ids are read from their fixed place, {"advertiser_id":"AR12345678901234567890", ..."""
    total: Counter = Counter()
    games: dict[bytes, Advertiser] = {}
    topic = json.dumps(TOPIC).replace("&", "\\u0026").encode()  # as Google writes it
    for line in rows:
        if line[:18] != b'{"advertiser_id":"' or line[40:41] != b'"':
            if line.strip():
                raise ValueError(f"unknown form of a line in Google's file: {line[:80]!r}")
            continue
        id = line[18:40]
        total[id] += 1
        at = line.rfind(b'"topic":')
        if at >= 0 and line.startswith(topic, at + 8):
            row = json.loads(line)
            if id not in games:
                games[id] = Advertiser(row)
            games[id].add(row, days)
    return total, games


def _merge(total: Counter, games: dict, more: tuple[Counter, dict], days: dict[str, str]) -> None:
    for id, n in more[0].items():
        total[id] += n
    for id, a in more[1].items():
        if id in games:
            games[id].merge(a, days)
        else:
            games[id] = a


def _days(day: date) -> dict[str, str]:
    """First days of the periods that end with `day`. "year" is the last day before its 12 calendar months."""
    ago = lambda n: (day - timedelta(days=n)).isoformat()  # noqa: E731
    return {"week": ago(RUNNING_DAYS - 1), "month": ago(29), "months": ago(59),
            "year": f"{day.year - 1}-{day.month:02d}-31"}


def _read(files: list[dict], day: date, folder: str) -> tuple[str, int]:
    """One task of a process: read these files and leave the counts in `folder`. A file counts once it was read to its end."""
    total: Counter = Counter()
    games: dict[bytes, Advertiser] = {}
    days = _days(day)
    for f in files:
        for attempt in range(1, ATTEMPTS + 1):
            try:
                # The generation makes sure that the file is still the one that was listed.
                part = count(lines(f"{FILES}{f['name']}?generation={f['generation']}", SOURCE, size=int(f["size"])), days)
                break
            except HttpError as e:
                if attempt == ATTEMPTS or e.status in (403, 404, 412):
                    raise
                log.warning("again: %s", e)
                time.sleep(2 ** attempt)
        _merge(total, games, part, days)
    out = tempfile.NamedTemporaryFile(dir=folder, suffix=".part", delete=False)
    with out:
        pickle.dump((total, games), out, protocol=5)
    return out.name, sum(int(f["size"]) for f in files)


def scan(out: str | Path, workers: int = 4, limit: int | None = None) -> dict:
    """Read Google's newest export (or only `limit` of its files, for tests) and write the advertisers of games to `out`,
    gzipped JSON lines: one line about the read, then one per advertiser. An advertiser's ads are spread over all files, so
    every process meets nearly every advertiser: they hand over their counts after each BATCH and only this one has them all."""
    t0 = time.monotonic()
    written, files = export()
    day = written.date()
    days = _days(day)
    listed = len(files)
    files = files[:limit] if limit else files
    total: Counter = Counter()
    games: dict[bytes, Advertiser] = {}
    size = 0
    with tempfile.TemporaryDirectory() as folder, ProcessPoolExecutor(workers) as pool:
        tasks = [pool.submit(_read, files[i:i + BATCH], day, folder) for i in range(0, len(files), BATCH)]
        try:
            for n, task in enumerate(as_completed(tasks), 1):
                path, read = task.result()
                with open(path, "rb") as f:
                    _merge(total, games, pickle.load(f), days)
                Path(path).unlink()
                size += read
                if n % 10 == 0 or n == len(tasks):
                    log.info("%d of %d GB after %d s", size / 1e9, sum(int(f["size"]) for f in files) / 1e9, time.monotonic() - t0)
        except BaseException:
            pool.shutdown(wait=False, cancel_futures=True)
            raise
    meta = {"day": day.isoformat(), "written": written.isoformat(), "read_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "files": len(files), "of_files": listed, "gb": round(size / 1e9, 1), "ads": sum(total.values()), "advertisers": len(total),
            "game_ads": sum(a.ads for a in games.values()), "game_advertisers": len(games), "seconds": round(time.monotonic() - t0)}
    with gzip.open(out, "wt", encoding="utf-8") as f:
        f.write(json.dumps(meta) + "\n")
        for id, a in sorted(games.items()):
            f.write(json.dumps(a.record(id.decode(), total[id], days), ensure_ascii=False, separators=(",", ":")) + "\n")
    return meta


# ------------------------------------------------------------------------------------------------ our studios
MIN_SHARE = 0.5  # of an advertiser's ads that must be about games when its name alone does not prove who it is
MANY_ADS = 100  # ads about games that only a company of some size has
SOME_ADS = 10


def load(path: str | Path) -> tuple[dict, Iterator[dict]]:
    """What `scan` wrote: about the read, and the advertisers one by one."""
    f = gzip.open(path, "rt", encoding="utf-8")
    return json.loads(next(f)), (json.loads(line) for line in f)


def _play(a: dict) -> bool:
    """Whether its ads reach Google Play: at least 1% of the counted views."""
    return a["shown_on"].get("play", 0) * 100 >= sum(a["shown_on"].values()) > 0


def _is_studio(a: dict, form: frozenset[str], studio: dict, forms: set[frozenset[str]], countries: set[str], accounts: int) -> bool:
    """Whether a company is a studio with the same name. `form`: the legal form in the company's name, `forms`: those in the
    studio's names, `countries`: of all advertisers with this name, `accounts`: how many of the studio's store have it.

    With the same legal form it is the same company. The name alone proves less: "Ubisoft" is not "UBI Soft Pvt Ltd", and
    many people are called Muhammad Ali. Then most of its ads must be about games, it must have several or reach Google
    Play, and more has to fit: for two different legal forms ("Square Enix Inc", "SQUARE ENIX Co., Ltd.": one group, or two
    companies) its size, for a name without one the country, for two names without one both."""
    known = {f for f in forms if f}
    if form and any(same_form(form, f) for f in known):
        return True
    play, many = _play(a), a["ads"] >= MANY_ADS
    if a["ads"] / a["all_ads"] < MIN_SHARE or not (play or a["ads"] >= SOME_ADS):
        return False
    if form and known:
        return play and a["ads"] >= SOME_ADS or many and studio["games"] >= SOME_ADS
    if form and (many or play and a["ads"] >= SOME_ADS):
        return True
    if not (form or known or many or play and accounts <= 1):
        return False
    if studio["country"]:
        return a["country"] == studio["country"]
    return countries <= {a["country"]} and all(a["country"] in HOME[x] for f in known for x in f if x in HOME)


def _advertises_apps(a: dict) -> bool:
    """Whether a company that is none of our studios belongs in the list: its ads are mostly videos about games, run now and
    reach Google Play. The topic also has pet shops, photo books, lotteries and betting, which show texts and pictures."""
    return (a["month"] >= SOME_ADS and a["ads"] / a["all_ads"] >= MIN_SHARE
            and a["formats"].get("video", 0) * 2 >= sum(a["formats"].values())
            and a["shown_on"].get("play", 0) * 10 >= sum(a["shown_on"].values()))


def companies(advertisers: Iterable[dict], studios: Iterable[dict], day: str) -> list[tuple[dict, set[int]]]:
    """The companies to show (records of `joined`), each with the ids of the studios that it is. A studio has "id",
    "platform", "country", "games" (how many), its "names" and "also": the names of the same company on the other store."""
    names: dict[str, dict[int, tuple[dict, set[frozenset[str]]]]] = defaultdict(dict)
    called: Counter = Counter()
    for s in studios:
        called.update((letters, s["platform"]) for letters in {company(n)[0] for n in s["names"] if n})
        for letters, form in {company(n) for n in (*s["names"], *s["also"]) if n}:
            if len(letters) >= (3 if letters.isascii() else 2):
                names[letters].setdefault(s["id"], (s, set()))[1].add(form)

    # An advertiser may have many accounts. Two with the same name and no legal form may be two people.
    groups = defaultdict(list)
    for a in advertisers:
        if (any(company(n)[0] in names for n in (a["name"], a["legal"]) if n)
                or a["shown_on"].get("play") and a["ads"] / a["all_ads"] >= MIN_SHARE):
            letters, form = company(a["legal"] or a["name"])
            groups[(letters, a["country"]) if form else a["id"]].append(a)
    found, countries = [], defaultdict(set)
    for accounts in groups.values():
        a = joined(accounts, day)
        own = {c for c in {company(n) for x in accounts for n in (x["name"], x["legal"]) if n} if c[0] in names}
        found.append((a, accounts, own))
        if a["country"] and (a["ads"] >= SOME_ADS or _play(a)):
            for letters, _ in own:
                countries[letters].add(a["country"])

    out = defaultdict(lambda: ([], set()))
    for a, accounts, own in found:
        ours = {i for letters, form in own for i, (s, forms) in names[letters].items()
                if _is_studio(a, form, s, forms, countries[letters], called[letters, s["platform"]])}
        if ours or _advertises_apps(a):
            letters, form = company(a["legal"] or a["name"])
            all_accounts, all_ours = out[(letters, a["country"]) if form or ours else a["id"]]
            all_accounts += accounts
            all_ours |= ours
    return [(joined(accounts, day), ours) for accounts, ours in out.values()]


def joined(accounts: list[dict], day: str) -> dict:
    """The accounts of one company (records of `scan`) as one record. Its id is the smallest one, so that it stays the same
    from week to week; `accounts` has them all, the busiest first. An ad of another account names it in `by`."""
    main = min(a["id"] for a in accounts)
    accounts = sorted(accounts, key=lambda a: (-a["running"], -a["ads"], a["id"]))
    add = lambda key: dict(sum((Counter(a[key]) for a in accounts), Counter()).most_common())  # noqa: E731
    highs = [a["views"][1] for a in accounts]
    ads = [ad if a["id"] == main else {**ad, "by": a["id"]} for a in accounts for ad in a["top"]]
    return {**accounts[0], "id": main, **{k: sum(a[k] for a in accounts) for k in ("all_ads", "ads", "running", "month", "new", "before")},
            "views": [sum(a["views"][0] for a in accounts), None if None in highs else sum(highs)],
            "first": min(a["first"] for a in accounts), "last": max(a["last"] for a in accounts),
            "formats": dict(sum((Counter(a["formats"]) for a in accounts if a["running"] or not accounts[0]["running"]), Counter()).most_common()),
            **{k: add(k) for k in ("shown_on", "countries")}, "months": dict(sorted(add("months").items())),
            "top": best(ads, _days(date.fromisoformat(day))["week"]),
            "accounts": [{k: a[k] for k in ("id", "name", "ads", "running")} for a in accounts]}
