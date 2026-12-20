---
title: "Add a new content type"
description: "Expose another directory of markdown files as a content type in the CMS."
---

# Add a new content type

The CMS reads content types from its own defaults plus optional overrides — there's no database schema involved. A content type is a name, a directory under `CONTENT_PATH`, and the fields shown in the edit form.

## Steps

1. **Create the directory** under the site's content path (or use `.` for the content root):

   ```bash
   mkdir -p /path/to/site/content/articles
   ```

2. **Declare the type.** Either set the `CONTENT_TYPES` env var (JSON):

   ```bash
   CONTENT_TYPES='{
     "blog": {"path": ".", "fields": ["slug", "title", "content", "description", "external_link", "image_url", "date"], "has_tags": true},
     "microblog": {"path": "microblog", "fields": ["slug", "content", "external_link", "image_url", "date"], "has_tags": true},
     "notes": {"path": "notes", "fields": ["slug", "title", "content", "date"], "has_tags": true},
     "articles": {"path": "articles", "fields": ["slug", "title", "content", "date"], "has_tags": true}
   }'
   ```

   …or add a `[tool.render-engine.cms.content_types]` table to the site's `pyproject.toml` and point `SITE_PYPROJECT` at it:

   ```toml
   [tool.render-engine.cms.content_types.articles]
   path = "articles"
   fields = ["slug", "title", "content", "date"]
   has_tags = true
   ```

3. **Restart the CMS** — configuration is loaded once on first request. Ctrl-C and `mise run dev` again.

4. **Verify**: the type appears in the masthead nav and at `/c/<name>`. Click **New** to confirm the edit form has the fields you expect.

## What gets derived automatically

- Edit-form fields = the `fields` list, in order.
- Required-by-convention fields: `slug`, `title`, `name`, `content`.
- Tag UI shows when `has_tags` is true. Tags are stored as a `tags` list in frontmatter.
- Field input types are picked by field name — see the [content-type reference](../reference/pyproject-schema.md#field-rendering-rules).

## Showing the type on the home timeline

Only `microblog` and `blog` appear on `/`. Other types get list/edit pages but don't clutter the timeline. To change that, edit `TIMELINE_TYPES` in `src/render_engine_pg_cms/main.py`.