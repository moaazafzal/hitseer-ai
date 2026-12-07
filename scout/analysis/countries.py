"""Developer country from the public address the store shows (Play listing, App Store trader info)."""
from __future__ import annotations

import re

NAMES = {
    "afghanistan": "AF", "albania": "AL", "algeria": "DZ", "andorra": "AD", "angola": "AO", "argentina": "AR",
    "armenia": "AM", "australia": "AU", "austria": "AT", "azerbaijan": "AZ", "bahrain": "BH", "bangladesh": "BD",
    "belarus": "BY", "belgium": "BE", "bolivia": "BO", "bosnia and herzegovina": "BA", "bosnia & herzegovina": "BA", "brazil": "BR",
    "brasil": "BR", "bulgaria": "BG", "cambodia": "KH", "cameroon": "CM", "canada": "CA", "chile": "CL",
    "china": "CN", "people's republic of china": "CN", "colombia": "CO", "costa rica": "CR", "croatia": "HR",
    "cyprus": "CY", "czech republic": "CZ", "czechia": "CZ", "denmark": "DK", "dominican republic": "DO",
    "ecuador": "EC", "egypt": "EG", "el salvador": "SV", "estonia": "EE", "ethiopia": "ET", "finland": "FI",
    "france": "FR", "georgia": "GE", "germany": "DE", "deutschland": "DE", "ghana": "GH", "greece": "GR",
    "guatemala": "GT", "honduras": "HN", "hong kong": "HK", "hungary": "HU", "iceland": "IS", "india": "IN",
    "indonesia": "ID", "iran": "IR", "iraq": "IQ", "ireland": "IE", "israel": "IL", "italy": "IT", "italia": "IT",
    "jamaica": "JM", "japan": "JP", "jordan": "JO", "kazakhstan": "KZ", "kenya": "KE", "korea": "KR",
    "south korea": "KR", "republic of korea": "KR", "kosovo": "XK", "kuwait": "KW", "kyrgyzstan": "KG",
    "latvia": "LV", "lebanon": "LB", "lithuania": "LT", "luxembourg": "LU", "macau": "MO", "macao": "MO",
    "malaysia": "MY", "malta": "MT", "mauritius": "MU", "mexico": "MX", "méxico": "MX", "moldova": "MD",
    "monaco": "MC", "mongolia": "MN", "montenegro": "ME", "morocco": "MA", "myanmar": "MM", "nepal": "NP",
    "netherlands": "NL", "the netherlands": "NL", "new zealand": "NZ", "nicaragua": "NI", "nigeria": "NG",
    "north macedonia": "MK", "norway": "NO", "oman": "OM", "pakistan": "PK", "panama": "PA", "paraguay": "PY",
    "peru": "PE", "philippines": "PH", "poland": "PL", "polska": "PL", "portugal": "PT", "puerto rico": "PR",
    "qatar": "QA", "romania": "RO", "russia": "RU", "russian federation": "RU", "saudi arabia": "SA",
    "senegal": "SN", "serbia": "RS", "singapore": "SG", "slovakia": "SK", "slovenia": "SI",
    "south africa": "ZA", "spain": "ES", "españa": "ES", "sri lanka": "LK", "sweden": "SE", "switzerland": "CH",
    "taiwan": "TW", "tajikistan": "TJ", "tanzania": "TZ", "thailand": "TH", "tunisia": "TN", "turkey": "TR",
    "türkiye": "TR", "turkiye": "TR", "uganda": "UG", "ukraine": "UA", "united arab emirates": "AE", "uae": "AE",
    "united kingdom": "GB", "uk": "GB", "great britain": "GB", "england": "GB", "scotland": "GB", "wales": "GB",
    "united states": "US", "united states of america": "US", "usa": "US", "u.s.a.": "US", "uruguay": "UY",
    "uzbekistan": "UZ", "venezuela": "VE", "vietnam": "VN", "viet nam": "VN", "yemen": "YE", "zimbabwe": "ZW",
    "seychelles": "SC", "british virgin islands": "VG", "cayman islands": "KY", "gibraltar": "GI",
    "isle of man": "IM", "jersey": "JE", "guernsey": "GG", "liechtenstein": "LI", "bermuda": "BM",
}
FIRST = {"대한민국": "KR", "中国": "CN"}  # Google Play begins these addresses with the country, in its own language
US_STATE = re.compile(r",\s*(?:AL|AK|AZ|AR|CA|CO|CT|DE|FL|GA|HI|ID|IL|IN|IA|KS|KY|LA|ME|MD|MA|MI|MN|MS|MO|MT|NE|NV|NH|NJ|NM|NY|NC|ND|OH|OK|OR|PA|RI|SC|SD|TN|TX|UT|VT|VA|WA|WV|WI|WY)\s+\d{5}")


def country_from_address(address: str | None) -> str | None:
    if not address:
        return None
    for name, code in FIRST.items():
        if address.lstrip().startswith(name):
            return code
    lines = [ln.strip().strip(",. ").lower() for ln in re.split(r"[\n\r]+", address) if ln.strip()]
    for ln in reversed(lines):
        if ln in NAMES:
            return NAMES[ln]
        tail = ln.split(",")[-1].strip()
        if tail in NAMES:
            return NAMES[tail]
    low = address.lower()
    for name in sorted(NAMES, key=len, reverse=True):
        if len(name) > 3 and re.search(rf"\b{re.escape(name)}\b", low):
            return NAMES[name]
    if US_STATE.search(address):
        return "US"
    return None
