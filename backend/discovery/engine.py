"""Discovery engine: SEARCH -> EXPAND GEOGRAPHICALLY -> COLLECT -> NORMALIZE -> DEDUPLICATE.

Each provider runs in its own worker (at most one worker per provider, so
concurrency is bounded at 3) and talks to its service sequentially, with
its own rate limit, timeout and request budget. A failing or slow provider
never blocks the others: its partial results are kept and its error is
reported.
"""

import concurrent.futures
import math
import re
import threading
import time

from config.settings import settings
from discovery import geo
from discovery.merge import merge_records
from providers.base_provider import ProviderNotConfigured
from providers.business_provider import OSMOverpassProvider, OverpassAreaTooLarge
from providers.foursquare_provider import search_foursquare
from providers.overture_provider import OverturePlacesProvider

PROVIDERS = {
    "foursquare": "Foursquare",
    "osm": "OpenStreetMap",
    "openstreetmap": "OpenStreetMap",
    "overture": "Overture Maps",
}
FSQ_PAGE = 50


def canonical_sources(sources):
    names = []
    for raw in sources or settings.discovery_default_sources:
        name = PROVIDERS.get(str(raw).strip().lower())
        if name and name not in names:
            names.append(name)
    return names


class ProviderRun:
    def __init__(self, name, timeout_s, stop_event=None):
        self.name = name
        self.deadline = time.monotonic() + timeout_s
        self.records = []
        self.regions_searched = 0
        self.regions_skipped = 0
        self.requests = 0
        self.errors = []
        self.timeouts = 0
        self.status = "pending"
        self.note = ""
        self.started = time.monotonic()
        self.elapsed = 0.0
        self.lock = threading.Lock()
        self.stop_event = stop_event

    def out_of_time(self):
        return time.monotonic() >= self.deadline

    def add(self, records):
        with self.lock:
            self.records.extend(records)

    def should_stop(self):
        return bool(self.stop_event and self.stop_event.is_set())

    def report(self):
        return {
            "status": self.status,
            "returned": len(self.records),
            "regions_searched": self.regions_searched,
            "regions_not_searched": self.regions_skipped,
            "requests": self.requests,
            "errors": self.errors[:10],
            "timeouts": self.timeouts,
            "seconds": round(self.elapsed, 1),
            "note": self.note,
        }


def _transient(exc):
    return bool(re.search(r"HTTP (429|5\d\d)|connection failed|timed out", str(exc), re.I))


def _fmt(lat, lon):
    return f"{lat:.6f},{lon:.6f}"


# ------------------------------------------------------------------ Foursquare

