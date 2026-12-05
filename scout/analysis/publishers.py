"""Publisher detection: which publisher stands behind a studio account.

Evidence kinds and weights (noisy-OR over kinds, strongest row per kind -> score; label only when
score >= LINK_THRESHOLD):
  account_name     0.95  the store account name is the publisher's own account
  sdk              0.90  X-Ray found the publisher's SDK in the build (e.g. TinySauce -> Voodoo)
  app_ads_manager  0.85  app-ads.txt MANAGERDOMAIN/OWNERDOMAIN names the publisher domain
  privacy_domain   0.80  privacy policy hosted on the publisher's domain
  email_domain     0.75  support e-mail on the publisher's domain
  website_domain   0.70  developer website on the publisher's domain
  transfer         0.60  apps moved between this account and the publisher's account
  app_ads_overlap  0.30-0.60  app-ads.txt shares rare DIRECT ad accounts with the publisher's own file
  ad_account       0.50  X-Ray: same AdMob publisher id / AppLovin SDK key as a publisher-linked build
  manual           1.00  set by hand in the UI
"If we cannot prove it, we do not label it": every link keeps its evidence rows, shown on the page.
"""
from __future__ import annotations

import logging
from collections import Counter, defaultdict

from .. import db
from ..sources.appads import domain_of, root_domain

log = logging.getLogger("scout.publishers")
LINK_THRESHOLD = 0.7

# Seed list: hybrid/hyper-casual publishers known to ship through partner studios. Domains and SDK names
# are public facts (their websites, SDK docs). Extend in the UI (Publishers -> Add).
SEED = [
    ("voodoo", "Voodoo", ["voodoo.io"], ["Voodoo TinySauce", "TinySauce"], ["VOODOO"]),
    ("homa", "Homa", ["homagames.com", "homa.io"], ["Homa Belly"], ["Homa", "Homa Games"]),
    ("saygames", "SayGames", ["saygames.io", "saygames.by"], ["SayKit"], ["SayGames Ltd", "SayGames LTD"]),
    ("crazylabs", "CrazyLabs", ["crazylabs.com", "tabtale.com"], ["Crazy Labs CLIK"], ["CrazyLabs LTD", "Crazy Labs"]),
    ("supersonic", "Supersonic (Unity)", ["supersonic.com"], ["Supersonic"], ["Supersonic Studios LTD"]),
    ("lion", "Lion Studios", ["lionstudios.cc", "lionstudios.com"], ["Lion Studios SDK"], ["Lion Studios", "Lion Studios Plus"]),
    ("rollic", "Rollic", ["rollicgames.com"], ["Rollic"], ["Rollic Games"]),
    ("azur", "Azur Games", ["azurgames.com"], ["Azur"], ["Azur Interactive Games Limited", "AZUR GAMES"]),
    ("kwalee", "Kwalee", ["kwalee.com"], ["Kwalee"], ["Kwalee Ltd"]),
    ("tapnation", "TapNation", ["tap-nation.io", "tapnation.io"], ["TapNation"], ["TapNation"]),
    ("moonee", "Moonee", ["moonee.io"], [], ["Moonee Publishing Ltd"]),
    ("ketchapp", "Ketchapp", ["ketchappgames.com", "ketchapp.com"], [], ["Ketchapp"]),
    ("goodjob", "Good Job Games", ["goodjobgames.com"], [], ["Good Job Games"]),
    ("amanotes", "Amanotes", ["amanotes.com"], [], ["Amanotes Pte. Ltd."]),
    ("habby", "Habby", ["habby.com", "habby.mobi"], [], ["Habby"]),
    ("mondaygames", "Mondaygames", ["mondaygames.com"], [], ["Mondaygames"]),
    ("magicgames", "Magic Games / Mobidictum", ["magicgames.com.tr"], [], []),
    ("ruby", "Ruby Games", ["rubygamestudio.com"], [], ["Ruby Games AS"]),
    ("century", "Century Games", ["centurygames.com", "centurygame.com"], [], ["Century Games Pte. Ltd."]),
    ("playrix", "Playrix", ["playrix.com"], [], ["Playrix"]),
    ("dreamgames", "Dream Games", ["dreamgames.com"], [], ["Dream Games, Ltd."]),
    ("peak", "Peak (Zynga)", ["peak.com", "peakgames.net"], [], ["Peak"]),
    ("loop", "Loop Games", ["loopgames.com"], [], ["Loop Games A.S."]),
    ("burny", "Burny Games", ["burnygames.com"], [], ["Burny Games"]),
    ("easybrain", "Easybrain", ["easybrain.com"], [], ["Easybrain"]),
    ("unico", "Unico Studio", ["unicostudio.com"], [], ["Unico Studio"]),
    ("fomo", "FOMO Games", ["fomogames.com"], [], ["FOMO GAMES"]),
    ("ilyon", "Ilyon", ["ilyon.net"], [], ["Ilyon Dynamics Ltd."]),
    ("tripledot", "Tripledot", ["tripledotstudios.com"], [], ["Tripledot Studios Limited"]),
    ("gamegears", "Gamegears", ["gamegears.com"], [], []),
]

