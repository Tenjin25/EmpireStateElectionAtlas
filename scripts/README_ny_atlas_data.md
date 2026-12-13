# NY election data pipeline

The app reads pretty printed JSON from `data/contests` and the
`data/district_contests*` directories. County totals are nested inside each
contest JSON. It does not read `data/county_contests`.

| Election year | Input | Current statewide contests | Spatial treatment |
| --- | --- | --- | --- |
| 2008, 2012 | `dra_election_data_ny_v08.zip` | President | DRA results on 2020 Census VTDs; VTD area split to districts |
| 2010 | `nyboe_2010/*.csv` | Governor, two US Senate races, Attorney General, Comptroller | Certified county results only |
| 2016 | `ny_2016_gen_2020_blocks.zip` | President, US Senate | Source precinct votes allocated to 2020 blocks |
| 2018 | `ny_2018_gen_2020_blocks.zip` | Governor, US Senate, Attorney General, Comptroller | Source precinct votes allocated to 2020 blocks |
| 2020 | `ny_2020_gen_2020_blocks.zip` | President | Source precinct votes allocated to 2020 blocks |
| 2022 | `ny_2022_gen_prec.zip`; `nyboe_certified/2022_general_county.csv` | Governor, US Senate, Attorney General, Comptroller; US House, State Assembly, State Senate | Statewide races bridged to VTD20; district races use direct certified totals |
| 2024 | `ny_2024_gen_2020_blocks_csv.zip`; `nyboe_certified/2024_all_elections_county.csv` | President, US Senate, US House, State Assembly, State Senate | Block allocation for VTD views; direct certified district races on their own layers |
| 2026 | `2026 GE Accessible Results CERTIFIED 12092026.xlsx` | Governor, Attorney General, Comptroller; US House, State Assembly, State Senate | Certified statewide county returns and direct district returns |

Historical OpenElections county CSVs add 14 more county-view contests:

| Year | County-view contests |
| --- | --- |
| 2000 | President, US Senate |
| 2002 | Governor, Attorney General, Comptroller |
| 2004 | President, US Senate |
| 2006 | Governor, US Senate, Attorney General, Comptroller |
| 2014 | Governor, Attorney General, Comptroller |

Rebuild those with `python scripts/build_ny_openelections_county_slices.py`.

The DRA archive supplies 2008 and 2012 presidential votes for all 14,191
New York VTD20s and all 62 counties. Rebuild these slices with
`python scripts/build_ny_dra_presidential_slices.py`. The 2012 source reports
Democratic and Republican votes only; its `Total` is exactly their sum. The
contest manifest records its two-party coverage. The 2008 source includes 97,015 other
votes. DRA's archive is CC BY-SA 4.0 with a no-sale condition; the packaged
license identifies the 2008 and 2012 providers.

The 2010 county CSVs are exports from the New York State Board of Elections
contest pages. Rebuild with `python scripts/build_nyboe_2010_county_slices.py`.
Fusion ballot lines are combined by candidate. Blank and void ballots are
excluded; scattering votes are counted as other. The full-term and unexpired
term US Senate contests are separate rows in the picker. The builder verifies
each county's cast-vote sum against the source's ballot total.
The script combines fusion ballot lines by candidate name, excludes ballot
counters and summary rows, and writes a coverage audit to
`data/reports/ny_openelections_historical_coverage.csv`. These contests appear
only in the county view because their source files do not provide a verified
statewide precinct-to-VTD bridge. The older one- or two-county precinct CSVs
are not presented as statewide. The 2012 precinct CSV has only 54 counties for
President and 57 for US Senate, and its raw sums exceed published statewide
totals; it needs a source-specific audit before inclusion. The 2014 precinct
CSV also overcounts, so the builder uses the separate 2014 county CSV instead.

The block-year builder places each block in one VTD and one district per line
plan. For source files with fractional block votes, it rounds within each county
using largest remainders so VTD, district, and county totals agree. The 2022
builder uses the source's district fields for 2022 lines. It estimates 2024
line results through the precinct-to-VTD and VTD-to-district area bridges.

Rebuild from the project root:

```text
python scripts/build_ny_2022_precinct_vtd_bridge.py
python scripts/build_ny_block_atlas_slices.py
python scripts/build_ny_2022_precinct_atlas_slices.py
python scripts/build_ny_openelections_county_slices.py
python scripts/build_ny_dra_presidential_slices.py
python scripts/build_nyboe_2010_county_slices.py
python scripts/build_nyboe_2022_2024_district_slices.py
python scripts/build_ny_2026_legislative_slices.py
python scripts/build_ny_2026_county_slices.py
```

The 2022 bridge applies the 1% overlap rule. One source precinct with zero
votes has no VTD overlap; all votes in the selected contests are mapped. The
outputs include all 62 counties. These source-file totals are not assumed to
equal certified statewide totals. The 2024 major-candidate comparison is in
`data/reports/ny_2024_block_vs_certified.csv`.

The 2022 and 2024 NYSBOE CSVs are county-detail exports from the official
[past-election search](https://results.elections.ny.gov/search). The district
builder sums fusion ballot lines by candidate and checks cast votes plus blank
and void ballots against each county portion's reported total. It writes direct
US House, Assembly, and Senate district results with actual candidate names.
The 2024 VTD views still use the block-allocated file; the district-office
layers use the certified district returns. Since Senate boundaries did not
change in 2024, its 2024 and 2026 direct results are also included with the
2022-line district manifest.

For district geometry, 2022 uses the 2022 congressional, Assembly, and Senate
maps. Congress and Assembly changed for the 2024 election; Senate continues
to use its 2022 map. The 2026 district contests use those same latest maps.
The 2026 workbook provides certified results for all 26 congressional, 150
Assembly, and 63 Senate districts, with county portions. It does not provide
statewide precinct returns, so its statewide contest slices have county rows
and district results, without a VTD allocation.
The same workbook supplies certified county results for Governor, Attorney
General, and Comptroller. Those appear in the Counties layer; their fusion
ballot lines are combined by candidate and county ballot totals are checked.
