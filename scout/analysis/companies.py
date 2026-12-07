"""Company names as stores and ad libraries write them: which two are the same company?"""
from __future__ import annotations

import re
import unicodedata
from functools import lru_cache

_LETTERS = str.maketrans({"ı": "i", "ø": "o", "ł": "l", "đ": "d", "ð": "d", "æ": "ae", "œ": "oe", "&": " and ",
                          "'": "", "’": "", "`": "", "´": ""})
# Legal forms written out, and forms in other scripts, as the short word of _FORMS.
_LONG_FORMS = [(re.compile(rf"\b(?:{a})\b" if a[0] not in "股株" else a), f" {b} ") for a, b in (
    (r"sp(?:olka)? z ?o ?o|spolka z ograniczona odpowiedzialnoscia|sp zoo", "spzoo"), ("spolka akcyjna", "sa"),
    ("anonim sirketi|anonim sti", "as"), ("limited sirketi|limited sti|ltd sti", "ltd"), ("limited liability company", "llc"),
    ("joint stock company", "jsc"), ("gesellschaft mit beschrankter haftung", "gmbh"), ("sociedad limitada", "sl"),
    ("sociedad anonima|societe anonyme", "sa"), ("societe par actions simplifiee", "sas"),
    ("societa a responsabilita limitata", "srl"), ("srl semplificata", "srls"), ("s ro", "sro"), ("sdn bhd", "sdnbhd"),
    ("korlatolt felelossegu tarsasag", "kft"), ("sa de cv|s de rl de cv|sapi de cv", "sadecv"),
    (r"cong ty (?:tnhh|trach nhiem huu han)(?: mot thanh vien| mtv)?", "tnhh"), ("cong ty co phan", "ctcp"), (r"ug haftungsbeschr\w*", "ug"),
    ("股份有限公司|有限责任公司|有限公司", "ltd"), ("株式会社|주식회사|\\(주\\)", "kk"))]
_FORMS = {w: form for form, words in {
    "ltd": "ltd limited ltda limitada tnhh", "inc": "inc incorporated", "llc": "llc", "llp": "llp", "lp": "lp", "corp": "corp corporation",
    "co": "co company", "plc": "plc", "pte": "pte", "pvt": "pvt private", "pty": "pty", "gmbh": "gmbh mbh", "ug": "ug", "ag": "ag",
    "gbr": "gbr", "kg": "kg kgaa", "se": "se", "oy": "oy oyj", "ab": "ab aktiebolag", "as": "as", "asa": "asa", "aps": "aps",
    "sa": "sa sac", "sas": "sas sasu", "sarl": "sarl", "srl": "srl srls", "spa": "spa", "sl": "sl slu", "bv": "bv", "nv": "nv", "kk": "kk",
    "doo": "doo", "dooel": "dooel", "sro": "sro", "kft": "kft", "zrt": "zrt nyrt", "ood": "ood eood оод еоод", "ou": "ou",
    "ooo": "ooo ооо", "too": "too тоо", "tov": "tov тов", "jsc": "jsc ojsc ctcp", "spzoo": "spzoo", "fz": "fz fze fzco fzc fzllc",
    "dmcc": "dmcc", "sia": "sia", "uab": "uab", "lda": "lda", "bvba": "bvba sprl srlbv", "ehf": "ehf", "sdnbhd": "sdnbhd",
    "sadecv": "sadecv", "pt": "pt",
}.items() for w in words.split()}
_IN_FRONT = {"kk", "uab", "sia", "sarl", "sas", "too", "тоо", "ooo", "ооо", "тов", "pt", "tnhh", "ctcp"}  # where the form may come first


@lru_cache(200_000)
def company(name: str | None) -> tuple[str, frozenset[str]]:
    """A company name as (its letters and digits without the legal form, the legal form): "SayGames Limited" and
    "Say Games LTD." are both ("saygames", {"ltd"}). A name without a legal form has an empty one."""
    text = unicodedata.normalize("NFKD", (name or "").casefold().translate(_LETTERS))
    text = unicodedata.normalize("NFC", re.sub(r"[\u0300-\u036f]", "", text)).translate(_LETTERS)
    text = re.sub(r"\.(com|net|io|org|co)\b", r" dot\1", text)  # "Fun.com" is not "Funcom"
    text = re.sub(r"\b(?:\w\.)+\w\b", lambda m: m[0].replace(".", ""), text)  # l.l.c -> llc, a.s. -> as
    text = re.sub(r"[\s.]+", " ", text)
    for pattern, short in _LONG_FORMS:
        text = pattern.sub(short, text)
    text = re.sub(r"\([^)]*\)", " ", text) if re.sub(r"\([^)]*\)|[\W_]", "", text) else text  # "Infinity Studio (PK)"
    words = re.findall(r"[^\W_]+", text)
    form = set()
    while len(words) > 1:
        for n in (3, 2, 1):  # "s a", "b v" and "l l c" are written with spaces too
            tail = words[-n:]
            if len(words) > n and "".join(tail) in _FORMS and (n == 1 or all(len(w) == 1 for w in tail)):
                form.add(_FORMS["".join(tail)])
                del words[-n:]
                break
        else:
            break
    form.discard("co")
    if len(words) > 1 and words[0] in _IN_FRONT and (not form or words[0] == "kk"):
        form.add(_FORMS[words.pop(0)])
    return "".join(words), frozenset(form)


_ENGLISH = {"kk": {"inc", "corp", "ltd"}, "ooo": {"llc", "ltd"}, "tov": {"llc", "ltd"}, "too": {"llp", "ltd"}}
HOME = {form: set(codes.split()) for form, codes in {  # where a legal form exists, for those of one or a few countries
    "pvt": "IN PK BD LK NP", "pte": "SG", "pty": "AU ZA", "gmbh": "DE AT CH LI", "ug": "DE", "oy": "FI", "ab": "SE FI", "aps": "DK",
    "kk": "JP KR", "bv": "NL", "spzoo": "PL", "sas": "FR CO", "sarl": "FR LU CH", "srl": "IT RO MD AR", "sl": "ES", "lda": "PT",
    "kft": "HU", "sro": "CZ SK", "ood": "BG", "ou": "EE", "sia": "LV", "uab": "LT", "ooo": "RU BY", "too": "KZ", "tov": "UA",
    "ehf": "IS", "sdnbhd": "MY", "fz": "AE"}.items()}


def same_form(a: frozenset[str], b: frozenset[str]) -> bool:
    """"Pte. Ltd." and "Ltd." may be one company, "SAS" and "A.S." are not. Some call themselves otherwise in English."""
    return a <= b or b <= a or any(_ENGLISH.get(x, set()) & b for x in a) or any(_ENGLISH.get(x, set()) & a for x in b)