WEIGHTS = {"account_name": 0.95, "sdk": 0.90, "app_ads_manager": 0.85, "privacy_domain": 0.80, "email_domain": 0.75,
           "website_domain": 0.70, "transfer": 0.60, "ad_account": 0.50, "manual": 1.0}
GENERIC_HOSTS = {"google.com", "sites.google.com", "github.io", "blogspot.com", "wixsite.com", "wordpress.com",
                 "notion.site", "termsfeed.com", "privacypolicies.com", "freeprivacypolicy.com", "app-privacy-policy.com",
                 "firebaseapp.com", "web.app", "gmail.com", "outlook.com", "hotmail.com", "yahoo.com", "icloud.com",
                 "facebook.com", "unity3d.com", "unity.com", "apple.com", "privacypolicygenerator.info", "iubenda.com",
                 "flycricket.io", "weebly.com", "carrd.co", "linktr.ee", "itch.io", "netlify.app", "vercel.app"}


def seed(c) -> None:
    for slug, name, domains, sdks, accounts in SEED:
        c.execute(
            """INSERT INTO publishers(slug, name, domains, sdk_markers, account_names, starred)
               VALUES (%s,%s,%s,%s,%s,true) ON CONFLICT (slug) DO UPDATE SET
               domains = coalesce((SELECT array_agg(DISTINCT d) FROM unnest(publishers.domains || EXCLUDED.domains) d), '{}'),
               sdk_markers = coalesce((SELECT array_agg(DISTINCT d) FROM unnest(publishers.sdk_markers || EXCLUDED.sdk_markers) d), '{}'),
               account_names = coalesce((SELECT array_agg(DISTINCT d) FROM unnest(publishers.account_names || EXCLUDED.account_names) d), '{}')""",
            (slug, name, domains, sdks, accounts),
        )


def _evidence(c, publisher_id: int, developer_id: int | None, app_id: int | None, kind: str, detail: dict, weight: float | None = None) -> None:
    c.execute(
        """INSERT INTO publisher_evidence(publisher_id, developer_id, app_id, kind, detail, weight)
           VALUES (%s,%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING""",
        (publisher_id, developer_id, app_id, kind, db.j(detail), weight if weight is not None else WEIGHTS[kind]),
    )


def _domain_index(pubs: list[dict]) -> dict[str, dict]:
    idx = {}
    for p in pubs:
        for d in p["domains"] or []:
            idx[root_domain(d.lower())] = p
    return idx


