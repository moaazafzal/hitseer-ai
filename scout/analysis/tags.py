"""Rule-based mechanic / theme / business tags.

Rules read the title, subtitle/summary, the store's own tags (Play category chips, Steam genres) and the
genre. The description is used only for patterns marked desc=True (specific multi-word phrases) or for a tag's
stricter desc_pattern, because long descriptions mention everything. AI tags (source='ai') come from analysis via Claude and are stored
next to these; both are visible with their source in the UI.
"""
from __future__ import annotations

import re
from dataclasses import dataclass


@dataclass(frozen=True)
class Tag:
    slug: str
    name: str
    kind: str
    pattern: str
    desc: bool = False
    desc_pattern: str | None = None  # stricter pattern for the description (implies desc=True)


_FOUR_X = (r"\b4x[\s-]+(strateg\w*|style|games?|gameplay|survival|battles?|mechanics|mmo\w*|tabletop|war|empire|elements|experience)\b"
           r"|\b(classic|true|mini|streamlined|complete|epic|naval|hardcore|deep|full)[\s'\u2018\u2019]+4x\b|\b4x \(e?x?plore|\b4x and mmo")
_CONQUER = (r"\bconquer (the |new |enemy |rival |other |your )?(world|worlds|kingdoms?|lands?|empires?|enemies|territor(y|ies)|"
            r"castles?|cities|planets?|galaxy|galaxies|continents?|realms?)\b")

