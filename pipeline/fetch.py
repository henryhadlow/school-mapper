"""Download the raw data into data/raw/. Run before pipeline/build.py.

Everything here is open data (Open Government Licence, or freely published).
The Explore Education Statistics file ids change with each release: update
EES below when a new year is published (browse the release's data catalogue).
"""
import datetime
import json
import sys
import urllib.parse
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import fetch_census  # noqa: E402

RAW = Path(__file__).resolve().parent.parent / "data" / "raw"
EES = "https://content.explore-education-statistics.service.gov.uk/api/data-set-files/{}/download"
GOV = "https://assets.publishing.service.gov.uk/media/"
GIAS = "https://ea-edubase-api-prod.azurewebsites.net/edubase/downloads/public/{}{}.csv"
today = datetime.date.today().strftime("%Y%m%d")

FILES = {
    # DfE Key stage 4 performance, 2025/26 release (covers 2023/24 to 2025/26)
    "perf/ks4_info.csv": EES.format("561b00c2-5263-4517-abe9-2c6f8feb1f87"),
    "perf/ks4_perf.csv": EES.format("bf138f04-daa2-4759-b950-937a17a4c675"),
    # DfE 16 to 19 performance: school-level A-level results and value added
    "ks5/perf.csv": EES.format("eb2322e3-5976-42f2-ae83-900f26e92bd9"),
    # DfE applications and offers, 2026 entry: all files, including first preferences and offers by school
    "admissions/all.zip": "https://content.explore-education-statistics.service.gov.uk/api/releases/0bf4f9cf-721d-44e3-8473-266c87e17e00/files?fromPage=ReleaseDownloads",
    # DfE school census, one row per school, for tracking year groups: January 2022 and January 2025
    "census/school_2022.csv": "https://content.explore-education-statistics.service.gov.uk/api/releases/b71871a9-3207-4e83-8c5f-15eefdd2f458/files/e8e3b219-fc2b-4879-b865-08db084499bf",
    "census/school_2025.csv": "https://content.explore-education-statistics.service.gov.uk/api/releases/63491b17-2037-4533-b719-d3656aaf6ed5/files/3dc88c32-da52-4aff-b6d0-0126de016844",
    # DfE suspensions and permanent exclusions, school level, 2024/25 release (all years)
    "exclusions/school.csv": EES.format("a4b5a46f-5bed-42b5-91b8-93620a04001e"),
    # Ofsted management information: latest, and the last file with an overall grade for every school
    "ofsted/latest.csv": GOV + "6b1824a4c1defdb83a50f5ca/Management_information_-_state-funded_schools_-_latest_inspections_as_at_30_November_2026.csv",
    "ofsted/aug2024.csv": GOV + "66e1478fdb528c56bc8e830c/Management_information_-_state-funded_schools_-_latest_inspections_as_at_31_Aug_2024.csv",
    # Get Information about Schools: register and predecessor/successor links
    "gias/edubasealldata.csv": GIAS.format("edubasealldata", today),
    "gias/links.csv": GIAS.format("links_edubasealldata", today),
    # FFT Education Datalab, "Contextualising Progress 8" annex (2023 results)
    "fft/annex-1.xlsx": "https://ffteducationdatalab.org.uk/wp-content/uploads/2024/05/annex-1.xlsx",
    # Area context
    "area/euref.csv": "https://www.electoralcommission.org.uk/sites/default/files/2019-07/EU-referendum-result-data.csv",
    "area/ts021.csv": "https://www.nomisweb.co.uk/api/v01/dataset/NM_2041_1.data.csv?date=latest&geography=TYPE424"
                      "&c2021_eth_20=0,1001,1002,1003,1004,1005,13&measures=20100"
                      "&select=geography_code,geography_name,c2021_eth_20_name,obs_value",
}


def get(url, dest):
    dest.parent.mkdir(parents=True, exist_ok=True)
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (school-mapper)"})
    with urllib.request.urlopen(req, timeout=300) as r, open(dest, "wb") as f:
        while chunk := r.read(1 << 20):
            f.write(chunk)
    print("ok", dest.relative_to(RAW), dest.stat().st_size)


def boundaries(dest):
    """England local authority districts, ultra-generalised (ONS Open Geography)."""
    base = ("https://services1.arcgis.com/ESMARspQHYMw9BZ9/arcgis/rest/services/"
            "Local_Authority_Districts_May_2024_Boundaries_UK_BUC/FeatureServer/0/query")
    feats, off = [], 0
    while True:
        q = urllib.parse.urlencode({"where": "LAD24CD LIKE 'E%'", "outFields": "LAD24CD,LAD24NM", "outSR": 4326,
                                    "f": "geojson", "resultOffset": off, "resultRecordCount": 100, "geometryPrecision": 4})
        d = json.load(urllib.request.urlopen(base + "?" + q, timeout=120))
        feats += d["features"]
        off += len(d["features"])
        if not d.get("properties", {}).get("exceededTransferLimit") or not d["features"]:
            break
    dest.parent.mkdir(parents=True, exist_ok=True)
    json.dump({"type": "FeatureCollection", "features": feats}, open(dest, "w"), separators=(",", ":"))
    print("ok", dest.relative_to(RAW), len(feats), "districts")


if __name__ == "__main__":
    for rel, url in FILES.items():
        get(url, RAW / rel)
    boundaries(RAW / "geo" / "lad24_buc.geojson")
    (RAW / "census").mkdir(parents=True, exist_ok=True)
    fetch_census.main(str(RAW / "census" / "spc_secondary.csv"))  # 2 GB stream, several minutes
