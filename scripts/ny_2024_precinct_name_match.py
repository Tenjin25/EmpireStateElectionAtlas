"""Conservative 2024 result-name to current NY election-district matching."""

import re
from collections import defaultdict


def key(value):
    return re.sub(r"[^A-Z0-9]+", " ", value.upper()).strip()


ONONDAGA_PREFIXES = {
    # Election_District prefix -> Municipality in the NY GIS election district layer.
    "CAM": "CAMILLUS", "CIC": "CICERO", "CLA": "CLAY", "DEW": "DEWITT",
    "ELB": "ELBRIDGE", "FAB": "FABIUS", "GED": "GEDDES", "LAF": "LAFAYETTE",
    "LYS": "LYSANDER", "MAN": "MANLIUS", "MAR": "MARCELLUS", "ONO": "ONONDAGA",
    "OTI": "OTISCO", "POM": "POMPEY", "SAL": "SALINA", "SKA": "SKANEATELES",
    "SPA": "SPAFFORD", "SYR": "SYRACUSE", "TUL": "TULLY", "VAN": "VAN BUREN",
}

ERIE_PREFIXES = {
    # 2024 canvass prefix -> NY GIS ED label base. Ward and ED numbers follow.
    "ALDN": "ALDEN", "AMHS": "AMHERST", "AURA": "AURORA", "BOST": "BOSTON",
    "BRNT": "BRANT", "CKTW": "CHEEKTOWAGA", "CLAR": "CLARENCE",
    "CLDN": "COLDEN", "COLL": "COLLINS", "CONC": "CONCORD",
    "DEL": "BUFFALO DEL", "ELL": "BUFFALO ELL", "FIL": "BUFFALO FIL",
    "LOV": "BUFFALO LOV", "MAS": "BUFFALO MAS", "NIA": "BUFFALO NIA",
    "NOR": "BUFFALO NOR", "SOU": "BUFFALO SOU", "UNI": "BUFFALO UNI",
    "CTON": "TONAWANDA CITY", "EDEN": "EDEN", "ELMA": "ELMA",
    "EVNS": "EVANS", "GRIS": "GRAND ISLAND", "HAMB": "HAMBURG",
    "HOLL": "HOLLAND", "LACK": "LACKAWANNA", "LANC": "LANCASTER",
    "MARL": "MARILLA", "NCOL": "NORTH COLLINS", "NEWS": "NEWSTEAD",
    "ORPK": "ORCHARD PARK", "SARD": "SARDINIA", "TTON": "TONAWANDA TOWN",
    "WALS": "WALES", "WSEN": "WEST SENECA",
}


def signature(value, county=None):
    """Ignore formatting and explicit ED/ward labels, retaining their numbers."""
    if county == "DUTCHESS":
        value = re.sub(r"\bW\s*(\d+)\b", r"WARD \1", value, flags=re.IGNORECASE)
        value = re.sub(r"\bED\s*(\d+)\b", r"ED \1", value, flags=re.IGNORECASE)
    words = key(value).split()
    if county == "DUTCHESS" and words:
        if words[0] == "C":
            words[0] = "CITY"
        elif words[0] == "T":
            words[0] = "TOWN"
    if county == "ERIE" and words and words[0] in ERIE_PREFIXES:
        words[0:1] = ERIE_PREFIXES[words[0]].split()
    if county == "NIAGARA" and words[:2] == ["CITY", "OF"] and words and len(words[-1]) == 6 and words[-1].isdigit():
        encoded = words.pop()
        words.extend((str(int(encoded[:3])), str(int(encoded[3:]))))
    if county == "CHEMUNG" and "LD" in words:
        i = words.index("LD")
        if len(words) == i + 3 and words[i + 1].isdigit() and words[i + 2].isdigit():
            words[i:] = [f"{int(words[i + 1]):02d}{int(words[i + 2]):02d}"]
    if county in {"CLINTON", "CORTLAND", "SCHOHARIE"}:
        words = re.sub(r"\bLD\s*\d+\b", "", " ".join(words)).split()
    if county == "CLINTON" and words[:3] == ["CITY", "OF", "PLATTSBURGH"]:
        # Source order is ward, district; GIS order is district, ward.
        ward = re.search(r"\bWARD\s+(\d+)\b", " ".join(words))
        district = re.search(r"\bDISTRICT\s+(\d+)\b", " ".join(words))
        if ward and district:
            words = ["PLATTSBURGH", district.group(1), ward.group(1)]
    if county == "ONONDAGA":
        if words and words[0] in ONONDAGA_PREFIXES:
            words[0:1] = ONONDAGA_PREFIXES[words[0]].split()
        elif len(words) >= 3 and re.fullmatch(r"\d+(?:ST|ND|RD|TH)", words[0]) and words[1] == "WARD":
            words.insert(0, "SYRACUSE")
    ignored = {"OF", "THE", "VILLAGE", "WARD", "ED", "DIST", "DISTRICT", "ELECTION"}
    if county != "DUTCHESS":
        ignored.update({"TOWN", "CITY"})
    words = [word for word in words if word not in ignored]
    canonical = []
    for word in words:
        ordinal = re.fullmatch(r"(\d+)(?:ST|ND|RD|TH)", word)
        canonical.append(str(int(ordinal.group(1))) if ordinal else str(int(word)) if word.isdigit() else word)
    return " ".join(canonical)


def build_index(ed_keys):
    index = defaultdict(set)
    for ed in ed_keys:
        county, name = ed.split("|", 1)
        index[county, signature(name, county)].add(ed)
    return index


def match(county, precinct, ed_keys, index):
    exact = county + "|" + precinct
    if exact in ed_keys:
        return exact, "exact"
    candidates = index.get((county, signature(precinct, county)), set())
    if len(candidates) == 1:
        return next(iter(candidates)), "normalized_unique"
    return None, "ambiguous" if candidates else "unmatched"
