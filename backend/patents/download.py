"""Download the official final PatentsView release (USPTO, 12/31/2024) from Zenodo.

Source: "Final release of PatentsView metadata, pre-grant and granted (12/31/2024)",
creator United States Patent and Trademark Office, license CC-BY-4.0,
DOI 10.5281/zenodo.15783125 (https://zenodo.org/records/15783125).
PatentsView itself moved into the USPTO Open Data Portal (API key required) and its old public
S3 bucket now returns AccessDenied; this Zenodo deposit is the USPTO's archived final release.

Downloads are resumable (HTTP Range), retried with backoff, verified against Zenodo's published
MD5 checksums, and recorded in storage/patents/raw/manifest.json with provenance.
"""
from __future__ import annotations

import hashlib
import json
import logging
import time
from datetime import datetime, timezone
from pathlib import Path

import httpx

from backend.config import PROJECT_ROOT, get_settings

log = logging.getLogger("patents.download")
RECORD_ID = "15783125"
RECORD_API = f"https://zenodo.org/api/records/{RECORD_ID}"
RAW_DIR = PROJECT_ROOT / "storage" / "patents" / "raw"

# Tables needed to answer "how have defense-sector patent filings evolved, and what drives them".
CORE_TABLES = [
    # federal funding statements -> DoD-funded patents, linked to contract numbers
    "g_gov_interest", "g_gov_interest_contracts", "g_gov_interest_org",
    "pg_gov_interest", "pg_gov_interest_contracts", "pg_gov_interest_org",
    # granted patents: dates, titles, technology classes, owners
    "g_patent", "g_application", "g_cpc_current", "g_assignee_disambiguated",
    # published applications (pre-grant): earlier signal of filing activity
    "pg_published_application", "pg_cpc_current", "pg_assignee_disambiguated", "pg_cpc_title",
]
OPTIONAL_TABLES = ["g_us_patent_citation", "g_patent_abstract", "pg_published_application_abstract"]


def _md5(path: Path) -> str:
    h = hashlib.md5()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _download(client: httpx.Client, url: str, dest: Path, size: int, retries: int = 8) -> None:
    part = dest.with_suffix(dest.suffix + ".part")
    for attempt in range(1, retries + 1):
        have = part.stat().st_size if part.exists() else 0
        if have >= size:
            break
        headers = {"Range": f"bytes={have}-"} if have else {}
        try:
            with client.stream("GET", url, headers=headers) as r:
                if r.status_code == 200 and have:
                    have = 0            # server ignored Range: restart
                    part.unlink(missing_ok=True)
                r.raise_for_status()
                with open(part, "ab") as f:
                    for chunk in r.iter_bytes(1 << 20):
                        f.write(chunk)
        except (httpx.HTTPError, OSError) as e:
            wait = min(60, 2 ** attempt)
            log.warning("%s: %s (attempt %d), resuming in %ds", dest.name, e, attempt, wait)
            time.sleep(wait)
            continue
    if not part.exists() or part.stat().st_size != size:
        raise RuntimeError(f"{dest.name}: incomplete after {retries} attempts")
    part.replace(dest)


def download(tables: list[str] | None = None, include_optional: bool = False, workers: int = 4) -> dict:
    """Download in parallel (Zenodo throttles each connection to roughly 250 KB/s)."""
    import threading
    from concurrent.futures import ThreadPoolExecutor, as_completed

    RAW_DIR.mkdir(parents=True, exist_ok=True)
    ua = get_settings().crawler_user_agent
    with httpx.Client(headers={"User-Agent": ua}, follow_redirects=True, timeout=60) as c:
        record = c.get(RECORD_API).raise_for_status().json()
    (RAW_DIR / f"zenodo_{RECORD_ID}_record.json").write_text(json.dumps(record, indent=1))
    files = {f["key"]: f for f in record["files"]}
    wanted = (tables or CORE_TABLES) + (OPTIONAL_TABLES if include_optional else [])
    manifest_path = RAW_DIR / "manifest.json"
    manifest = json.loads(manifest_path.read_text()) if manifest_path.exists() else {}
    lock = threading.Lock()
    stats = {"downloaded": 0, "already_verified": 0, "failed": 0, "bytes": 0}

    def one(key: str) -> str:
        f = files[key]
        algo, expected = f["checksum"].split(":")
        dest = RAW_DIR / key
        if dest.exists() and (manifest.get(key, {}).get("md5") == expected or _md5(dest) == expected):
            with lock:
                manifest.setdefault(key, {"md5": expected, "size": f["size"], "source": f["links"]["self"]})
                stats["already_verified"] += 1
            return "verified"
        log.info("downloading %s (%.1f MB)", key, f["size"] / 1e6)
        with httpx.Client(headers={"User-Agent": ua}, follow_redirects=True,
                          timeout=httpx.Timeout(60, read=120)) as client:
            _download(client, f["links"]["self"], dest, f["size"])
        got = _md5(dest)
        if got != expected:
            dest.unlink()
            raise RuntimeError(f"{key}: md5 mismatch")
        with lock:
            manifest[key] = {"md5": got, "size": f["size"], "source": f["links"]["self"], "doi": record.get("doi"),
                             "license": "CC-BY-4.0", "creator": "United States Patent and Trademark Office",
                             "release": "PatentsView final release 2024-12-31",
                             "downloaded_at": datetime.now(timezone.utc).isoformat()}
            manifest_path.write_text(json.dumps(manifest, indent=1))
            stats["downloaded"] += 1
            stats["bytes"] += f["size"]
        log.info("done %s", key)
        return "downloaded"

    keys = [f"{t}.tsv.zip" for t in wanted if f"{t}.tsv.zip" in files]
    # small files first so the government-interest data is usable immediately
    keys.sort(key=lambda k: files[k]["size"])
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futs = {pool.submit(one, k): k for k in keys}
        for fut in as_completed(futs):
            try:
                fut.result()
            except Exception as e:  # noqa: BLE001
                log.error("%s failed: %s", futs[fut], e)
                with lock:
                    stats["failed"] += 1
    manifest_path.write_text(json.dumps(manifest, indent=1))
    return stats
