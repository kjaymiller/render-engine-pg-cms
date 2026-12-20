"""List reads return excerpts/omit bodies, and tag lookups batch."""

from __future__ import annotations

from datetime import datetime

from render_engine_pg_cms import db
from render_engine_pg_cms.config import Config, ContentType

BIG = "x" * 5000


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


def _post(cfg: Config, type_name: str, slug: str, content: str, tags=None):
    return db.create_record(
        cfg,
        cfg.content_types[type_name],
        {
            "slug": slug,
            "title": slug,
            "content": content,
            "date": datetime(2024, 1, 1),
        },
        tags or [],
    )


def test_bounded_read_truncates_content(tmp_path):
    cfg = _cfg(tmp_path)
    _post(cfg, "blog", "big", BIG)
    _post(cfg, "blog", "small", "short")
    ct = cfg.content_types["blog"]

    rows = {r["id"]: r for r in db.list_records(cfg, ct, limit=10, excerpt_chars=100)}
    assert rows["big"]["content"] == "x" * 100
    assert rows["big"]["_truncated"] is True
    assert rows["small"]["content"] == "short"
    assert rows["small"]["_truncated"] is False


def test_unbounded_read_keeps_full_content(tmp_path):
    cfg = _cfg(tmp_path)
    _post(cfg, "blog", "big", BIG)
    ct = cfg.content_types["blog"]

    rows = db.list_records(cfg, ct, limit=None, excerpt_chars=100)
    assert rows[0]["content"] == BIG
    assert rows[0]["_truncated"] is False


def test_omit_content_drops_body(tmp_path):
    cfg = _cfg(tmp_path)
    _post(cfg, "blog", "big", BIG)
    ct = cfg.content_types["blog"]

    rows = db.list_records(cfg, ct, limit=10, omit_content=True)
    assert rows[0]["content"] == ""
    assert rows[0]["_truncated"] is True


def test_timeline_omits_only_named_types(tmp_path):
    cfg = _cfg(tmp_path)
    _post(cfg, "blog", "blog-big", BIG)
    _post(cfg, "microblog", "micro-big", BIG)

    rows = {
        r["_type"]: r
        for r in db.list_timeline(
            cfg,
            ["blog", "microblog"],
            limit=10,
            excerpt_chars=100,
            omit_content_types={"blog"},
        )
    }
    assert rows["blog"]["content"] == ""
    assert rows["blog"]["_truncated"] is True
    assert rows["microblog"]["content"] == "x" * 100
    assert rows["microblog"]["_truncated"] is True


def test_tags_for_records_batches_and_skips_missing(tmp_path):
    cfg = _cfg(tmp_path)
    _post(cfg, "blog", "a", "a", ["python", "web"])
    _post(cfg, "blog", "b", "b", ["python"])
    _post(cfg, "blog", "c", "c", [])
    ct = cfg.content_types["blog"]

    tags = db.tags_for_records(cfg, ct, ["a", "b", "c", "missing"])
    assert tags == {"a": ["python", "web"], "b": ["python"]}


def test_tags_for_records_empty_ids(tmp_path):
    cfg = _cfg(tmp_path)
    assert db.tags_for_records(cfg, cfg.content_types["blog"], []) == {}
