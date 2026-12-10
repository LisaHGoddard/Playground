#!/usr/bin/env python3
"""
ScienceDirect Search API: fetch results 101-400 for a query, without repeating
the first 100, and save them as XML.

Credentials are read from environment variables, never stored in this file:
    ELSEVIER_API_KEY     your Elsevier API key
    ELSEVIER_INSTTOKEN   your institutional token (optional)

In Jupyter, set them in a cell you don't share:
    %env ELSEVIER_API_KEY=your-key-here
    %env ELSEVIER_INSTTOKEN=your-token-here
"""

import os
import sys

import requests  # external python library
import xml.dom.minidom  # standard python library
import xml.etree.ElementTree as ET

api_key = os.getenv("ELSEVIER_API_KEY")
if not api_key:
    sys.exit("Set the ELSEVIER_API_KEY environment variable first.")

# set up the HTTP headers
header = {"Accept": "application/xml", "X-ELS-APIKey": api_key}
insttoken = os.getenv("ELSEVIER_INSTTOKEN")
if insttoken:
    header["X-ELS-Insttoken"] = insttoken

# Break down the variables for the search query
api_url = "https://api.elsevier.com/content/search/sciencedirect?query="
# The query itself, WITHOUT the &count and &start paging parameters
base_query = "%28%22academic+libraries%22+OR+%22research+libraries%22%29+AND+%28%22artificial+intelligence%22+OR+AI%29&date=2025%2D2026"

# Paging settings
# The first 100 results (start=0) were already retrieved, so begin at 100.
page_size = 100          # results per request (100 is the API maximum)
first_start = 100        # skip records 1-100
extra_results = 300      # how many more results to fetch (records 101-400)


def local(tag):
    return tag.split("}")[-1]          # strip the {namespace} part


all_entries = []
seen_ids = set()   # safety net so no article is kept twice
total = None

for start in range(first_start, first_start + extra_results, page_size):
    search_query = f"{base_query}&count={page_size}&start={start}"
    print(search_query)

    # Call the API
    response = requests.get(api_url + search_query, headers=header)
    response.raise_for_status()   # stop with a clear error if the request fails

    # Make XML pretty and save each page to its own file
    dom = xml.dom.minidom.parseString(response.text)
    pretty_xml = dom.toprettyxml(indent="    ")
    filename = f"response_start{start}.xml"
    with open(filename, "w", encoding="utf-8") as file:
        file.write(pretty_xml)

    root = ET.fromstring(response.content)

    # The total number of matches for the whole search, not just this page
    if total is None:
        total = int(next(e.text for e in root.iter() if local(e.tag) == "totalResults"))
        print(f"Total results for the query: {total}")

    entries = [e for e in root.iter() if local(e.tag) == "entry"]
    print(f"Entries on this page ({filename}): {len(entries)}")

    for entry in entries:
        # Use the article identifier (or DOI) to catch any duplicates
        ident = next((c.text for c in entry if local(c.tag) in ("identifier", "doi")), None)
        if ident and ident in seen_ids:
            continue
        seen_ids.add(ident)
        all_entries.append(entry)

    # Stop early if we've run out of results
    if len(entries) < page_size or start + page_size >= total:
        print("Reached the end of the results.")
        break

# Write all new entries into one combined file
combined = ET.Element("search-results")
for entry in all_entries:
    combined.append(entry)
pretty_combined = xml.dom.minidom.parseString(ET.tostring(combined)).toprettyxml(indent="    ")
with open("response_101-400.xml", "w", encoding="utf-8") as file:
    file.write(pretty_combined)

print(f"New unique entries retrieved: {len(all_entries)}")
