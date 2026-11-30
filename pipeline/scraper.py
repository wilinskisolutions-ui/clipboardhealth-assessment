"""Scrape every Bellhaven community from the public website.

Communities come from two places:
  1. the paginated directory (/communities, following "Next" links), and
  2. any community linked from the homepage or About page. Newly acquired
     communities (e.g. Findlay) are announced on the homepage before they
     appear in the directory, so the directory alone is not enough.
"""
import html
import re
import urllib.request

from .config import BASE_URL

COMMUNITY_LINK = re.compile(r'href="(/communities/[^"?#]+)"')
NEXT_LINK = re.compile(r'href="(/communities\?page=\d+)"[^>]*>\s*Next')


def fetch(path):
    req = urllib.request.Request(BASE_URL + path, headers={"User-Agent": "bellhaven-sync/1.0"})
    with urllib.request.urlopen(req, timeout=30) as resp:
        return resp.read().decode("utf-8")


def text(fragment):
    """Strip tags, decode entities, collapse whitespace."""
    return " ".join(html.unescape(re.sub(r"<[^>]+>", " ", fragment)).split())


def discover_community_paths():
    paths, page_path, seen = [], "/communities", set()
    while page_path and page_path not in seen:
        seen.add(page_path)
        page = fetch(page_path)
        paths += COMMUNITY_LINK.findall(page)
        nxt = NEXT_LINK.search(page)
        page_path = html.unescape(nxt.group(1)) if nxt else None
    for extra_page in ("/", "/about"):
        paths += COMMUNITY_LINK.findall(fetch(extra_page))
    return list(dict.fromkeys(paths))  # de-dupe, keep order


def parse_community(path, page):
    name = text(re.search(r"<h1>(.*?)</h1>", page, re.S).group(1))
    fields = {text(k): v for k, v in re.findall(r"<dt>(.*?)</dt>\s*<dd>(.*?)</dd>", page, re.S)}
    street_html, city_line_html = re.split(r"<br\s*/?>", fields["Address"], maxsplit=1)
    city, state, zip_code = re.match(r"(.+?),\s*([A-Z]{2})\s+(\d{5})", text(city_line_html)).groups()
    care = [text(b) for b in re.findall(r'<span class="badge">(.*?)</span>', fields.get("Care Offerings", ""))]
    return {
        "slug": path.rsplit("/", 1)[-1],
        "url": BASE_URL + path,
        "name": name,
        "street": text(street_html),
        "city": city,
        "state": state,
        "zip": zip_code,
        "care_offerings": care,
        "administrator": text(fields.get("Administrator", "")),
        "phone": text(fields.get("Phone", "")),
    }


def scrape_locations():
    return [parse_community(p, fetch(p)) for p in discover_community_paths()]


if __name__ == "__main__":
    import json
    locs = scrape_locations()
    print(json.dumps(locs, indent=1))
    print(f"{len(locs)} locations")
