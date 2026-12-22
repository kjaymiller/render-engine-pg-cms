# Changelog

All notable changes to this project are documented here. The format is based on
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and this project uses
[CalVer](https://calver.org/) (`YYYY.MINOR.PATCH`) versioning derived from git
tags via setuptools-scm. Releases prior to `2026.7.10` are recorded only as git
tags / GitHub releases.

## [Unreleased]

## [2026.12.2] - 2026-12-22

### Fixed
- Mastodon image uploads and posts retry brief outages (429/5xx and dropped
  connections) up to twice. Posts carry an `Idempotency-Key`, so a retry can't
  publish a duplicate.
- When only one network succeeds, the editor shows a warning that leads with
  the failure instead of a green success message. Mastodon errors are short and
  readable rather than raw HTML.

## [2026.12.1] - 2026-12-20

### Changed
- Content is stored as markdown files under `CONTENT_PATH`; the CMS no longer
  uses PostgreSQL. The database diagnostics and migrations were removed.

## [2026.12.0] - 2026-12-12

### Changed
- Removed the built-in `notes` content type from defaults, templates, the
  browser extension, and diagnostics. The home timeline now includes only
  `microblog` and `blog`; other configured content types still get `/c/<name>`
  list/edit pages.
- Updated the docs-site builder and `mise run docs` to use the new
  render-engine project API (`docs-site/build.py`) after the `render-engine[cli]`
  extra was removed upstream.

### Added
- `mise run timing` runs `scripts/timing_diagnostic.py` against the real
  database and reports, per page shape, the time spent on connection
  establishment / TLS handshake vs the counts and list queries vs the total
  render (median/min/max over `--repeat` passes). It reuses the app's own
  `db` helpers (like `mise run explain`), so the measured reads can't drift
  from the routes, and it prints an attribution line naming the dominant
  phase so a TTFB spike can be pinned on connect or on query/network transit.

## [2026.11.0] - 2026-11-07

Performance release. Measured against the real (remote, Aiven) database, every
query ran in well under a millisecond — the felt slowness was network
round-trips and payload size. This release attacks both.

### Changed
- List and timeline reads no longer ship every post's full markdown body.
  `content` is truncated in SQL for bounded pages and dropped entirely for
  views that render no body (blog/notes timeline cards, plain-table list
  views). Tunable via `LIST_EXCERPT_CHARS`; internal/unbounded reads still
  get complete rows. On the live site `/c/microblog` fell from ~1.5 MB to
  ~79 KB and `/c/blog` from ~459 KB to ~45 KB.
- The timeline status tabs are one `UNION ALL` query instead of one `COUNT`
  per content type, and a page render shares a single database connection
  across its counts and list reads (the TLS handshake to a remote DB is
  ~200ms). `/` dropped from ~20 round-trips across 4+ connections to 4-7
  across one.
- The timeline is flatter: rail dots, pill badges, gradients, and hover
  lift removed in favour of a plain rule and cards.

### Added
- Every response carries an `X-Process-Time` header (milliseconds). Set
  `SLOW_REQUEST_MS` to also log requests at or above that threshold.
- `mise run explain` runs `EXPLAIN ANALYZE` against the real list/timeline
  statements (the diagnostic reuses `db.build_list_query`, so it can't
  drift from the app).

## [2026.8.0] - 2026-08-03

### Added
- The content editor keeps markdown reference-link definitions in sync. Writing
  `[link]`, `[text][ref]`, or `[text][]` appends a `[ref]:` stub to a
  definition block at the bottom of the content; definitions written elsewhere
  in the body are collected into that block. Renaming or deleting a reference
  drops its definition, and the URL is remembered for the session so retyping
  (or fixing a typo in) the reference restores it. Code fences, inline code,
  inline links/images, and task-list markers are ignored.

## [2026.7.10] - 2026-07-26

### Added
- HEIC/HEIF upload support. Uploaded iPhone photos are now decoded via
  `pillow-heif` and transcoded to WebP through the existing optimize pipeline
  (downscale to 2200px, strip EXIF/GPS). The raw HEIC is never stored — if a
  file fails to decode, it falls through to the blob-storage content-type
  allow-list and is rejected rather than persisted.

### Changed
- `image_optimize` now emits WebP (not JPEG) for opaque HEIC/HEIF sources;
  existing WebP uploads still stay WebP, and other opaque images (JPEG/PNG)
  continue to encode to JPEG.