TAGS: list[Tag] = [
    # ---- mechanics: puzzle / hybrid-casual
    Tag("sorting", "Sorting", "mechanic", r"\bsort(ing|er)?\b", True),
    Tag("water_sort", "Water / Liquid Sort", "mechanic", r"water sort|liquid sort|colou?r water|pour", False),
    Tag("ball_sort", "Ball Sort", "mechanic", r"ball sort", True),
    Tag("merge", "Merge", "mechanic", r"\bmerg(e|es|ing)\b", True),
    Tag("match3", "Match 3", "mechanic", r"match[ -]?3\b|match three|match-3", True),
    Tag("tile_match", "Tile / Triple Match", "mechanic", r"tile (match|master|connect)|triple match|match 3d|3 tiles|tile[- ]matching", True),
    Tag("screw_bolt", "Screw / Bolt / Pin", "mechanic", r"\bscrews?\b|\bbolts?\b|\bnuts?\b|unscrew|pull (the )?pins?", True),
    Tag("bus_jam", "Bus / Car Jam", "mechanic", r"\bbus\b|car (jam|out|escape|parking jam)|traffic (jam|escape)|parking jam|jam escape", False),
    Tag("parking", "Parking", "mechanic", r"parking", False),
    Tag("yarn", "Yarn / Wool", "mechanic", r"\byarn|\bwool|\bknit", True),
    Tag("block_puzzle", "Block Puzzle", "mechanic", r"block (puzzle|blast|jam|out|crush)|blocks? puzzle|\bblocks?\b.*\bjam\b", True),
    Tag("arrow", "Arrows", "mechanic", r"\barrows?\b", False),
    Tag("hexa", "Hexa", "mechanic", r"\bhexa|hexagon", True),
    Tag("stacking", "Stacking", "mechanic", r"\bstack(ing|s)?\b", False),
    Tag("rope", "Rope / Untangle", "mechanic", r"untangle|\bropes?\b|\bknots?\b", True),
    Tag("sand", "Sand", "mechanic", r"\bsand\b", False),
    Tag("color_match", "Color Matching", "mechanic", r"colou?r (match|sort|fill|jam|block|flow|connect)|colou?r[- ]matching", True),
    Tag("coloring", "Coloring / Paint", "mechanic", r"colou?ring|paint by numbers?|colou?r by numbers?|pixel art", True),
    Tag("jigsaw", "Jigsaw", "mechanic", r"jigsaw", True),
    Tag("organize", "Tidy / Organize", "mechanic", r"\btidy|organi[sz]e|declutter|clean(ing)? up|\bcleaning\b", False),
    Tag("hole", "Hole / Swallow", "mechanic", r"\bhole\b|swallow|black hole", False),
    Tag("sudoku_logic", "Sudoku / Logic Grid", "mechanic", r"sudoku|nonogram|kakuro|killer sudoku|minesweeper", True),
    Tag("number_puzzle", "Number Puzzle", "mechanic", r"\b2048\b|number (puzzle|match)|make ten|math (puzzle|game)|\bsum\b", True),
    Tag("word", "Word", "mechanic", r"\bwords?\b|crossword|wordle|anagram|spelling", False),
    Tag("trivia", "Trivia / Quiz", "mechanic", r"trivia|\bquiz", False),
    Tag("solitaire", "Solitaire", "mechanic", r"solitaire|klondike|freecell|pyramid solitaire", True),
    Tag("mahjong", "Mahjong", "mechanic", r"mahjong", True),
    Tag("bubble_shooter", "Bubble Shooter", "mechanic", r"bubble (shooter|pop|blast|shoot)", True),
    Tag("pinball", "Pinball", "mechanic", r"pinball", True),
    Tag("coin_pusher", "Coin Pusher", "mechanic", r"coin (pusher|dozer)", True),
    Tag("physics_puzzle", "Physics / Draw Puzzle", "mechanic", r"draw (to|the|a) |physics puzzle|draw (lines?|puzzle)|brain (out|test)", True),
    # "tricky" only as the first title word or before a puzzle word: Subway Surfers has a character called Tricky.
    Tag("brain_teaser", "Brain Teaser", "mechanic",
        r"\bbrain\b|riddle|\biq\b|^tricky\b|tricky (puzzles?|riddles?|questions?|levels?|tests?|brain)|logic puzzle", False),
    Tag("hidden_object", "Hidden Object / Find", "mechanic", r"hidden object|find (the )?(differences?|hidden|it)|spot the difference", True),
    Tag("escape_room", "Escape Room", "mechanic", r"escape room|room escape", True),
    Tag("puzzle", "Puzzle (general)", "mechanic", r"\bpuzzles?\b", False),
    Tag("asmr", "ASMR / Satisfying", "mechanic", r"\basmr\b|satisfying|relaxing|oddly", False),
    Tag("makeover", "Makeover / Dress Up", "mechanic", r"makeover|dress[- ]?up|fashion|make-?up|stylist|outfit|salon", False),
    Tag("decorate", "Decorate / Design", "mechanic", r"decorat|home design|interior design|renovat|room design", False),
    Tag("story_choices", "Story / Choices", "mechanic", r"interactive stor|\bchoices\b|choose your story|visual novel", False),
    Tag("rhythm", "Rhythm / Music", "mechanic", r"rhythm|piano tiles|magic tiles|beat (saber|hop)|music game|tiles hop", False),
    # ---- mechanics: casual action / sim
    Tag("runner", "Runner", "mechanic", r"runner|\brun\b|\brush\b|dash", False),
    Tag("io", ".io", "mechanic", r"\.io\b", False),
    Tag("clicker", "Clicker / Tapper", "mechanic", r"clicker|tapper|tap tap", True),
    Tag("idle", "Idle", "mechanic", r"\bidle\b|incremental|afk\b", True),
    Tag("tycoon", "Tycoon / Manager", "mechanic", r"tycoon|\bmanager\b|business sim|empire", False),
    Tag("cooking", "Cooking / Restaurant", "mechanic", r"cook(ing)?\b|restaurant|chef|\bcafe\b|bakery|kitchen|food truck|burger", False),
    Tag("shop_sim", "Shop / Job Simulator", "mechanic", r"supermarket|store simulator|shop simulator|cashier|job simulator|hotel|\bmall\b", False),
    Tag("farming", "Farming", "mechanic", r"\bfarm(ing|er)?\b|harvest|ranch", False),
    Tag("city_building", "City / Base Building", "mechanic", r"city build|build (a |your )?(city|town|village|kingdom|base)|town build|colony", True),
    Tag("tower_defense", "Tower Defense", "mechanic", r"tower defen[cs]e|\btd\b", True),
    Tag("defense", "Defense / Siege", "mechanic", r"defen[cs]e|siege|protect the", False),
    Tag("survivor", "Survivor-like / Horde", "mechanic", r"survivors?\b|bullet heaven|\bhordes?\b|swarm", True),
    Tag("roguelike", "Roguelike", "mechanic", r"rogue[- ]?(like|lite)", True),
    Tag("auto_battler", "Auto Battler", "mechanic", r"auto[- ]?battler|auto chess|autobattler", True),
    Tag("card_battler", "Card / Deckbuilder", "mechanic", r"deck[- ]?build|card battle|\bccg\b|\btcg\b|collectible card", True),
    Tag("rpg", "RPG", "mechanic", r"\brpg\b|role[- ]playing|\bheroes\b|dungeon", True),
    Tag("gacha", "Gacha / Hero Collector", "mechanic", r"gacha|summon (heroes|units)|collect heroes|hero collector", True),
    # "conquer" alone matched "conquer jelly" (Candy Crush) and racing / sports blurbs; "4x" alone matched multipliers
    # ("4x points", "4x speed"). Titles and short texts may say "Conquest"; descriptions need a war / 4X phrase.
    Tag("strategy_4x", "Strategy / 4X", "mechanic",
        rf"{_FOUR_X}|conquest|conqueror|{_CONQUER}|alliance war|clash of|war strategy|empire builder|grand strategy|real[- ]time strategy",
        True, rf"{_FOUR_X}|{_CONQUER}|alliance war|war strategy|empire builder|grand strategy"),
    Tag("battle_royale", "Battle Royale", "mechanic", r"battle royale", True),
    Tag("shooter", "Shooter", "mechanic", r"shoot(er|ing)?\b|sniper|\bguns?\b|\bfps\b", False),
    Tag("fighting", "Fighting / Brawler", "mechanic", r"fighting|brawl|stickman fight|\bkombat\b", False),
    Tag("racing", "Racing / Driving", "mechanic", r"racing|\brace\b|drift|kart|driving|\bcar\b", False),
    Tag("sports", "Sports", "mechanic", r"soccer|football|basketball|golf|tennis|baseball|cricket|bowling|billiards|\bpool\b|hockey|volleyball", False),
    Tag("fishing", "Fishing", "mechanic", r"fishing|\bfish\b", False),
    Tag("hunting", "Hunting", "mechanic", r"hunting|\bhunter\b|safari", False),
    Tag("survival_craft", "Survival / Craft", "mechanic", r"survival|crafting|\bcraft\b", True),
    Tag("sandbox", "Sandbox / Open World", "mechanic", r"sandbox|open world|simulator", False),
    Tag("casino", "Casino / Slots", "mechanic", r"\bslots?\b|casino|poker|blackjack|bingo|vegas|roulette", False),
    Tag("board", "Board / Classic", "mechanic", r"\bludo\b|chess|checkers|domino|backgammon|board game|carrom|\buno\b", False),
    Tag("pet", "Pet Care", "mechanic", r"virtual pet|pet care|my talking|pet (sim|game|shop)", True),
    Tag("balancing", "Balancing / Physics", "mechanic", r"balanc|physics", False),
    # ---- themes
    Tag("theme_animals", "Animals", "theme", r"\bcats?\b|\bdogs?\b|kitty|kitten|puppy|animal|\bpets?\b|bunny|penguin|panda", False),
    Tag("theme_zombie", "Zombies", "theme", r"zombie|undead", False),
    Tag("theme_space", "Space / Sci-fi", "theme", r"\bspace\b|galaxy|alien|planet|robot|\bmech\b", False),
    Tag("theme_fantasy", "Fantasy", "theme", r"dragon|wizard|magic|fantasy|kingdom|legend", False),
    Tag("theme_food", "Food", "theme", r"\bfood\b|fruit|candy|cake|sushi|donut|cookie|juice", False),
    Tag("theme_military", "Military", "theme", r"\barmy\b|\btanks?\b|soldier|military|warship", False),
    Tag("theme_medieval", "Medieval", "theme", r"castle|knight|medieval|viking", False),
    Tag("theme_pirate", "Pirates", "theme", r"pirate", False),
    Tag("theme_horror", "Horror", "theme", r"horror|scary|creepy|haunted", False),
    Tag("theme_anime", "Anime", "theme", r"\banime\b|waifu", False),
    Tag("theme_seasonal", "Seasonal", "theme", r"christmas|halloween|santa|xmas|easter", False),
    Tag("theme_cozy", "Cozy", "theme", r"\bcozy\b|\bcosy\b|\bcute\b|kawaii", False),
    # ---- business models (heuristics over flags + mechanics; labelled heuristic in the UI)
    Tag("hybrid_casual", "Hybrid-Casual (heuristic)", "business", r"(?!x)x"),
    Tag("hyper_casual", "Hyper-Casual (heuristic)", "business", r"(?!x)x"),
    Tag("midcore", "Midcore (heuristic)", "business", r"(?!x)x"),
]
TAG_BY_SLUG = {t.slug: t for t in TAGS}
_COMPILED = [(t, re.compile(t.pattern, re.I),
              re.compile(t.desc_pattern, re.I) if t.desc_pattern else (re.compile(t.pattern, re.I) if t.desc else None))
             for t in TAGS if t.kind != "business"]
