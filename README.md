# School mapper

A data-driven shortlist of state secondary schools in England: a ranked table, a map and a
per-school detail view, with weights you can change.

- `site/` is the tool: a static page (`index.html`) plus the built data in `site/data/`.
  Serve it with any static server (`python3 -m http.server -d site`) or GitHub Pages.
- `pipeline/fetch.py` downloads the raw open data into `data/raw/` (not committed).
- `pipeline/fetch_transit.py` looks up public transport times from each nearby school to one
  reference point (TfL journey planner) and caches them in `data/derived/transit.csv`.
- `pipeline/build.py` joins it, fits the adjustment models and writes `site/data/`.
- `site/data/schools.csv` is the same data as a flat file for spreadsheets.

```bash
pip install pandas numpy openpyxl
python3 pipeline/fetch.py
python3 pipeline/build.py
python3 pipeline/fetch_transit.py   # optional; then run build.py again
python3 -m http.server -d site 8000
```

## What is measured

| Measure | Source | Notes |
|---|---|---|
| Adjusted progress (`va`) | DfE KS4 results 2024 to 2026; FFT Education Datalab 2023 | Grades per subject above or below schools with similar pupils. See below. |
| GCSE results | DfE KS4 performance | Attainment 8, three-year average; grade 5+ in English and maths. |
| Sixth form (`al_va`) | DfE 16 to 18 performance, 2023/24 and 2024/25 | A-level value added: grades per A level above or below students nationally with the same GCSE results. Student-weighted two-year mean. |
| Ofsted | Ofsted management information | Old overall grades, post-2024 sub-grades and 2025 report cards mapped to one rough 0 to 1 scale. |
| Mixed-heritage pupils, ethnic mix | DfE school census, January 2026 | Whole-school shares. The page can count White and Black Caribbean pupils alone or all four mixed groups. |
| Area context | Census 2021 (TS021); 2016 EU referendum | District share of mixed-heritage residents; Remain share as a blunt proxy for social attitudes. |
| Distance | GIAS coordinates | Straight line from a postcode district centroid. |
| Travel time (`pt`) | TfL journey planner | Fastest public transport journey from the school to the reference point, leaving 16:30 on a weekday. Schools within 45 km only. The reference is a district-level point, not an address. |

The score is a weighted average of national percentile ranks (among schools with Year 7 entry).

## Private schools

`site/data/private.json` lists independent schools with A-level results. They are shown as an
optional, unranked overlay. Their GCSE-stage figures are unusable (IGCSEs are not counted in the
performance tables) and no pupil background data is published for them, so adjusted progress cannot
be computed. A-level value added is published on the same basis for both sectors, so it is the one
like-for-like comparison. It controls for GCSE grades only, not family background, and covers the
sixth form alone.

## Adjusted progress

Progress 8 already compares each pupil with others who had the same Key Stage 2 results, but it
still tracks intake: schools with fewer disadvantaged pupils score higher. Two published pieces of
work adjust for this with pupil-level data: FFT Education Datalab's *Contextualised Progress 8* and
the *Fairer Schools Index* (Northern Powerhouse Partnership with the University of Bristol).
Datalab published school-level scores for 2023, which are used here directly.

For later years this repo fits its own school-level model (weighted least squares, weight = cohort
size). The outcome is regressed on: share of disadvantaged pupils (with a squared term), share with
a first language other than English, share of girls, share with SEN, 15 ethnic-group shares, the
interactions disadvantage x White British and disadvantage x EAL, and prior attainment. The
residual is the adjusted score.

- **2024**: outcome is Progress 8; prior attainment is the cohort's mean KS2 score. R² 0.50
  (cross-validated 0.49).
- **2025, 2026**: no Progress 8 exists, because these cohorts' KS2 tests were cancelled in 2020 and
  2021. The outcome is Attainment 8 / 10, and the school's 2024 intake profile (mean KS2, share of
  high and low prior attainers) stands in for prior attainment. R² about 0.80.

The composite weights 2023 (Datalab) 0.20, 2024 0.30, 2025 0.25, 2026 0.25 over the years
available, and needs at least two.

Checks (printed by `build.py`, stored in `site/data/meta.json`):

- 2024 adjusted score vs Datalab's independent 2023 score: r = 0.77. For comparison, raw Progress 8
  2023 vs 2024 is r = 0.90, and Datalab's own adjustment correlates 0.79 with raw Progress 8.
- 2024 Progress-8-based vs Attainment-8-based adjustment: r = 0.98.
- 2025 vs 2026 adjusted scores: r = 0.80.

## Limits

- School-level, not pupil-level. Ethnic shares are whole-school and partly act as proxies for
  neighbourhood affluence. Nothing here sees family income above the free-school-meals line,
  parental education or tutoring. Differences under about 0.2 are noise.
- 2025/26 results are provisional.
- No national dataset says how close you must live to get a place. Check each council's admissions
  booklet for the last distance offered.
- Many Ofsted grades are old; the inspection year is shown everywhere.
