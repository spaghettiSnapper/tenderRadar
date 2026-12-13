# Interview notes: product and business case

Detail in the system design, ADR-0002, ADR-0004 and ADR-0024.

- **"What problem does it solve?"** Small IT suppliers (5 to 50 staff) find out
  about public contracts when the tender is published, which is too late to
  shape it. Tender Radar predicts which contracts are coming up for re-tender
  months ahead, shows how each buyer buys, and flags health risks about the
  incumbent supplier.
- **"Why would anyone use it over the official sites?"** Find a Tender,
  Contracts Finder and Companies House each show one record at a time. None of
  them looks forward, joins the two procurement platforms, resolves supplier
  identity, or puts company health next to a renewal date.
- **"What's the differentiator against paid tools?"** An incumbent weakness
  score: upcoming renewals ranked by Companies House warning signs about the
  current supplier. Renewal alerts are common and cheap; no tool in the
  competitor scan joins them to supplier health.
- **"Why UK-wide IT rather than a region?"** The data said so: only 18% of IT
  awards go to a supplier in the delivery region, and the South West plus
  defence niche was about 6% and under 1% of awards. South West stays as a
  saved view.
- **"What's the biggest risk to the product?"** An end date is a weak predictor
  of a re-tender. Contracts get extended or directly awarded. So predictions
  carry a confidence tier, every run is stored, and the radar is backtested
  for a real hit rate.
