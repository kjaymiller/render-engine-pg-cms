"""Pull mention counts from webmention.io."""

from __future__ import annotations

import logging
import time
from collections.abc import Callable
from datetime import UTC, datetime, timedelta

import httpx

from . import db
from .config import Config, ContentType

log = logging.getLogger(__name__)


class WebmentionError(RuntimeError):
    pass


COUNT_API = "https://webmention.io/api/count"


def build_target_url(cfg: Config, ct_name: str, slug: str) -> str:
    if not cfg.site_base_url:
        raise WebmentionError("SITE_BASE_URL is not set.")
    if not slug:
        raise WebmentionError("Record has no slug; cannot build target URL.")
    return cfg.webmention_url_template.format(
        base=cfg.site_base_url,
        type=ct_name,
        slug=slug,
    )


_HTTP_TIMEOUT = httpx.Timeout(connect=10.0, read=20.0, write=10.0, pool=5.0)


def fetch_summary(
    cfg: Config, target_url: str, *, attempts: int = 3
) -> tuple[int, dict[str, int]]:
    """Return (count, types) for target_url.

    `types` is webmention.io's per-type breakdown, e.g.
    {"like": 3, "repost": 1, "in-reply-to": 1}. Empty dict if none.
    Retries transient network errors (handshake timeouts, connection resets).
    """
    params = {"target": target_url}
    headers = {}
    if cfg.webmention_io_token:
        headers["Authorization"] = f"Bearer {cfg.webmention_io_token}"
    last_exc: Exception | None = None
    for i in range(attempts):
        try:
            r = httpx.get(
                COUNT_API, params=params, headers=headers, timeout=_HTTP_TIMEOUT
            )
        except httpx.HTTPError as exc:
            last_exc = exc
            if i == attempts - 1:
                break
            delay = 2**i  # 1s, 2s
            log.warning("webmention.io fetch failed (%s); retrying in %ds", exc, delay)
            time.sleep(delay)
            continue
        if r.status_code >= 400:
            raise WebmentionError(f"webmention.io {r.status_code}: {r.text[:300]}")
        data = r.json()
        count = int(data.get("count") or 0)
        types = data.get("type") or {}
        if not isinstance(types, dict):
            types = {}
        # Coerce values to int; drop anything non-numeric.
        clean_types = {}
        for k, v in types.items():
            try:
                clean_types[str(k)] = int(v)
            except (TypeError, ValueError):
                continue
        return count, clean_types
    raise WebmentionError(f"Network error: {last_exc}")


def fetch_count(cfg: Config, target_url: str, *, attempts: int = 3) -> int:
    """Back-compat wrapper. Returns just the total count."""
    count, _ = fetch_summary(cfg, target_url, attempts=attempts)
    return count


def sync_record(
    cfg: Config, ct: ContentType, record: dict
) -> tuple[int, str, dict[str, int]]:
    """Sync one record. Returns (count, target_url, types)."""
    target_url = build_target_url(cfg, ct.name, record.get("slug") or "")
    count, types = fetch_summary(cfg, target_url)
    db.update_webmentions(cfg, ct, str(record["id"]), count, types)
    return count, target_url, types


def last_sync_time(cfg: Config) -> datetime | None:
    """Return the most recent `webmentions_synced_at` across microblog+blog.

    Returns None when nothing has ever been synced. Used on startup to
    avoid stampeding webmention.io after frequent restarts.
    """
    latest: datetime | None = None
    for name in ("microblog", "blog"):
        ct = cfg.content_types.get(name)
        if ct is None:
            continue
        for record in db.list_records(cfg, ct):
            val = record.get("webmentions_synced_at")
            if val is not None and (latest is None or val > latest):
                latest = val
    return latest


def collect_sync_targets(
    cfg: Config,
    *,
    max_age_days: int | None = None,
) -> list[tuple[str, ContentType, dict]]:
    """Return every record that bridgy could have relayed mentions for.

    `max_age_days`: if set, restrict to records whose `date` is within the
    last N days. Old posts rarely pick up new mentions, so the auto-loop
    uses this to avoid hammering webmention.io for the long tail.
    """
    targets: list[tuple[str, ContentType, dict]] = []
    cutoff = None
    if max_age_days is not None:
        cutoff = datetime.now(UTC) - timedelta(days=max_age_days)
    for name in ("microblog", "blog"):
        ct = cfg.content_types.get(name)
        if ct is None:
            continue
        for record in db.list_records(cfg, ct):
            if not record.get("slug"):
                continue
            if not (record.get("mastodon_url") or record.get("bluesky_url")):
                continue
            if cutoff is not None:
                record_date = record.get("date")
                if record_date is not None:
                    if record_date.tzinfo is None:
                        record_date = record_date.replace(tzinfo=UTC)
                    if record_date < cutoff:
                        continue
            targets.append((name, ct, record))
    return targets


def list_targets(cfg: Config) -> list[dict]:
    """Return every syndicated record with the target URL we'd send to
    webmention.io. Diagnostic helper: lets you spot-check whether the
    built URL actually matches the post's public URL on your site.
    """
    out: list[dict] = []
    for name, ct, row in collect_sync_targets(cfg, max_age_days=None):
        try:
            target = build_target_url(cfg, name, row.get("slug") or "")
        except WebmentionError as exc:
            target = f"<error: {exc}>"
        out.append(
            {
                "type": name,
                "id": row["id"],
                "slug": row.get("slug"),
                "target_url": target,
                "webmentions_count": row.get("webmentions_count") or 0,
            }
        )
    return out


def sync_all(
    cfg: Config,
    *,
    max_age_days: int | None = None,
    on_start: Callable[[int], None] | None = None,
    on_record: Callable[[dict], None] | None = None,
) -> list[dict]:
    """Sync every microblog + blog row that was syndicated.

    Returns a list of dicts: {type, id, slug, prev, count, error}.
    `count` is None when `error` is set.

    `max_age_days`: when set, only records whose `date` is within the last
    N days are synced. The auto-loop uses this to skip the long tail that
    rarely accrues new mentions; manual sync passes None.

    Callbacks:
      - on_start(total): fires once we know how many rows will be processed.
      - on_record(entry): fires as each record finishes.
    Both enable live UI progress.
    """
    results: list[dict] = []
    targets = collect_sync_targets(cfg, max_age_days=max_age_days)
    if on_start is not None:
        try:
            on_start(len(targets))
        except Exception:
            log.exception("on_start callback raised")
    for name, ct, row in targets:
        prev = row.get("webmentions_count") or 0
        entry = {
            "type": name,
            "id": row["id"],
            "slug": row["slug"],
            "prev": prev,
            "count": None,
            "types": {},
            "error": None,
        }
        try:
            count, _, types = sync_record(cfg, ct, row)
            entry["count"] = count
            entry["types"] = types
        except WebmentionError as exc:
            entry["error"] = str(exc)
        except db.StorageError as exc:
            entry["error"] = f"storage: {exc}"
        except Exception as exc:  # noqa: BLE001 — don't let one row kill the run
            entry["error"] = f"{type(exc).__name__}: {exc}"
        results.append(entry)
        if on_record is not None:
            try:
                on_record(entry)
            except Exception:
                log.exception("on_record callback raised")
    return results
