# School mapper

A data-driven shortlist of state secondary schools in England: a ranked table, a map and a
per-school detail view, with weights you can change.

- `docs/` is the tool: a static page (`index.html`) plus the built data in `docs/data/`.
  It is laid out for GitHub Pages (Settings > Pages > Deploy from a branch > `/docs`), and any
  static server works (`python3 -m http.server -d docs`).
- `pipeline/fetch.py` downloads the raw open data into `data/raw/` (not committed).
- `pipeline/build.py` joins it, fits the adjustment models and writes `docs/data/`.
- `docs/data/schools.csv` is the same data as a flat file for spreadsheets.

```bash
pip install pandas numpy openpyxl
python3 pipeline/fetch.py
python3 pipeline/build.py
python3 -m http.server -d docs 8000
```

## Settings in the address

The page keeps its settings in the query string, so a view can be bookmarked or shared. Anything
left out takes its default.

| Parameter | Meaning | Example |
|---|---|---|
| `from` | Postcode to measure from: a full postcode, or just the district | `from=M202RN`, `from=M20` |
| `within` | Radius in km (10, 20, 35, 60, 100, 160), `all`, or a public transport limit (30, 45, 60 or 75 minutes) | `within=20`, `within=60min` |
| `va`, `gcse`, `sixth`, `ofsted`, `mix`, `near` | Weights, 0 to 10 | `va=5&mix=3` |
| `remain` | Weight, 1 to 10, on the district's 2016 Remain vote. It describes the area, not the school, so it has no slider unless the address includes it | `remain=1` |
| `mixby` | What the ethnic mix weight measures: `diversity` (default), `mixed`, or one group such as `mwbc`, `ind`, `bc` | `mixby=mixed` |
| `types` | School types to include, comma separated: `mixed`, `boys`, `girls`, `grammar`, `christian`, `catholic`, `otherfaith`, `small`, `private` | `types=mixed,boys,grammar` |
| `school` | URN of the school to open | `school=137181` |

A full postcode is turned into coordinates in the browser by postcodes.io; a district uses the
centre of its schools' postcodes. Public transport times are not stored. On request the browser asks the TfL journey planner
(London and the home counties) for the journey from each nearby school to that point, leaving at 16:30 on a weekday, and keeps the answers in local storage.

## What is measured

| Measure | Source | Notes |
|---|---|---|
| Adjusted progress (`va`) | DfE KS4 results 2024 to 2026; FFT Education Datalab 2023 | Grades per subject above or below schools with similar pupils. See below. |
| GCSE results | DfE KS4 performance | Attainment 8, three-year average; grade 5+ in English and maths. |
| Sixth form (`al_va`) | DfE 16 to 18 performance, 2023/24 and 2024/25 | A-level value added: grades per A level above or below students nationally with the same GCSE results. Student-weighted two-year mean. Weight starts at zero; when weighted, a school with no sixth-form figure counts as average. |
| Ofsted | Ofsted management information | Old overall grades, post-2024 sub-grades and 2025 report cards mapped to one rough 0 to 1 scale. |
| Progress by pupil group | DfE KS4 performance data, 2024 | Official Progress 8 for low, middle and high prior attainers, and for disadvantaged and other pupils (`p8lpa_24`, `p8mpa_24`, `p8hpa_24`, `p8dis_24`, `p8nondis_24`). Shown in the school panel, not scored: one year only, small groups, not adjusted for background. |
| Who stays to Year 11 | DfE school census, January 2022, 2025 and 2026; DfE suspensions and permanent exclusions, 2022/23 to 2024/25 | Size of the 2026 GCSE year group in Year 7, Year 10 and Year 11 (`st_y7`, `st_y10`, `st_y11`, `st_ch` % change; `st_prev` for the 2025 group from Year 8). Permanent exclusions (`ex_pe`, `ex_pe_rate` per 100 pupils a year) and share of pupils suspended at least once in a year (`ex_susp`). Shown in the school panel, not scored. Census counts are net of arrivals. |
| Ethnic mix | DfE school census, January 2026 | Whole-school shares. Measured as diversity (the chance two pupils picked at random are from different broad groups) or as the share of pupils from one group. Weight starts at zero. |
| Area context | Census 2021 (TS021); 2016 EU referendum | District share of mixed-heritage residents; district Remain share. The Remain share is only weighted when the address includes `remain=`. |
| Distance | GIAS coordinates | Straight line from a postcode district centroid. |
| Travel time | TfL journey planner, queried from the browser | Fastest public transport journey from the school to the centre of the chosen district, leaving 16:30 on a weekday. |

The score is a weighted average of national percentile ranks (among schools with Year 7 entry).

## Admissions and catchment

The DfE publishes, for every school, how many families put it first and how many places were
offered (`ad_f1`, `ad_off`). No national dataset records the last distance offered, so the page
draws one of two things round the selected school.

**Published distance** (`pub_km`, `pub_year`; `pub_km_max` where the school admits by ability
band). `pipeline/catchment_calibration.csv` holds the last distance offered that councils have
published: 42 schools in Leeds, Haringey and Lewisham (2026 entry) and Greenwich (2025 entry).
Where a school is in that file, the page shows the council's figure and no estimate. Adding a
council's figures to the file is the most useful improvement anyone can make.

**Estimate** (`catch`, km), for every other school:

- **Floor**: the radius that would fill the school if every nearby child took a place, from the
  Year 7 offers of the eight nearest schools (single-sex schools draw on half the children).
- **Reach** = a x floor x (first preferences per place)^b, fitted to the 31 published distances
  where one distance decided the last place. The fit gives a = 1.67, b = -0.75.

Tested on each school in turn with that school left out of the fit, the estimate is typically
30% out, within a factor of 1.5 for 74% of schools and a factor of 2 for 87%, and at worst 3.1
times out. The worst case shows the weakness: Ark Greenwich drew 2.6 first preferences per place,
many from families living too far away to get in, so the estimate was 0.4 km against a published
1.32 km. Treat the estimate as a guide to which schools are worth checking, not as a boundary.

No estimate is given for grammar, faith or all-through schools, or for schools that offered a
place to every applicant (identified by offers to children who had not named the school). The
estimate cannot see siblings, lotteries, ability banding or feeder schools.

## Private schools

`docs/data/private.json` lists independent schools with A-level results. They are shown as an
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

Checks (printed by `build.py`, stored in `docs/data/meta.json`):

- 2024 adjusted score vs Datalab's independent 2023 score: r = 0.77. For comparison, raw Progress 8
  2023 vs 2024 is r = 0.90, and Datalab's own adjustment correlates 0.79 with raw Progress 8.
- 2024 Progress-8-based vs Attainment-8-based adjustment: r = 0.98.
- 2025 vs 2026 adjusted scores: r = 0.80.

## Limits

- School-level, not pupil-level. Ethnic shares are whole-school and partly act as proxies for
  neighbourhood affluence. Nothing here sees family income above the free-school-meals line,
  parental education or tutoring. Differences under about 0.2 are noise.
- 2025/26 results are provisional.
- No national dataset says how close you must live to get a place. Outside the four councils
  whose published distances are included, the catchment shown is a rough estimate; check each
  council's admissions booklet for the last distance offered.
- Many Ofsted grades are old; the inspection year is shown everywhere.
