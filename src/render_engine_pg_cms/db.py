"""File-backed content store.

Records are markdown files with YAML frontmatter under ``Config.content_path``.
The public function names mirror the old psycopg layer so the rest of the
CMS (routes, API, syndication, webmentions) keeps working unchanged.

A record's ``id`` is its filename stem, which makes it stable across
restarts and safe to use in URLs.  The frontmatter ``slug`` remains the
public URL slug used by the site.
"""

from __future__ import annotations

import difflib
import logging
import re
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

import frontmatter

from .config import Config, ContentType

log = logging.getLogger(__name__)


class StorageError(RuntimeError):
    """Raised when a content file cannot be read or written."""


class _NullConnection:
    """Stand-in for the old per-request DB connection."""

    def close(self) -> None:
        pass

    def __enter__(self):
        return self

    def __exit__(self, *args) -> bool:
        return False


def page_conn(cfg: Config) -> _NullConnection:
    """Kept for call-site compatibility; file reads need no connection."""
    return _NullConnection()


# Keys that are internal to the CMS and must never be written to frontmatter.
_INTERNAL_KEYS = {"id", "content", "tags", "draft"}
# Preferred frontmatter ordering; remaining keys keep their existing order.
_FIELD_ORDER = [
    "title",
    "slug",
    "date",
    "description",
    "tags",
    "external_link",
    "image_url",
    "mastodon_url",
    "bluesky_url",
    "webmentions_count",
    "webmentions_types",
    "webmentions_synced_at",
    "draft",
    "agent",
    "created_at",
    "updated_at",
]

_SLUG_RE = re.compile(r"[^a-z0-9]+")
_APOSTROPHE_RE = re.compile(r"['\u2019]")


def _utcnow() -> datetime:
    """Naive UTC now (matches the site's timezone-naive frontmatter dates)."""
    return datetime.now(UTC).replace(tzinfo=None)


def _slugify(text: str) -> str:
    slug = _SLUG_RE.sub("-", _APOSTROPHE_RE.sub("", (text or "").lower())).strip("-")
    return slug[:80]


def _type_dir(cfg: Config, ct: ContentType) -> Path:
    root = cfg.content_path.expanduser().resolve()
    path = (root / ct.path).resolve()
    try:
        path.relative_to(root)
    except ValueError:
        raise StorageError(f"Content type {ct.name!r} escapes content path")
    return path


def _iter_paths(cfg: Config, ct: ContentType):
    directory = _type_dir(cfg, ct)
    if not directory.is_dir():
        return
    yield from sorted(directory.glob("*.md"))


def _parse_datetime(value: Any) -> datetime | None:
    if value is None or value == "":
        return None
    if isinstance(value, datetime):
        if value.tzinfo is not None:
            return value.astimezone(UTC).replace(tzinfo=None)
        return value
    if isinstance(value, date):
        return datetime(value.year, value.month, value.day)
    if isinstance(value, str):
        text = value.strip()
        try:
            return _parse_datetime(datetime.fromisoformat(text))
        except ValueError:
            pass
        for fmt in (
            "%Y-%m-%d %H:%M:%S",
            "%Y-%m-%d",
            "%b %d, %Y %H:%M",
            "%B %d, %Y %H:%M",
        ):
            try:
                return datetime.strptime(text, fmt)
            except ValueError:
                continue
    return None


