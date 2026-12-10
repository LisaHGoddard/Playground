#!/usr/bin/env python3
"""
Read results.csv (columns: doi, title), look each DOI up in OpenAlex, and
download every openly available PDF.

Output:
    pdfs/                 one PDF per article, named after its DOI
    download_log.csv      what happened to every row (downloaded, no OA copy, etc.)
    pdfs.zip              everything zipped, ready to download from Jupyter

Usage (Jupyter):
    %env OPENALEX_API_KEY=your-key-here
    %run openalex_download_pdfs.py
    %run openalex_download_pdfs.py -i results_201_400.csv -o pdfs_batch2

Usage (command line):
    python openalex_download_pdfs.py -i results.csv -o pdfs

Requires: requests
"""

import argparse
import csv
import os
import re
import shutil
import sys
import time

import requests

API_URL = "https://api.openalex.org/works"
BATCH_SIZE = 50  # DOIs per OpenAlex request (max 100)
HEADERS = {"User-Agent": "Mozilla/5.0 (academic research script; OpenAlex OA PDF download)"}


def clean_doi(text):
    doi = (text or "").strip().strip('"').lower()
    for prefix in ("https://doi.org/", "http://doi.org/", "https://dx.doi.org/", "doi:"):
        if doi.startswith(prefix):
            doi = doi[len(prefix):]
    return doi if doi.startswith("10.") else ""


def read_dois(path):
    """Read DOIs from a CSV. Works with or without a header row: if there is a
    column named 'doi' it is used, otherwise the first column is treated as the DOI
    and the second (if any) as the title."""
    rows = []
    # utf-8-sig strips the invisible marker Excel adds to the start of CSV files
    with open(path, newline="", encoding="utf-8-sig") as f:
        reader = csv.reader(f)
        all_rows = [r for r in reader if r and any(c.strip() for c in r)]
    if not all_rows:
        return rows

    header = [c.strip().lower() for c in all_rows[0]]
    if "doi" in header:
        doi_col = header.index("doi")
        title_col = header.index("title") if "title" in header else None
        data = all_rows[1:]
    else:
        doi_col, title_col = 0, 1
        data = all_rows

    for r in data:
        doi = clean_doi(r[doi_col]) if len(r) > doi_col else ""
        title = r[title_col].strip() if title_col is not None and len(r) > title_col else ""
        rows.append({"doi": doi, "title": title})
    return rows


def lookup_batch(session, dois):
    """Fetch open-access info for up to 100 DOIs in one request."""
    params = {
        "filter": "doi:" + "|".join(dois),
        "select": "doi,display_name,open_access,best_oa_location,locations",
        "per-page": 100,
    }
    if os.getenv("OPENALEX_API_KEY"):
        params["api_key"] = os.getenv("OPENALEX_API_KEY")
    if os.getenv("OPENALEX_EMAIL"):
        params["mailto"] = os.getenv("OPENALEX_EMAIL")

    for attempt in range(5):
        r = session.get(API_URL, params=params, timeout=60)
        if r.status_code == 429 or r.status_code >= 500:
            time.sleep(2 ** attempt)
            continue
        r.raise_for_status()
        return r.json().get("results", [])
    raise RuntimeError("OpenAlex lookup failed after several retries.")


def candidate_urls(work):
    """All plausible free PDF links for a work, best first, without duplicates."""
    urls = []
    best = work.get("best_oa_location") or {}
    urls.append(best.get("pdf_url"))
    for loc in work.get("locations") or []:
        if loc.get("is_oa"):
            urls.append(loc.get("pdf_url"))
    urls.append((work.get("open_access") or {}).get("oa_url"))
    urls.append(best.get("landing_page_url"))
    seen, out = set(), []
    for u in urls:
        if u and u not in seen:
            seen.add(u)
            out.append(u)
    return out


META_PDF = re.compile(
    r'<meta[^>]+name=["\']citation_pdf_url["\'][^>]+content=["\']([^"\']+)["\']'
    r'|<meta[^>]+content=["\']([^"\']+)["\'][^>]+name=["\']citation_pdf_url["\']',
    re.IGNORECASE)