def run_foursquare(run, keyword, query, area, log):
    """Adaptive quadtree over the area using documented ne/sw + cursor paging.

    A cell whose results are saturated (a full page still remaining after the
    per-cell page budget) is split into four slightly-overlapping quadrants.
    Cells entirely outside the area's boundary polygon are skipped. Cells of
    one level are searched concurrently (FOURSQUARE_CONCURRENCY workers),
    within a total request budget and time limit."""
    import os
    if not (os.getenv("FOURSQUARE_API_KEY") or settings.foursquare_api_key):
        raise ProviderNotConfigured("FOURSQUARE_API_KEY is not set.")
    budget = settings.foursquare_max_requests
    counter_lock = threading.Lock()

    def take_request():
        with counter_lock:
            if run.requests >= budget:
                return False
            run.requests += 1
            return True

    def fetch(cell, cursor):
        extra = {}
        if cell is not None:
            s, w, n, e = cell
            extra.update(sw=_fmt(s, w), ne=_fmt(n, e))
        for attempt in range(3):
            try:
                return search_foursquare(keyword=keyword, country=query["country"], state=query["state"],
                                         county=query["county"], city=query["city"], zip_code=query["zip_code"],
                                         limit=FSQ_PAGE, cursor=cursor, return_cursor=True, **extra)
            except Exception as exc:  # noqa: BLE001
                if attempt < 2 and _transient(exc) and not run.out_of_time() and take_request():
                    time.sleep(2 ** attempt)
                    continue
                raise

    def search_cell(cell):
        """Returns (records, saturated)."""
        cursor, pages, last_page, records = None, 0, [], []
        while True:
            source_limit = getattr(run, "source_limit", None)
            if source_limit and len(records) >= source_limit:
                break
            if not take_request():
                break
            page, cursor = fetch(cell, cursor)
            pages += 1
            last_page = page or []
            if source_limit:
                last_page = last_page[:max(0, source_limit - len(records))]
            records.extend(last_page)
            if not cursor or len(last_page) < FSQ_PAGE:
                break
            if pages >= settings.foursquare_pages_per_cell or run.out_of_time():
                break
        return records, len(last_page) >= FSQ_PAGE

    level = [area.bbox] if area.bbox else [None]
    fatal = None
    with concurrent.futures.ThreadPoolExecutor(max_workers=settings.foursquare_concurrency) as pool:
        while level and fatal is None:
            if run.requests >= budget or run.out_of_time():
                run.regions_skipped += len(level)
                if run.out_of_time():
                    run.timeouts += 1
                run.errors.append(f"Stopped with {len(level)} region(s) unsearched "
                                  f"({'time limit' if run.out_of_time() else 'request budget'} reached).")
                break
            futures = {pool.submit(search_cell, cell): cell for cell in level}
            next_level = []
            for future in concurrent.futures.as_completed(futures):
                cell = futures[future]
                try:
                    records, saturated = future.result()
                except Exception as exc:  # noqa: BLE001
                    message = str(exc)
                    run.errors.append(message)
                    if "HTTP 401" in message or "HTTP 403" in message or "API_KEY" in message:
                        fatal = exc
                    continue
                run.regions_searched += 1
                run.add(records)
                if saturated and cell is not None:
                    height_km, width_km = geo.bbox_size_km(cell)
                    if min(height_km, width_km) / 2 >= settings.foursquare_min_cell_km:
                        next_level.extend(c for c in geo.split4(cell) if area.intersects_cell(c))
            level = next_level
    if fatal is not None and not run.records:
        raise fatal
    log(f"Foursquare: {len(run.records)} records from {run.regions_searched} region(s), {run.requests} request(s).")


# ------------------------------------------------------------------ OpenStreetMap

def run_osm(run, keyword, query, area, log):
    if not settings.osm_enabled:
        raise ProviderNotConfigured("OpenStreetMap is disabled (OSM_ENABLED=false).")
    if not area.bbox:
        raise RuntimeError(f"Could not resolve a geographic boundary for {area.label}; OpenStreetMap needs one.")
    s, w, n, e = area.bbox
    area_deg2 = (n - s) * (e - w)
    cell_deg = max(settings.osm_max_cell_deg, math.sqrt(area_deg2 / settings.osm_max_requests))
    queue = [c for c in geo.grid(area.bbox, cell_deg) if area.intersects_cell(c)]
    provider = OSMOverpassProvider()
    while queue:
        if getattr(run, "source_limit", None) and len(run.records) >= run.source_limit:
            run.regions_skipped += len(queue)
            break
        if run.requests >= settings.osm_max_requests or run.out_of_time():
            run.regions_skipped += len(queue)
            if run.out_of_time():
                run.timeouts += 1
            run.errors.append(f"Stopped with {len(queue)} region(s) unsearched "
                              f"({'time limit' if run.out_of_time() else 'request budget'} reached).")
            break
        cell = queue.pop(0)
        run.requests += 1
        try:
            found = provider.search(keyword, query["country"], query["state"], query["county"],
                                    query["city"], query["zip_code"], bbox=cell)
        except OverpassAreaTooLarge as exc:
            height_km, width_km = geo.bbox_size_km(cell)
            if min(height_km, width_km) > 2:
                queue[:0] = [c for c in geo.split4(cell) if area.intersects_cell(c)]  # retry in smaller pieces
            else:
                run.timeouts += 1
                run.errors.append(f"Overpass could not complete a small region: {exc}")
            continue
        except Exception as exc:  # noqa: BLE001
            run.errors.append(str(exc))
            continue
        run.regions_searched += 1
        run.add(found)
    log(f"OpenStreetMap: {len(run.records)} records from {run.regions_searched} region(s), {run.requests} request(s).")


