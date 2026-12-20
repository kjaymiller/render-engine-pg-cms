"""File-backed CRUD keeps frontmatter and content in sync."""

from __future__ import annotations

from datetime import datetime

import frontmatter

from render_engine_pg_cms import db
from render_engine_pg_cms.config import Config, ContentType


def _cfg(tmp_path) -> Config:
    return Config(
        content_path=tmp_path,
        content_types={
            "blog": ContentType(
                name="blog",
                path=".",
                fields=[
                    "slug",
                    "title",
                    "content",
                    "description",
                    "external_link",
                    "image_url",
                    "date",
                ],
                has_tags=True,
            ),
        },
    )


def test_create_writes_markdown_with_frontmatter(tmp_path):
    cfg = _cfg(tmp_path)
    ct = cfg.content_types["blog"]
    record = db.create_record(
        cfg,
        ct,
        {
            "slug": "hello-world",
            "title": "Hello World",
            "content": "Body **here**.",
            "description": "A post",
            "date": datetime(2025, 1, 2, 3, 4, 5),
        },
        ["python", "testing"],
    )
    assert record["id"] == "hello-world"
    path = tmp_path / "hello-world.md"
    post = frontmatter.load(path)
    assert post.metadata["title"] == "Hello World"
    assert post.metadata["slug"] == "hello-world"
    assert post.metadata["tags"] == ["python", "testing"]
    assert post.content == "Body **here**."


def test_update_preserves_unknown_frontmatter_and_clears_empty(tmp_path):
    cfg = _cfg(tmp_path)
    ct = cfg.content_types["blog"]
    db.create_record(
        cfg,
        ct,
        {
            "slug": "p",
            "title": "Original",
            "content": "Body",
            "description": "keep me",
            "date": datetime(2025, 1, 1),
        },
        ["one"],
    )
    # Simulate a field the CMS doesn't render but must not drop.
    path = tmp_path / "p.md"
    post = frontmatter.load(path)
    post.metadata["custom_field"] = "preserve"
    path.write_text(frontmatter.dumps(post, sort_keys=False))

    db.update_record(
        cfg,
        ct,
        "p",
        {"title": "Updated", "description": "", "draft": True},
        ["two"],
    )

    post = frontmatter.load(path)
    assert post.metadata["title"] == "Updated"
    assert "description" not in post.metadata
    assert post.metadata["custom_field"] == "preserve"
    assert post.metadata["tags"] == ["two"]
    assert post.metadata["draft"] is True
    assert post.content == "Body"


def test_delete_removes_file(tmp_path):
    cfg = _cfg(tmp_path)
    ct = cfg.content_types["blog"]
    db.create_record(cfg, ct, {"slug": "gone", "title": "Gone", "content": "x"}, [])
    assert (tmp_path / "gone.md").exists()
    db.delete_record(cfg, ct, "gone")
    assert not (tmp_path / "gone.md").exists()
    assert db.get_record(cfg, ct, "gone") is None


def test_slug_collisions_get_unique_filenames(tmp_path):
    cfg = _cfg(tmp_path)
    ct = cfg.content_types["blog"]
    first = db.create_record(
        cfg, ct, {"slug": "same", "title": "One", "content": "x"}, []
    )
    second = db.create_record(
        cfg, ct, {"slug": "same", "title": "Two", "content": "y"}, []
    )
    assert first["id"] == "same"
    assert second["id"] == "same-2"