def try_download(session, url, dest, follow_meta=True):
    try:
        r = session.get(url, headers=HEADERS, timeout=60, allow_redirects=True)
    except requests.RequestException as e:
        return f"error: {type(e).__name__}"
    if r.ok and r.content[:5].startswith(b"%PDF"):
        with open(dest, "wb") as f:
            f.write(r.content)
        return "downloaded"

    # Many article landing pages (publishers and repositories) name their PDF
    # in a <meta name="citation_pdf_url"> tag. If we got a web page, look for it.
    if r.ok and follow_meta and "html" in r.headers.get("Content-Type", "").lower():
        m = META_PDF.search(r.text)
        if m:
            pdf_url = requests.compat.urljoin(r.url, m.group(1) or m.group(2))
            time.sleep(1)
            result = try_download(session, pdf_url, dest, follow_meta=False)
            if result == "downloaded":
                return result
        return f"web page, not a PDF (HTTP {r.status_code})"

    if r.status_code in (401, 403):
        return f"blocked by site (HTTP {r.status_code})"
    return f"not a PDF (HTTP {r.status_code})"


def safe_filename(doi):
    return re.sub(r"[^\w.\-]", "_", doi)[:150] + ".pdf"


def main():
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("-i", "--input", default="results.csv", help="CSV with a doi column")
    parser.add_argument("-o", "--outdir", default="pdfs", help="folder for the PDFs")
    parser.add_argument("--log", default="download_log.csv")
    parser.add_argument("--no-zip", action="store_true", help="don't create a zip file")
    args = parser.parse_args()

    if not os.getenv("OPENALEX_API_KEY"):
        print("Warning: OPENALEX_API_KEY is not set.", file=sys.stderr)

    rows = read_dois(args.input)
    os.makedirs(args.outdir, exist_ok=True)
    session = requests.Session()

    # 1. Look up open-access info for every DOI, in batches.
    with_doi = [r["doi"] for r in rows if r["doi"]]
    info = {}
    for i in range(0, len(with_doi), BATCH_SIZE):
        batch = with_doi[i:i + BATCH_SIZE]
        print(f"Looking up DOIs {i + 1}-{i + len(batch)} of {len(with_doi)}...")
        for work in lookup_batch(session, batch):
            doi = (work.get("doi") or "").replace("https://doi.org/", "").lower()
            info[doi] = work
        time.sleep(0.5)

    # 2. Try to download each one.
    log = []
    counts = {}
    for n, row in enumerate(rows, 1):
        doi, title = row["doi"], row["title"]
        entry = {"doi": doi, "title": title, "is_oa": "", "url_used": "", "status": ""}

        if not doi:
            entry["status"] = "no DOI in CSV"
        elif doi not in info:
            entry["status"] = "DOI not found in OpenAlex"
        else:
            work = info[doi]
            is_oa = (work.get("open_access") or {}).get("is_oa")
            entry["is_oa"] = is_oa
            dest = os.path.join(args.outdir, safe_filename(doi))
            if os.path.exists(dest):
                entry["status"] = "already downloaded"
            elif not is_oa:
                entry["status"] = "not open access"
            else:
                urls = candidate_urls(work)
                entry["status"] = "no OA link"
                for url in urls:
                    result = try_download(session, url, dest)
                    entry["url_used"] = url
                    entry["status"] = result
                    if result == "downloaded":
                        break
                    time.sleep(1)
                time.sleep(1)  # be polite to publishers' servers

        counts[entry["status"]] = counts.get(entry["status"], 0) + 1
        print(f"{n}/{len(rows)}  {entry['status']:<28} {title[:70]}")
        log.append(entry)

    with open(args.log, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=["doi", "title", "is_oa", "url_used", "status"])
        writer.writeheader()
        writer.writerows(log)

    print("\nSummary:")
    for status, c in sorted(counts.items(), key=lambda x: -x[1]):
        print(f"  {c:4d}  {status}")
    print(f"Log written to {args.log}")

    if not args.no_zip:
        zip_path = shutil.make_archive(args.outdir, "zip", args.outdir)
        print(f"PDFs zipped to {zip_path}")


if __name__ == "__main__":
    main()
