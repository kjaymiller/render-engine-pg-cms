"""File-backed list/timeline reads paginate without gaps or duplicates."""

from __future__ import annotations

from datetime import datetime, timedelta

from render_engine_pg_cms import db
from render_engine_pg_cms.config import Config, ContentType

BASE = datetime(2024, 1, 1)


def _cfg(tmp_path) -> Config:
    return Config(
        content_path=tmp_path,
        content_types={
            "blog": ContentType(
                name="blog",
                path=".",
                fields=["slug", "title", "content", "date"],
                has_tags=True,
            ),
            "microblog": ContentType(
                name="microblog",
                path="microblog",
                fields=["slug", "content", "date"],
                has_tags=True,
            ),
        },
    )


def _make_posts(cfg: Config, type_name: str, count: int, step_hours: int) -> None:
    ct = cfg.content_types[type_name]
    for i in range(count):
        db.create_record(
            cfg,
            ct,
            {
                "slug": f"{type_name}-{i}",
                "title": f"{type_name} {i}",
                "content": f"body {i}",
                "date": BASE + timedelta(hours=(i // 2) * step_hours),
                "draft": i % 9 == 0,
            },
            [f"tag{i % 3}"],
        )


def test_list_records_limit_and_offset(tmp_path):
    cfg = _cfg(tmp_path)
    _make_posts(cfg, "blog", 25, 5)
    ct = cfg.content_types["blog"]

    first = db.list_records(cfg, ct, limit=10, offset=0)
    second = db.list_records(cfg, ct, limit=10, offset=10)
    third = db.list_records(cfg, ct, limit=10, offset=20)

    assert len(first) == 10
    assert len(second) == 10
    assert len(third) == 5
    ids = [r["id"] for r in first + second + third]
    assert len(ids) == len(set(ids)) == 25
    dates = [r["date"] for r in first + second + third]
    assert dates == sorted(dates, reverse=True)


def test_count_by_status(tmp_path):
    cfg = _cfg(tmp_path)
    ct = cfg.content_types["blog"]
    now = datetime.now()
    db.create_record(
        cfg,
        ct,
        {
            "slug": "pub",
            "title": "Pub",
            "content": "x",
            "date": now - timedelta(days=1),
        },
        [],
    )
    db.create_record(
        cfg,
        ct,
        {
            "slug": "draft",
            "title": "Draft",
            "content": "x",
            "date": now - timedelta(days=1),
            "draft": True,
        },
        [],
    )
    db.create_record(
        cfg,
        ct,
        {
            "slug": "future",
            "title": "Future",
            "content": "x",
            "date": now + timedelta(days=1),
        },
        [],
    )

    counts = db.count_by_status(cfg, ct)
    assert counts == {"all": 3, "published": 1, "drafts": 1, "scheduled": 1}


def test_timeline_pages_match_full_merge(tmp_path):
    cfg = _cfg(tmp_path)
    _make_posts(cfg, "blog", 23, 5)
    _make_posts(cfg, "microblog", 41, 3)

    full = db.list_timeline(cfg, ["blog", "microblog"], limit=None)
    paged: list[dict] = []
    offset = 0
    while True:
        page = db.list_timeline(cfg, ["blog", "microblog"], limit=7, offset=offset)
        if not page:
            break
        paged.extend(page)
        offset += 7

    assert [r["id"] for r in paged] == [r["id"] for r in full]
    assert len({(r["_type"], r["id"]) for r in paged}) == len(paged)


def test_counts_by_status_for_multiple_types(tmp_path):
    cfg = _cfg(tmp_path)
    _make_posts(cfg, "blog", 4, 2)
    _make_posts(cfg, "microblog", 3, 2)
    counts = db.counts_by_status_for(
        cfg, [cfg.content_types["blog"], cfg.content_types["microblog"]]
    )
    assert counts["blog"]["all"] == 4
    assert counts["microblog"]["all"] == 3
