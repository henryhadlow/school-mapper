"""Public transport journey times from each school to a reference point, via the
TfL Journey Planner API (no key needed; covers London and much of the home counties).

Times are the fastest journey departing on a weekday at 16:30, door to door,
any mix of bus, rail, tube and walking. Results are cached in
data/derived/transit.csv so re-runs only fetch what is missing.

Run after build.py has written site/data/schools.json, then run build.py again.
"""
import csv
import json
import math
import sys
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "data" / "derived" / "transit.csv"
# Reference point: north SE3, rounded to about 1 km.
REF = {"label": "SE3", "lat": 51.48, "lon": 0.01}
DATE, TIME = "20270112", "1630"  # a Tuesday in term time
MAX_KM = 45  # beyond this the journey is well over an hour


def km(a, b):
    r = math.pi / 180
    h = math.sin((b[0] - a[0]) * r / 2) ** 2 + math.cos(a[0] * r) * math.cos(b[0] * r) * math.sin((b[1] - a[1]) * r / 2) ** 2
    return 2 * 6371 * math.asin(math.sqrt(h))


def journey(s):
    url = (f"https://api.tfl.gov.uk/Journey/JourneyResults/{s['lat']},{s['lon']}/to/{REF['lat']},{REF['lon']}"
           f"?date={DATE}&time={TIME}&timeIs=Departing&journeyPreference=LeastTime")
    for attempt in range(5):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "school-mapper"})
            d = json.load(urllib.request.urlopen(req, timeout=60))
            js = d.get("journeys") or []
            if not js:
                return s["urn"], "", ""
            best = min(js, key=lambda j: j["duration"])
            modes = [l["mode"]["id"] for l in best["legs"] if l["mode"]["id"] != "walking"]
            return s["urn"], best["duration"], "+".join(modes) or "walking"
        except urllib.error.HTTPError as e:
            if e.code == 404:  # outside the planner's coverage
                return s["urn"], "", "none"
            time.sleep(15 * (attempt + 1) if e.code == 429 else 3)
        except Exception:
            time.sleep(3)
    return s["urn"], None, None  # failed: leave uncached so a re-run retries


def main():
    schools = json.load(open(ROOT / "site" / "data" / "schools.json"))
    pfile = ROOT / "site" / "data" / "private.json"
    if pfile.exists():
        schools += json.load(open(pfile))
    done = {}
    if OUT.exists():
        done = {r["urn"]: r for r in csv.DictReader(open(OUT))}
    todo = [s for s in schools if s["urn"] not in done and km((s["lat"], s["lon"]), (REF["lat"], REF["lon"])) <= MAX_KM]
    todo.sort(key=lambda s: km((s["lat"], s["lon"]), (REF["lat"], REF["lon"])))  # nearest first
    print(len(done), "cached;", len(todo), "to fetch", flush=True)
    new = not OUT.exists()
    with open(OUT, "a", newline="") as f, ThreadPoolExecutor(8) as ex:
        w = csv.writer(f)
        if new:
            w.writerow(["urn", "minutes", "modes"])
        for i, (urn, mins, modes) in enumerate(ex.map(journey, todo), 1):
            if mins is not None:
                w.writerow([urn, mins, modes])
                f.flush()
            if i % 50 == 0:
                print(i, "of", len(todo), flush=True)
    print("done")


if __name__ == "__main__":
    main()