# ------------------------------------------------------------------ Overture

def run_overture(run, keyword, query, area, log):
    from providers.overture_provider import _source_path
    _source_path()  # raises ProviderNotConfigured when no dataset is set up
    if not area.bbox:
        raise RuntimeError(f"Could not resolve a geographic boundary for {area.label}; Overture needs one.")
    provider = OverturePlacesProvider()
    for attempt in range(2):
        run.requests += 1
        try:
            found = provider.search(keyword, query["country"], query["state"], query["county"],
                                    query["city"], query["zip_code"], bbox=area.bbox,
                                    limit=getattr(run, "source_limit", None))
            break
        except Exception as exc:  # noqa: BLE001
            if attempt == 0 and _transient(exc) and not run.out_of_time():
                time.sleep(3)
                continue
            raise
    run.regions_searched += 1
    run.add(found)
    log(f"Overture Maps: {len(found)} records for the area.")


RUNNERS = {
    "Foursquare": (run_foursquare, lambda: settings.foursquare_timeout_seconds),
    "OpenStreetMap": (run_osm, lambda: settings.osm_timeout_seconds),
    "Overture Maps": (run_overture, lambda: settings.overture_timeout_seconds),
}


def _inside(area, record):
    try:
        lat, lon = float(record.get("latitude")), float(record.get("longitude"))
    except (TypeError, ValueError):
        return True
    return area.contains(lat, lon)


def _area_size_note(area):
    if not area.bbox:
        return "no boundary"
    h, w = geo.bbox_size_km(area.bbox)
    return f"{h:.0f} × {w:.0f} km"


