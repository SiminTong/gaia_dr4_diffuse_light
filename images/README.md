# Gaia DR4 quick-look images

Put the Gaia PNGs here (sub-folders are fine). File names must contain the Gaia DR4
`source_id`, e.g. `SrcId40063115637279744.png` or `SrcId40063115637279744_0012.png`.
The build script matches the longest `source_id` from `data/sources.csv` that starts a run
of digits in the name, so trailing numbers are fine. A source can have several images.
