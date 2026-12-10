#!/usr/bin/env python3
"""
Search Crossref for works with "library" in the title and save the matches
(DOI and title) to library_titles.json.

Crossref's query.bibliographic matches broadly (titles, authors, ISSNs...),
so results are filtered here to keep only true title matches.

Optional environment variable:
    CROSSREF_MAILTO   your email, which puts you in Crossref's faster "polite" pool

Requires: requests
"""

import json
import os

import requests

url = "https://api.crossref.org/works"
params = {
    "query.bibliographic": "library",
    "select": "DOI,title",
    "rows": 1000,
    "cursor": "*",   # cursor-based deep paging; "*" means start at the beginning
}
if os.getenv("CROSSREF_MAILTO"):
    params["mailto"] = os.getenv("CROSSREF_MAILTO")

matches = []
for _ in range(5):   # 5 pages = up to 5,000 records; raise as needed
    r = requests.get(url, params=params, timeout=60)
    r.raise_for_status()
    msg = r.json()["message"]
    if not msg["items"]:
        break
    for item in msg["items"]:
        title = " ".join(item.get("title", []))
        if "library" in title.lower():
            matches.append({"doi": item["DOI"], "title": title})
    params["cursor"] = msg["next-cursor"]   # move to the next page

# Save to a file
with open("library_titles.json", "w", encoding="utf-8") as f:
    json.dump(matches, f, indent=2, ensure_ascii=False)

# Or print as JSON
print(json.dumps(matches, indent=2, ensure_ascii=False))
