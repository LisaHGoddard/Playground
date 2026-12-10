#!/usr/bin/env python3
"""
Fetch the DOI and title of the first 200 OpenAlex works whose titles contain
"academic library" AND ("artificial intelligence" OR "AI").

Usage (command line):
    python openalex_ai_academic_library.py
    python openalex_ai_academic_library.py -n 100 -o out.csv
    python openalex_ai_academic_library.py --sort publication_date:desc

Usage (Jupyter):
    %env OPENALEX_API_KEY=your-key-here
    %run openalex_ai_academic_library.py

Environment variables:
    OPENALEX_API_KEY  your free OpenAlex API key (get one at openalex.org/settings/api)
    OPENALEX_EMAIL    optional: your email address

Requires: requests  (pip install requests)
"""

import argparse
import csv
import os
import sys
import time

import requests

BASE_URL = "https://api.openalex.org/works"

# Boolean title search. Operators must be UPPERCASE; phrases go in double quotes.
# OpenAlex stems words, so "academic library" also matches "academic libraries".
TITLE_QUERY = '"academic library" AND ("artificial intelligence" OR AI)'


def build_params(per_page, cursor, sort):
    params = {
        "search.title": TITLE_QUERY,
        "select": "doi,display_name",
        "per-page": per_page,
        "cursor": cursor,
    }
    if sort:
        params["sort"] = sort
    email = os.getenv("OPENALEX_EMAIL")
    if email:
        params["mailto"] = email
    api_key = os.getenv("OPENALEX_API_KEY")
    if api_key:
        params["api_key"] = api_key
    return params


def get_page(session, params, retries=5):
    for attempt in range(retries):
        resp = session.get(BASE_URL, params=params, timeout=30)
        if resp.status_code == 429 or resp.status_code >= 500:
            wait = 2 ** attempt
            print(f"HTTP {resp.status_code}; retrying in {wait}s...", file=sys.stderr)
            time.sleep(wait)
            continue
        resp.raise_for_status()
        return resp.json()
    raise RuntimeError("OpenAlex request failed after several retries.")


def fetch_works(limit=200, sort=None):
    if not os.getenv("OPENALEX_API_KEY"):
        print("Warning: OPENALEX_API_KEY is not set. OpenAlex allows only a tiny "
              "test budget without a key.", file=sys.stderr)

    results = []
    cursor = "*"
    session = requests.Session()
    total = None

    while cursor and len(results) < limit:
        per_page = min(200, limit - len(results))  # OpenAlex max per page is 200
        data = get_page(session, build_params(per_page, cursor, sort))
        if total is None:
            total = data.get("meta", {}).get("count")
            print(f"OpenAlex reports {total} matching works.", file=sys.stderr)

        for work in data.get("results", []):
            doi = work.get("doi") or ""
            results.append({
                "doi": doi.replace("https://doi.org/", ""),
                "title": work.get("display_name") or "",
            })
            if len(results) >= limit:
                break

        cursor = data.get("meta", {}).get("next_cursor")
        if not data.get("results"):
            break

    return results


def main():
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("-n", "--limit", type=int, default=200,
                        help="number of works to return (default 200)")
    parser.add_argument("-o", "--output", default="results.csv",
                        help="CSV file to write (default results.csv)")
    parser.add_argument("--sort", default=None,
                        help='e.g. "publication_date:desc", "cited_by_count:desc" '
                             "(default: OpenAlex relevance order)")
    args = parser.parse_args()

    works = fetch_works(limit=args.limit, sort=args.sort)

    for i, w in enumerate(works, 1):
        print(f"{i}\t{w['doi'] or '(no DOI)'}\t{w['title']}")

    with open(args.output, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=["doi", "title"])
        writer.writeheader()
        writer.writerows(works)

    print(f"\nWrote {len(works)} works to {args.output}", file=sys.stderr)


if __name__ == "__main__":
    main()