def detect_store_evidence() -> int:
    """Account names, privacy/e-mail/website domains. Cheap: runs over all developers."""
    n = 0
    with db.conn() as c:
        pubs = c.execute("SELECT * FROM publishers").fetchall()
        by_domain = _domain_index(pubs)
        by_account = {a.lower(): p for p in pubs for a in (p["account_names"] or [])}
        devs = c.execute("SELECT id, name, website, email, privacy_url FROM developers").fetchall()
        for d in devs:
            p = by_account.get((d["name"] or "").lower())
            if p:
                _evidence(c, p["id"], d["id"], None, "account_name", {"name": d["name"]})
                n += 1
            for kind, value in (("privacy_domain", d["privacy_url"]), ("website_domain", d["website"]),
                                ("email_domain", (d["email"] or "").split("@")[-1] if d["email"] else None)):
                host = domain_of(value) if value and kind != "email_domain" else (value or "").lower() or None
                rd = root_domain(host)
                if rd and rd not in GENERIC_HOSTS and rd in by_domain:
                    _evidence(c, by_domain[rd]["id"], d["id"], None, kind, {"value": value})
                    n += 1
    return n


def detect_app_ads_evidence() -> int:
    """MANAGERDOMAIN/OWNERDOMAIN variables + rare shared DIRECT accounts with publisher app-ads.txt files."""
    n = 0
    with db.conn() as c:
        pubs = c.execute("SELECT * FROM publishers").fetchall()
        by_domain = _domain_index(pubs)
        files = {r["domain"]: r for r in c.execute("SELECT * FROM app_ads_txt WHERE error IS NULL").fetchall()}
        # how many files carry each DIRECT line -> rarity
        freq: Counter = Counter()
        for f in files.values():
            for ln in {(x["system"], x["account"]) for x in f["lines"] if x["rel"] == "DIRECT"}:
                freq[ln] += 1
        pub_lines: dict[int, set] = defaultdict(set)
        for p in pubs:
            for d in p["domains"] or []:
                f = files.get(d)
                if f:
                    pub_lines[p["id"]] |= {(x["system"], x["account"]) for x in f["lines"] if x["rel"] == "DIRECT"}
        devs = c.execute("SELECT id, website FROM developers WHERE website IS NOT NULL").fetchall()
        for d in devs:
            host = domain_of(d["website"])
            f = files.get(host) or files.get(root_domain(host) or "")
            if not f:
                continue
            for var in ("MANAGERDOMAIN", "OWNERDOMAIN"):
                for val in (f["variables"] or {}).get(var, []):
                    p = by_domain.get(root_domain(val.split(",")[0].strip()))
                    if p and root_domain(host) not in (p["domains"] or []):
                        _evidence(c, p["id"], d["id"], None, "app_ads_manager", {"domain": f["domain"], var: val})
                        n += 1
            mine = {(x["system"], x["account"]) for x in f["lines"] if x["rel"] == "DIRECT"}
            for pid, theirs in pub_lines.items():
                rare = sorted(ln for ln in mine & theirs if freq[ln] <= 25)  # sorted: the detail must repeat run to run
                if len(rare) >= 2:
                    w = min(0.6, 0.3 + 0.05 * len(rare))
                    _evidence(c, pid, d["id"], None, "app_ads_overlap",
                              {"domain": f["domain"], "shared": [f"{a}, {b}" for a, b in rare[:10]]}, w)
                    n += 1
    return n