CASUAL = {"organize", "hole", "sorting", "water_sort", "ball_sort", "merge", "match3", "tile_match", "screw_bolt", "bus_jam", "parking", "yarn",
          "block_puzzle", "arrow", "hexa", "stacking", "rope", "sand", "color_match", "coloring", "number_puzzle", "puzzle",
          "runner", "io", "clicker", "idle", "asmr", "physics_puzzle", "brain_teaser", "makeover", "cooking",
          "shop_sim", "bubble_shooter", "pinball", "coin_pusher", "balancing", "word", "jigsaw"}
MIDCORE = {"rpg", "gacha", "strategy_4x", "card_battler", "auto_battler", "battle_royale", "survival_craft", "roguelike"}


def tags_for(app: dict) -> list[tuple[str, str]]:
    strong = " | ".join(
        str(x) for x in [app.get("title"), app.get("summary"), app.get("genre"), *(app.get("genres") or []),
                         *(app.get("store_tags") or [])] if x
    )
    desc = (app.get("description") or "")[:1500]
    found: set[str] = set()
    for tag, rx, desc_rx in _COMPILED:
        if rx.search(strong) or (desc_rx is not None and desc_rx.search(desc)):
            found.add(tag.slug)
    if found & {"water_sort", "ball_sort"}:
        found.add("sorting")
    mech = {t for t in found if TAG_BY_SLUG[t].kind == "mechanic"}
    if app.get("is_game") is not False:
        if mech & MIDCORE:
            found.add("midcore")
        elif mech & CASUAL:
            if app.get("has_ads") and app.get("has_iap"):
                found.add("hybrid_casual")
            elif app.get("has_ads") and app.get("has_iap") is False:
                found.add("hyper_casual")
    return [(t, "rule") for t in sorted(found)]


def mechanic_tags(tags: list[str]) -> list[str]:
    return [t for t in tags if t in TAG_BY_SLUG and TAG_BY_SLUG[t].kind == "mechanic" and t != "puzzle"]


def seed(c) -> None:
    for t in TAGS:
        c.execute(
            """INSERT INTO tags(slug, name, kind, patterns) VALUES (%s,%s,%s,%s)
               ON CONFLICT (slug) DO UPDATE SET name=EXCLUDED.name, kind=EXCLUDED.kind, patterns=EXCLUDED.patterns""",
            (t.slug, t.name, t.kind, [t.pattern] + ([t.desc_pattern] if t.desc_pattern else [])),
        )


# Effective tags of one app (param: app id): every source except tags a user removed by hand.
TAGS_EXPR = """coalesce((SELECT array_agg(DISTINCT s.tag ORDER BY s.tag) FROM app_tag_sources s
                WHERE s.app_id = %s AND s.source <> 'manual_remove'
                  AND NOT EXISTS (SELECT 1 FROM app_tag_sources x WHERE x.app_id = s.app_id AND x.tag = s.tag
                                  AND x.source = 'manual_remove')), '{}')"""
