---
title: "Content-type configuration"
description: "How the CMS maps content types to directories and edit-form fields."
---

# Content-type configuration

The CMS is file-backed. A content type is a name, a directory under `CONTENT_PATH`, and an ordered list of fields for the edit form.

## Defaults

| Name        | `path`        | `fields` |
| ----------- | ------------- | -------- |
| `blog`      | `.` (content root) | `slug`, `title`, `content`, `description`, `external_link`, `image_url`, `date` |
| `microblog` | `microblog`   | `slug`, `content`, `external_link`, `image_url`, `date` |
| `notes`     | `notes`       | `slug`, `title`, `content`, `date` |

All three default types have `has_tags = true`.

## Overriding

### `CONTENT_TYPES` env var

A JSON object keyed by type name:

```json
{
  "blog": {
    "path": ".",
    "fields": ["slug", "title", "content", "description", "external_link", "image_url", "date"],
    "has_tags": true
  }
}
```

### Site `pyproject.toml`

Point `SITE_PYPROJECT` at the site's `pyproject.toml` and add:

```toml
[tool.render-engine.cms]
content_path = "content"

[tool.render-engine.cms.content_types.blog]
path = "."
fields = ["slug", "title", "content", "description", "external_link", "image_url", "date"]
has_tags = true
```

`content_path` is resolved relative to the pyproject file when `CONTENT_PATH` is not set.

## Field rendering rules

Input type per field name (decided in `templates/edit.html`):

| Field name                  | Input                                       |
| --------------------------- | ------------------------------------------- |
| `content`                   | `<textarea>` + drag/drop image upload       |
| `description`               | Short `<textarea>`                          |
| `date`                      | `datetime-local` + "Now" button             |
| `slug`                      | `<input>` + AI "Suggest" button             |
| `title` / `name`            | `<input>`, auto-slugifies into `slug`       |
| `image_url`                 | `<input type="url">` + drag/drop upload     |
| `image_alt`                 | `<textarea>` for screen-reader / social alt |
| `external_link`, `url`      | `<input type="url">`                        |
| `latitude`, `longitude`     | `<input type="number">`                     |
| `location`                  | `<input>` + "Look up" geocode (OSM)         |
| anything else               | plain `<input type="text">`                 |

Tags get a comma-separated `<input>` plus AI "Suggest" + chip-toggle UI when `has_tags` is true.

## Storage format

Each record is a markdown file. Frontmatter holds the metadata; the body is the `content` field:

```markdown
---
title: Hello
slug: hello
date: 2026-01-01 09:00:00
tags:
- python
---

Post body in markdown.
```

Unknown frontmatter keys are preserved on save, so fields the CMS doesn't render (e.g. `agent`, `show_hero`) survive an edit.

## Timeline membership

Only `microblog` and `blog` show on the home timeline. Other types still get `/c/<name>` list/edit pages. Edit `TIMELINE_TYPES` in `main.py` to change.