def _load_record(cfg: Config, ct: ContentType, path: Path) -> dict[str, Any]:
    post = frontmatter.load(path)
    meta = dict(post.metadata)
    record: dict[str, Any] = dict(meta)
    record["id"] = path.stem
    record["content"] = post.content or ""
    record["slug"] = str(meta.get("slug") or path.stem)
    record["date"] = _parse_datetime(meta.get("date"))
    record["created_at"] = _parse_datetime(meta.get("created_at"))
    record["updated_at"] = _parse_datetime(meta.get("updated_at"))
    record["draft"] = bool(meta.get("draft", False))

    tags = meta.get("tags") or []
    if isinstance(tags, str):
        tags = [t.strip() for t in tags.split(",") if t.strip()]
    record["tags"] = list(tags)

    # Only surface optional fields when the file actually has them, so
    # editing a post doesn't add empty webmention keys to its frontmatter.
    if "webmentions_count" in meta:
        try:
            record["webmentions_count"] = int(meta.get("webmentions_count") or 0)
        except (TypeError, ValueError):
            record["webmentions_count"] = 0
    if isinstance(meta.get("webmentions_types"), dict):
        record["webmentions_types"] = meta["webmentions_types"]
    if "webmentions_synced_at" in meta:
        record["webmentions_synced_at"] = _parse_datetime(
            meta.get("webmentions_synced_at")
        )
    return record


def _iter_records(cfg: Config, ct: ContentType):
    for path in _iter_paths(cfg, ct):
        try:
            yield _load_record(cfg, ct, path)
        except Exception as exc:  # noqa: BLE001 — one bad file shouldn't 500
            log.warning("skipping unreadable content file %s: %s", path, exc)


def _write_record(
    cfg: Config, ct: ContentType, record: dict[str, Any], path: Path
) -> None:
    metadata: dict[str, Any] = {}
    if path.exists():
        try:
            metadata.update(frontmatter.load(path).metadata)
        except Exception:  # noqa: BLE001 — overwrite an unreadable file
            metadata = {}

    for key in list(metadata):
        if key in _INTERNAL_KEYS:
            metadata.pop(key, None)

    slug = str(record.get("slug") or path.stem)
    for key, value in record.items():
        if key in _INTERNAL_KEYS or key.startswith("_"):
            continue
        if key == "slug":
            continue
        if value is None or value == "":
            metadata.pop(key, None)
        else:
            metadata[key] = value
    metadata["slug"] = slug

    tags = record.get("tags")
    if isinstance(tags, str):
        tags = [t.strip() for t in tags.split(",") if t.strip()]
    if tags:
        metadata["tags"] = list(tags)
    else:
        metadata.pop("tags", None)

    if record.get("draft"):
        metadata["draft"] = True
    else:
        metadata.pop("draft", None)

    ordered: dict[str, Any] = {}
    for key in _FIELD_ORDER:
        if key in metadata:
            ordered[key] = metadata.pop(key)
    ordered.update(metadata)

    post = frontmatter.Post(record.get("content") or "", **ordered)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(frontmatter.dumps(post, sort_keys=False) + "\n", encoding="utf-8")


def _path_for_id(cfg: Config, ct: ContentType, record_id: str) -> Path:
    # ids are filename stems; reject anything that could escape the directory.
    if not record_id or Path(record_id).name != record_id:
        raise StorageError(f"Invalid record id: {record_id!r}")
    return _type_dir(cfg, ct) / f"{record_id}.md"


def _matches_status(record: dict, status: str) -> bool:
    if status in ("all", ""):
        return True
    draft = bool(record.get("draft"))
    published_at = record.get("date")
    now = _utcnow()
    if status == "drafts":
        return draft
    if status == "scheduled":
        return not draft and published_at is not None and published_at > now
    if status == "published":
        return not draft and (published_at is None or published_at <= now)
    return True


def _sort_key(record: dict) -> tuple:
    value = record.get("date")
    return (value is not None, value or datetime.min, str(record.get("id") or ""))


def _status_counts(records: list[dict]) -> dict[str, int]:
    return {
        "all": len(records),
        "published": sum(1 for r in records if _matches_status(r, "published")),
        "drafts": sum(1 for r in records if _matches_status(r, "drafts")),
        "scheduled": sum(1 for r in records if _matches_status(r, "scheduled")),
    }


def _apply_excerpt(record: dict, excerpt_chars: int | None, omit_content: bool) -> dict:
    record = dict(record)
    content = record.get("content") or ""
    if omit_content:
        record["content"] = ""
        record["_truncated"] = bool(content)
    elif excerpt_chars is not None and len(content) > excerpt_chars:
        record["content"] = content[:excerpt_chars]
        record["_truncated"] = True
    else:
        record["_truncated"] = False
    return record


