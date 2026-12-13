# Empire State Election Atlas

An interactive New York election atlas with county, 2020 Census VTD, congressional, State Assembly, and State Senate views.

Open `index.html` through a local HTTP server or a static site host. The repository includes the generated JSON, crosswalks, and GeoJSON needed by the current site. Source archives and workbooks used to build those outputs are kept separately from this published repository. The data pipeline and source notes are in [scripts/README_ny_atlas_data.md](scripts/README_ny_atlas_data.md).

The 2022, 2024, and 2026 congressional and legislative layers use certified district returns. The latest lines are the 2024 congressional and Assembly maps and the unchanged 2022 Senate map. The 2026 statewide contest view uses county totals because statewide precinct results are not available in the source workbook.

US House contests appear on the congressional layer, Assembly contests on the Assembly layer, and State Senate contests on the Senate layer. The 2024 House and Assembly races use their 2024 boundaries; the Senate's 2024 and 2026 races use its unchanged 2022 boundaries.

The Counties layer includes certified 2026 Governor, Attorney General, and Comptroller results. The contest picker shows office and year without coverage tags; source and coverage details remain in each contest JSON.