def discover(keyword, country, state="", county="", city="", zip_code="", sources=None,
             log=lambda *_: None, progress=lambda *_: None, partial=None,
             quantity_enabled=False, limit=None):
    """Run every requested provider for the area and return merged records + report."""
    names = canonical_sources(sources)
    if not names:
        raise ValueError("Select at least one business source.")
    query = {"country": country or "", "state": state or "", "county": county or "",
             "city": city or "", "zip_code": zip_code or ""}

    progress(0, len(names) + 1, "Resolving the search area...")
    area = geo.resolve_area(country, state, county, city, zip_code, log=log)
    if area.note:
        log(area.note)
    if area.bbox:
        log(f"Search area {area.label}: {_area_size_note(area)}, {area.precision} boundary from {area.source}.")
    else:
        log(f"Could not resolve a boundary for {area.label}; Foursquare will use a text location search, "
            "OpenStreetMap and Overture will be skipped.")

    target_limit = max(1, int(limit)) if quantity_enabled and limit else None
    stop_event = threading.Event()
    runs = {name: ProviderRun(name, RUNNERS[name][1](), stop_event=stop_event) for name in names}
    # A single selected provider can apply the target directly. In multi-source
    # runs, the merged unique count sets a shared stop signal across workers.
    if target_limit is not None:
        runs[names[0]].source_limit = target_limit
    done = 0

    def execute(name):
        run = runs[name]
        run.status = "running"
        try:
            RUNNERS[name][0](run, keyword, query, area, log)
            if run.errors and not run.records and run.regions_searched == 0:
                run.status = "failed"  # every request errored
            elif run.errors or run.regions_skipped:
                run.status = "partial"
            else:
                run.status = "success"
        except ProviderNotConfigured as exc:
            run.status = "not_configured"
            run.note = str(exc)
        except Exception as exc:  # noqa: BLE001
            run.errors.append(str(exc))
            run.status = "partial" if run.records else "failed"
        finally:
            run.elapsed = time.monotonic() - run.started
        return name

    hard_limit = max(RUNNERS[n][1]() for n in names) + 30
    started = time.monotonic()
    pool = concurrent.futures.ThreadPoolExecutor(max_workers=len(names), thread_name_prefix="discovery")
    last_sent = -1
    try:
        futures = {pool.submit(execute, name): name for name in names}
        pending = set(futures)
        while pending and time.monotonic() - started < hard_limit:
            finished, pending = concurrent.futures.wait(pending, timeout=2.0,
                                                        return_when=concurrent.futures.FIRST_COMPLETED)
            for future in finished:
                name = futures[future]
                done += 1
                progress(done, len(names) + 1,
                         f"{name}: {len(runs[name].records)} found ({done}/{len(names)} sources finished)")
            if partial is not None and pending:
                total = sum(len(runs[n].records) for n in names)
                if total != last_sent:
                    last_sent = total
                    snapshot = []
                    for n in names:
                        with runs[n].lock:
                            snapshot.extend(dict(r) for r in runs[n].records)
                    early, _ = merge_records(snapshot)
                    early = [record for record in early if _inside(area, record)]
                    if target_limit is not None and len(early) >= target_limit:
                        stop_event.set()
                    if target_limit is not None:
                        early = early[:target_limit]
                    partial({
                        "leads": early,
                        "finished": [n for n in names if runs[n].status not in ("pending", "running")],
                        "pending": [n for n in names if runs[n].status in ("pending", "running")],
                        "counts": {n: len(runs[n].records) for n in names},
                    })
        for future, name in futures.items():
            if not future.done():
                run = runs[name]
                run.timeouts += 1
                run.errors.append(f"{name} did not finish within {hard_limit} seconds; its results so far are included.")
                run.status = "partial" if run.records else "failed"
                run.elapsed = time.monotonic() - run.started
    finally:
        pool.shutdown(wait=False, cancel_futures=True)

    progress(len(names), len(names) + 1, "Merging and removing duplicates...")
    raw = []
    for name in names:
        with runs[name].lock:
            raw.extend(dict(r) for r in runs[name].records)
    merged, duplicates = merge_records(raw)
    # Keep the search inside the selected boundary (polygon when known).
    # Records without coordinates cannot be checked and are kept.
    inside = [r for r in merged if _inside(area, r)]
    outside = len(merged) - len(inside)
    merged = inside
    if target_limit is not None:
        merged = merged[:target_limit]
    if outside:
        log(f"{outside} result(s) outside the selected {area.precision} boundary were left out.")
    contributions = {name: 0 for name in names}
    for record in merged:
        for source in record.get("sources") or []:
            if source in contributions:
                contributions[source] += 1
    only_from = {name: sum(1 for r in merged if r.get("sources") == [name]) for name in names}

    report = {
        "area": area.as_dict(),
        "sources_requested": names,
        "providers": {name: {**runs[name].report(), "unique_contributed": only_from[name],
                             "in_results": contributions[name]} for name in names},
        "outside_boundary": outside,
        "returned": {name: len(runs[name].records) for name in names},
        "raw_total": len(raw),
        "duplicates": duplicates,
        "unique": len(merged),
        "regions_searched": {name: runs[name].regions_searched for name in names},
        "provider_errors": {name: "; ".join(runs[name].errors[:3]) for name in names if runs[name].errors},
        "partial": any(runs[n].status in ("partial", "failed") for n in names),
        "not_configured": [n for n in names if runs[n].status == "not_configured"],
    }
    for name in names:
        if runs[name].errors:
            log(f"{name} ({runs[name].status}): " + "; ".join(runs[name].errors[:3]))
    return merged, report