def list_records(
    cfg: Config,
    ct: ContentType,
    status: str = "all",
    limit: int | None = None,
    offset: int = 0,
    excerpt_chars: int | None = None,
    omit_content: bool = False,
    conn=None,
) -> list[dict[str, Any]]:
    """Return records for one content type, newest first."""
    records = [r for r in _iter_records(cfg, ct) if _matches_status(r, status)]
    records.sort(key=_sort_key, reverse=True)
    if limit is not None:
        records = records[max(0, offset) : max(0, offset) + max(0, limit)]
    elif offset:
        records = records[max(0, offset) :]

    if limit is None:
        return [_apply_excerpt(r, None, False) for r in records]
    return [_apply_excerpt(r, excerpt_chars, omit_content) for r in records]


def count_by_status(cfg: Config, ct: ContentType, conn=None) -> dict[str, int]:
    return _status_counts(list(_iter_records(cfg, ct)))


def counts_by_status_for(
    cfg: Config, cts: list[ContentType], conn=None
) -> dict[str, dict[str, int]]:
    return {ct.name: count_by_status(cfg, ct) for ct in cts if ct.name}


def list_timeline(
    cfg: Config,
    type_names: list[str] | None = None,
    status: str = "all",
    limit: int | None = None,
    offset: int = 0,
    excerpt_chars: int | None = None,
    omit_content_types: set[str] | None = None,
    conn=None,
) -> list[dict[str, Any]]:
    """Merge records across content types, sorted newest first."""
    names = type_names or list(cfg.content_types.keys())
    omit = omit_content_types or set()
    per_type = None if limit is None else max(0, offset) + max(0, limit)
    out: list[dict[str, Any]] = []
    for name in names:
        ct = cfg.content_types.get(name)
        if not ct:
            continue
        for record in list_records(
            cfg,
            ct,
            status=status,
            limit=per_type,
            excerpt_chars=excerpt_chars,
            omit_content=name in omit,
        ):
            record = dict(record)
            record["_type"] = name
            out.append(record)

    out.sort(key=_sort_key, reverse=True)
    if limit is None:
        return out[max(0, offset) :]
    return out[max(0, offset) : max(0, offset) + max(0, limit)]


def get_record(cfg: Config, ct: ContentType, record_id: str) -> dict[str, Any] | None:
    path = _path_for_id(cfg, ct, str(record_id))
    if not path.is_file():
        return None
    return _load_record(cfg, ct, path)


def tags_for_records(
    cfg: Config, ct: ContentType, record_ids: list[str]
) -> dict[str, list[str]]:
    wanted = {str(i) for i in record_ids}
    out: dict[str, list[str]] = {}
    for record in _iter_records(cfg, ct):
        if str(record["id"]) in wanted and record.get("tags"):
            out[str(record["id"])] = list(record["tags"])
    return out


def list_all_tags(cfg: Config) -> list[str]:
    names: set[str] = set()
    for ct in cfg.content_types.values():
        if not ct.has_tags:
            continue
        for record in _iter_records(cfg, ct):
            names.update(record.get("tags") or [])
    return sorted(names)


def complete_tag(cfg: Config, prefix: str, limit: int = 8) -> list[str]:
    prefix = (prefix or "").strip().lower()
    if not prefix:
        return []
    matches = [name for name in list_all_tags(cfg) if name.lower().startswith(prefix)]
    return matches[:limit]


def suggest_tags_from_text(cfg: Config, text: str, limit: int = 8) -> list[str]:
    """Suggest existing tags that appear in (or fuzzy-match) ``text``."""
    text = (text or "").strip()
    if not text:
        return []
    haystack = text.lower()
    scored: list[tuple[float, str]] = []
    for name in list_all_tags(cfg):
        needle = name.lower()
        if not needle:
            continue
        if needle in haystack:
            scored.append((0.0, name))
            continue
        ratio = difflib.SequenceMatcher(None, needle, haystack).ratio()
        if ratio >= 0.6:
            scored.append((1.0 - ratio, name))
    scored.sort(key=lambda item: (item[0], item[1]))
    return [name for _, name in scored[:limit]]


