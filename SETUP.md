# Daily preprints widget for a Pixel phone

This replaces the Google Discover feed (the swipe-right page) with a home-screen widget showing new preprints.

## What's included

`preprints.opml` holds 10 feeds in 4 folders:

| Folder | Feeds |
|---|---|
| Cancer | bioRxiv Cancer Biology, medRxiv Oncology |
| Genomics, single-cell & spatial | bioRxiv Genomics, medRxiv Genetic & Genomic Medicine |
| Computational & ML biology | bioRxiv Bioinformatics, bioRxiv Systems Biology, arXiv q-bio (GN/QM/CB), arXiv keyword search (single-cell, scRNA-seq, spatial transcriptomics, DNA methylation, chromatin, cancer, tumor, genomics in q-bio / cs.LG / stat.ML) |
| Epigenetics & chromatin | bioRxiv Genetics, bioRxiv Molecular Biology |

Each bioRxiv/medRxiv feed lists that subject's 30 newest preprints, about 2–3 days' worth, so a reader that syncs a few times a day won't miss any.
The arXiv q-bio feed is empty at weekends because arXiv doesn't announce new papers then.

## Phone setup (about 5 minutes)

1. **Turn off Discover.** Long-press an empty spot on the home screen → **Home settings** → switch off **Swipe to access Google app**.
2. **Install FeedFlow** from the Play Store. It's a free, open-source RSS reader with a scrollable home-screen widget.
3. **Get `preprints.opml` onto the phone.** Open this folder in the OneDrive app and download the file, or email it to yourself.
4. **Import it.** In FeedFlow: **Settings → Import feeds from OPML** and pick the file.
5. **Turn on background sync** in FeedFlow's settings. The widget only refreshes if sync is on (about every 30 minutes).
6. **Add the widget.** Long-press the home screen → **Widgets** → **FeedFlow**, drag it onto your first home-screen page and resize it to fill the page.

## Adjusting

- **Too many papers?** Delete feeds in FeedFlow, or use its keyword filter to hide titles you don't want.
- **Add a bioRxiv subject:** `https://connect.biorxiv.org/biorxiv_xml.php?subject=NAME`. Use lowercase with underscores, e.g. `cell_biology`, `immunology`, `neuroscience`, `developmental_biology`. Join several subjects with `+`.
- **Add a medRxiv subject:** `https://connect.medrxiv.org/medrxiv_xml.php?subject=NAME`, e.g. `epidemiology`, `pathology`.
- **Change the arXiv keywords:** edit the `abs:"..."` terms in the last arXiv feed URL.

## Keyword-filtered feed (recommended)

The subject feeds give you everything in a field. The keyword feed gives you only the papers that match your topics, from bioRxiv, medRxiv, and (via Europe PMC) Research Square, Preprints.org, SSRN and other servers. Once it's running, you can remove the subject feeds and keep just this one.

How it works: `build_feed.py` runs on GitHub Actions twice a day (05:30 and 17:30 UTC). It reads `config.toml`, checks the last 3 days of new preprints, scores each one against your topics, and publishes the results to GitHub Pages:

| URL | What |
|---|---|
| `https://wanglab-ci.github.io/preprint-feed/feed.xml` | All topics: add this to FeedFlow |
| `https://wanglab-ci.github.io/preprint-feed/<topic>.xml` | One feed per topic, e.g. `single-cell-spatial.xml` |
| `https://wanglab-ci.github.io/preprint-feed/` | Phone-friendly page with topic filter buttons and abstracts |

Titles are shown as published; to prefix each with its topic (e.g. `[Single-cell] ...`), set `tag_titles = true` in `config.toml`. A paper stays in the feed for 7 days.

**Changing topics:** edit `config.toml` on github.com (open the file and click the pencil icon). The feed rebuilds within a couple of minutes. The comments in the file explain how matching works: `*` wildcards, `require_any`, `min_score`, and following named authors.

**Too many or too few papers:** raise `min_score` to 3 or 4 for stricter matching, or lower it to 1 for anything that mentions a keyword.

**Run it yourself:** `python build_feed.py` writes the same files to `docs/` (Python 3.11+, no packages needed).
