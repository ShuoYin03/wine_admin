# WineAdmin

## Data the auction sites do not publish

Empty fields below are the source site's gap, not a crawler bug. Do not report them as problems or try to "fix" them.

- **Wineauctioneer**: no estimates on any lot page (low/high estimate is always empty).
- **Baghera**: most auctions have no "Sale results" PDF on the catalogue page, and lot pages show only the estimate, so those lots have no end price or sold flag. Only about 20 of 173 auctions publish results.
- **Bonhams**: lots with API status `BI` (bought in) have hammer price 0, so end price stays empty.
- **Bonhams**: lots with API status `CS` carry a hammer price in the API, but the lot page shows only the estimate and no "Sold for" line (checked 25389/428 against sold lot 25389/427). Bonhams publishes no definition of `CS`.
- **Tajan**: unsold lots show no result on the site, so end price stays empty.
- **Zachys**: lot pages show only the whole auction's start and end time, not the day a lot sold, so sold date stays empty (user decision, 2026-12-03).
- **Wineauctioneer**: older lot pages have no Region/Country fields; country is filled from LWIN where the title matches.

Lot names are the site's own titles. Estimate text inside a Tajan title (e.g. "€305-340") is part of that title, not pollution.
