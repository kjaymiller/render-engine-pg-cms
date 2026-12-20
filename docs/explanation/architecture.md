---
title: "Architecture"
description: "How the file-backed CMS is put together."
---

# Architecture

The CMS is a single FastAPI process. It owns no database and no schema. Content is read from and written to markdown files with YAML frontmatter under the site's `content` directory.

## The content path is the source of truth

`CONTENT_PATH` points at the render-engine site's content directory. Each content type maps to a subdirectory (the `blog` type uses the content root). A record's `id` is its filename stem, and its public URL slug lives in the frontmatter `slug` field.

This keeps the CMS and the static build in lockstep: the same files the CMS edits are the files render-engine renders. There is no import/export step and no second copy of the content to drift.

The trade-off is that the CMS no longer infers form fields from SQL. Content types are declared in `config.py` (defaults for `blog`, `microblog`, and `notes`) and can be overridden with the `CONTENT_TYPES` env var or a `[tool.render-engine.cms.content_types]` table in the site's `pyproject.toml`.

## What lives where

| File                                  | Purpose                                                |
| ------------------------------------- | ------------------------------------------------------ |
| `src/render_engine_pg_cms/main.py`    | FastAPI app + every browser-facing route              |
| `src/render_engine_pg_cms/api.py`     | JSON REST API under `/api/v1` (bearer-token auth)     |
| `src/render_engine_pg_cms/config.py`  | Env loading + content-type definitions                |
| `src/render_engine_pg_cms/db.py`      | Markdown-file content store (same API as the old SQL layer) |
| `src/render_engine_pg_cms/webmention.py` | webmention.io client + sync loop                    |
| `src/render_engine_pg_cms/azure_blob.py` | Azure upload + URL builder                         |
| `src/render_engine_pg_cms/image_optimize.py` | Pillow resize + re-encode                       |
| `src/render_engine_pg_cms/llm.py`     | Chat-completions-compatible LLM client (slug/description) |
| `src/render_engine_pg_cms/mastodon.py`/`bluesky.py` | API clients for syndication          |
| `src/render_engine_pg_cms/github.py`  | `workflow_dispatch` trigger                            |
| `src/render_engine_pg_cms/templates/` | Jinja2 views                                           |
| `src/render_engine_pg_cms/static/`    | Hand-written, themed CSS                               |

## No auth

Every route — including `/api/upload` — is unauthenticated. The CMS is meant to run on localhost, or behind a private network like Tailscale. Adding auth would be a real project; the current model assumes the network already gates access.

## Image uploads

Three reasons every upload is optimized server-side:

1. **EXIF GPS leaks.** Stripping all metadata at the boundary means a casually-dropped phone photo doesn't expose your home location.
2. **Bandwidth.** A 5MB ProRAW becomes a 180KB WebP without a visible quality drop at typical web sizes.
3. **Cache forever.** Every blob has a UUID-suffixed name and `Cache-Control: public, max-age=31536000, immutable`. New uploads never invalidate anything because they have new URLs.

The `MAX_DECODE_PIXELS = 100_000_000` ceiling exists so a weaponized PNG with absurd dimensions can't blow up Pillow's memory — anything bigger passes through without decoding.

## Why FastAPI + Jinja and not a SPA

The CMS is a tool used by one person, locally, on a fast network. The thing being optimized is *time to ship a post*, not interaction polish. Server-rendered Jinja with progressive enhancement (drag-drop, AI buttons, live webmention progress, modal syndication) hits that sweet spot — every page is a static HTML response with a sprinkle of JS, no build step, no API contract to maintain between front and back.

## Background loops

Two background tasks run in the FastAPI lifespan:

- **Webmention auto-sync** (`_webmention_sync_loop`) — see [explanation/webmention-pipeline.md](webmention-pipeline.md).
- **Auto-publish debouncer** — per-record `asyncio.Task` cancelled and re-scheduled on each save. See [explanation/publishing-model.md](publishing-model.md).

Both are deliberately simple: no Celery, no Redis, no external queue. Restarting the process loses any in-flight debounce timer, but a re-save re-arms it.