def detect_sdk_evidence() -> int:
    n = 0
    with db.conn() as c:
        pubs = c.execute("SELECT * FROM publishers WHERE cardinality(sdk_markers) > 0").fetchall()
        for p in pubs:
            rows = c.execute(
                """SELECT DISTINCT r.app_id, a.developer_id, s.sdk FROM xray_sdks s JOIN xray_reports r ON r.id=s.report_id
                   JOIN apps a ON a.id=r.app_id WHERE s.sdk = ANY(%s)""",
                (p["sdk_markers"],),
            ).fetchall()
            for r in rows:
                _evidence(c, p["id"], r["developer_id"], r["app_id"], "sdk", {"sdk": r["sdk"]})
                n += 1
        # shared ad accounts (AdMob publisher id / AppLovin key) with builds already linked to a publisher
        keyed = c.execute(
            """SELECT r.app_id, a.developer_id, d.publisher_id, r.keys FROM xray_reports r JOIN apps a ON a.id=r.app_id
               JOIN developers d ON d.id=a.developer_id WHERE r.status='done' AND r.keys <> '{}'::jsonb""").fetchall()
        owners: dict[tuple, set] = defaultdict(set)
        for r in keyed:
            for k in ("admob_publisher", "applovin_sdk_key", "facebook_app_id"):
                v = (r["keys"] or {}).get(k)
                if v and r["publisher_id"]:
                    owners[(k, v)].add(r["publisher_id"])
        for r in keyed:
            for k in ("admob_publisher", "applovin_sdk_key"):
                v = (r["keys"] or {}).get(k)
                for pid in owners.get((k, v), set()):
                    if pid and r["developer_id"]:
                        _evidence(c, pid, r["developer_id"], r["app_id"], "ad_account", {k: v})
                        n += 1
    return n


def detect_transfer_evidence() -> int:
    n = 0
    with db.conn() as c:
        rows = c.execute(
            """SELECT e.app_id, (e.old->>'id')::bigint AS old_dev, (e.new->>'id')::bigint AS new_dev
               FROM app_events e WHERE e.kind='developer_change'""").fetchall()
        for r in rows:
            for a, b in ((r["old_dev"], r["new_dev"]), (r["new_dev"], r["old_dev"])):
                pub = c.execute("SELECT publisher_id FROM developers WHERE id=%s AND publisher_id IS NOT NULL", (a,)).fetchone()
                if pub and b:
                    _evidence(c, pub["publisher_id"], b, r["app_id"], "transfer", {"from_dev": r["old_dev"], "to_dev": r["new_dev"]})
                    n += 1
    return n


def resolve() -> int:
    """Turn evidence into developers.publisher_id where the combined score clears the threshold."""
    changed = 0
    with db.tx() as c:
        # Noisy-OR over evidence kinds, strongest row per kind: the same fact seen twice (a website that moved,
        # two app-ads.txt snapshots) is still one piece of evidence.
        rows = c.execute(
            """SELECT developer_id, publisher_id, 1 - exp(sum(ln(1 - least(w, 0.999)))) AS score
               FROM (SELECT developer_id, publisher_id, kind, max(weight) AS w FROM publisher_evidence
                     WHERE developer_id IS NOT NULL GROUP BY 1, 2, 3) k
               GROUP BY 1, 2""").fetchall()
        best: dict[int, tuple[int, float]] = {}
        for r in rows:
            # Rounded: in floating point 1 - exp(ln(0.3)) is 0.6999…, which dropped website-only links (0.70 = threshold).
            score = round(float(r["score"]), 6)
            if r["developer_id"] not in best or score > best[r["developer_id"]][1]:
                best[r["developer_id"]] = (r["publisher_id"], score)
        for dev_id, (pub_id, score) in best.items():
            if score >= LINK_THRESHOLD:
                changed += c.execute(
                    """UPDATE developers SET publisher_id=%s, publisher_score=%s
                       WHERE id=%s AND (publisher_id IS DISTINCT FROM %s OR publisher_score IS DISTINCT FROM %s::real)
                         AND coalesce(extra->>'publisher_manual','') = ''""",
                    (pub_id, round(score, 3), dev_id, pub_id, round(score, 3))).rowcount
            else:
                c.execute("UPDATE developers SET publisher_score=%s WHERE id=%s AND publisher_id IS NULL", (round(score, 3), dev_id))
    return changed


def run_all() -> dict:
    stats = {"store": detect_store_evidence(), "app_ads": detect_app_ads_evidence(), "sdk": detect_sdk_evidence()}
    stats["linked_first_pass"] = resolve()
    stats["transfer"] = detect_transfer_evidence()
    stats["linked"] = resolve()
    return stats