def _now_fields(
    values: dict[str, Any], ct: ContentType, *, is_new: bool
) -> dict[str, Any]:
    values = dict(values)
    now = _utcnow()
    if is_new:
        values["created_at"] = values.get("created_at") or now
        if "date" in ct.fields and not values.get("date"):
            values["date"] = now
    # Distinct datetime objects avoid YAML anchors/aliases in the output.
    values["updated_at"] = _utcnow()
    return values


def _unique_path(cfg: Config, ct: ContentType, stem: str) -> Path:
    directory = _type_dir(cfg, ct)
    base = _slugify(stem) or "untitled"
    candidate = directory / f"{base}.md"
    counter = 2
    while candidate.exists():
        candidate = directory / f"{base}-{counter}.md"
        counter += 1
    return candidate


def create_record(
    cfg: Config,
    ct: ContentType,
    values: dict[str, Any],
    tags: list[str] | None = None,
) -> dict[str, Any]:
    values = _now_fields(values, ct, is_new=True)
    slug = str(
        values.get("slug")
        or _slugify(values.get("title") or values.get("name") or "untitled")
    )
    values["slug"] = slug
    values["content"] = values.get("content") or ""
    if ct.has_tags:
        values["tags"] = list(tags or [])

    path = _unique_path(cfg, ct, slug)
    record = dict(values)
    record["id"] = path.stem
    _write_record(cfg, ct, record, path)
    return _load_record(cfg, ct, path)


def update_record(
    cfg: Config,
    ct: ContentType,
    record_id: str,
    values: dict[str, Any],
    tags: list[str] | None = None,
) -> None:
    path = _path_for_id(cfg, ct, str(record_id))
    if not path.is_file():
        raise StorageError(f"Record not found: {record_id}")
    existing = _load_record(cfg, ct, path)
    merged = {**existing, **values}
    merged["id"] = str(record_id)
    if "content" not in values:
        merged["content"] = existing.get("content", "")
    if ct.has_tags and tags is not None:
        merged["tags"] = list(tags)
    merged = _now_fields(merged, ct, is_new=False)
    _write_record(cfg, ct, merged, path)


def delete_record(cfg: Config, ct: ContentType, record_id: str) -> None:
    path = _path_for_id(cfg, ct, str(record_id))
    if not path.is_file():
        raise StorageError(f"Record not found: {record_id}")
    path.unlink()


def set_syndication_url(
    cfg: Config,
    ct: ContentType,
    record_id: str,
    column: str,
    url: str,
) -> None:
    if column not in ("mastodon_url", "bluesky_url"):
        raise ValueError(f"Unsupported syndication column: {column}")
    path = _path_for_id(cfg, ct, str(record_id))
    if not path.is_file():
        raise StorageError(f"Record not found: {record_id}")
    record = _load_record(cfg, ct, path)
    record[column] = url
    _write_record(cfg, ct, record, path)


def set_mastodon_url(cfg: Config, ct: ContentType, record_id: str, url: str) -> None:
    set_syndication_url(cfg, ct, record_id, "mastodon_url", url)


def set_bluesky_url(cfg: Config, ct: ContentType, record_id: str, url: str) -> None:
    set_syndication_url(cfg, ct, record_id, "bluesky_url", url)


def update_webmentions(
    cfg: Config,
    ct: ContentType,
    record_id: str,
    count: int,
    types: dict[str, int],
) -> None:
    path = _path_for_id(cfg, ct, str(record_id))
    if not path.is_file():
        raise StorageError(f"Record not found: {record_id}")
    record = _load_record(cfg, ct, path)
    record["webmentions_count"] = int(count)
    record["webmentions_types"] = dict(types or {})
    record["webmentions_synced_at"] = datetime.now(UTC)
    _write_record(cfg, ct, record, path)
