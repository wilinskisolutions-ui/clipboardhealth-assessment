"""Normalization helpers so 'Road' == 'Rd', 'Northwest' == 'NW', etc."""
import re
from difflib import SequenceMatcher

STREET_ABBREV = {
    "street": "st", "road": "rd", "avenue": "ave", "av": "ave", "drive": "dr",
    "lane": "ln", "boulevard": "blvd", "pk": "pike", "court": "ct", "place": "pl",
    "parkway": "pkwy", "highway": "hwy", "circle": "cir", "terrace": "ter",
    "north": "n", "south": "s", "east": "e", "west": "w",
    "northwest": "nw", "northeast": "ne", "southwest": "sw", "southeast": "se",
}

# Website care offerings -> CRM care_type picklist
CARE_TYPE_MAP = {
    "Short-Term Rehabilitation & Nursing": "Skilled Nursing",
    "Skilled Nursing": "Skilled Nursing",
    "Memory Support": "Memory Care",
    "Memory Care": "Memory Care",
    "Assisted Living": "Assisted Living",
    "Independent Living": "Independent Living",
}


def norm_street(street):
    tokens = re.findall(r"[a-z0-9]+", (street or "").lower())
    return " ".join(STREET_ABBREV.get(t, t) for t in tokens)


def norm_city(city):
    return " ".join((city or "").lower().split())


def norm_phone(phone):
    return re.sub(r"\D", "", phone or "")


def is_po_box(street):
    return bool(re.match(r"\s*p\.?\s*o\.?\s*box\b", street or "", re.I))


def norm_name(name):
    name = (name or "").lower().replace("&", " and ")
    tokens = [t for t in re.findall(r"[a-z0-9]+", name) if t != "the"]
    return " ".join(tokens)


def name_similarity(a, b):
    """0..1 similarity of two facility names after light normalization."""
    return SequenceMatcher(None, norm_name(a), norm_name(b)).ratio()


def crm_care_types(website_offerings):
    return [CARE_TYPE_MAP[o] for o in website_offerings if o in CARE_TYPE_MAP]
