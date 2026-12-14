"""Stream the 2GB long-format school census file and keep only the rows we need
(state-funded secondary schools; every breakdown except single year of age)."""
import csv, io, sys, urllib.request

URL = "https://content.explore-education-statistics.service.gov.uk/api/data-set-files/7e8c04bd-24eb-49ca-b403-76e829ac3b9e/download"
KEEP = ["time_period", "school_urn", "school_laestab", "school_name", "phase_type_grouping",
        "attendance_pattern", "sex", "breakdown_topic", "breakdown", "pupil_count", "pupil_percent"]

def main(out_path):
    resp = urllib.request.urlopen(URL, timeout=120)
    reader = csv.reader(io.TextIOWrapper(resp, encoding="utf-8-sig", newline=""))
    header = next(reader)
    idx = [header.index(c) for c in KEEP]
    i_phase, i_topic = header.index("phase_type_grouping"), header.index("breakdown_topic")
    n = kept = 0
    with open(out_path, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(KEEP)
        for row in reader:
            n += 1
            if "secondary" in row[i_phase].lower() and row[i_topic] != "Age":
                w.writerow([row[i] for i in idx])
                kept += 1
            if n % 500000 == 0:
                print(n, kept, flush=True)
    print("done", n, kept)

if __name__ == "__main__":
    main(sys.argv[1])
