"""Mastodon retries, and honest messages when a network fails."""

from __future__ import annotations

from urllib.parse import parse_qs, urlparse

import httpx
import pytest
from fastapi.testclient import TestClient

from render_engine_pg_cms import db, main, mastodon
from render_engine_pg_cms.bluesky import BlueskyError
from render_engine_pg_cms.config import Config, ContentType

HTML = "<!DOCTYPE html><html><title>This page is not correct</title></html>"


@pytest.fixture
def cfg(tmp_path, monkeypatch):
    monkeypatch.setattr(mastodon.time, "sleep", lambda _s: None)
    return Config(
        content_path=tmp_path,
        content_types={
            "microblog": ContentType(
                name="microblog",
                path="microblog",
                fields=["slug", "content", "image_url", "date"],
                has_tags=True,
            )
        },
        mastodon_instance="https://masto.test",
        mastodon_access_token="t",
        bluesky_handle="me.test",
        bluesky_app_password="p",
    )


def _fake_posts(monkeypatch, *outcomes):
    calls = []
    queue = list(outcomes)

    def post(url, **kwargs):
        calls.append((url, kwargs))
        out = queue.pop(0)
        if isinstance(out, Exception):
            raise out
        return out

    monkeypatch.setattr(mastodon.httpx, "post", post)
    return calls


def test_status_retries_with_one_idempotency_key(cfg, monkeypatch):
    calls = _fake_posts(
        monkeypatch,
        httpx.Response(503, text=HTML),
        httpx.ConnectError("reset"),
        httpx.Response(200, json={"url": "https://masto.test/1"}),
    )
    assert mastodon.post_status(cfg, "hi")["url"] == "https://masto.test/1"
    keys = {kw["headers"]["Idempotency-Key"] for _, kw in calls}
    assert len(calls) == 3
    assert len(keys) == 1


def test_media_upload_retries(cfg, monkeypatch):
    image = httpx.Response(
        200, content=b"x", request=httpx.Request("GET", "https://img.test/a.png")
    )
    monkeypatch.setattr(mastodon.httpx, "get", lambda *a, **k: image)
    calls = _fake_posts(
        monkeypatch,
        httpx.Response(503, text=HTML),
        httpx.Response(200, json={"id": "7"}),
        httpx.Response(200, json={"url": "https://masto.test/1"}),
    )
    mastodon.post_status(cfg, "hi", image_url="https://img.test/a.png")
    assert calls[2][1]["data"]["media_ids[]"] == ["7"]


def test_gives_up_with_readable_error(cfg, monkeypatch):
    calls = _fake_posts(monkeypatch, *[httpx.Response(503, text=HTML)] * 3)
    with pytest.raises(mastodon.MastodonError) as exc:
        mastodon.post_status(cfg, "hi")
    assert len(calls) == 3
    assert "temporarily unavailable (503)" in str(exc.value)
    assert "<" not in str(exc.value)


@pytest.mark.parametrize(
    "outcome",
    [httpx.Response(422, json={"error": "Text too long"}), httpx.ReadTimeout("slow")],
)
def test_permanent_errors_and_timeouts_are_not_retried(cfg, monkeypatch, outcome):
    calls = _fake_posts(monkeypatch, outcome)
    with pytest.raises(mastodon.MastodonError):
        mastodon.post_status(cfg, "hi")
    assert len(calls) == 1


@pytest.mark.parametrize(
    ("masto_ok", "bsky_ok", "level"),
    [
        (True, True, "ok"),
        (False, True, "warn"),
        (True, False, "warn"),
        (False, False, "err"),
    ],
)
def test_message_level(cfg, monkeypatch, masto_ok, bsky_ok, level):
    ct = cfg.content_types["microblog"]
    db.create_record(cfg, ct, {"slug": "p", "content": "hi"}, [])
    monkeypatch.setattr(main, "cfg", lambda: cfg)

    def masto(*a, **k):
        if not masto_ok:
            raise mastodon.MastodonError("down")
        return {"url": "https://masto.test/1"}

    def bsky(*a, **k):
        if not bsky_ok:
            raise BlueskyError("down")
        return {"url": "https://bsky.test/1"}

    monkeypatch.setattr(main, "post_status", masto)
    monkeypatch.setattr(main, "post_to_bluesky_api", bsky)
    r = TestClient(main.app).post(
        "/c/microblog/p/syndicate",
        data={"text": "hi", "post_mastodon": "1", "post_bluesky": "1"},
        follow_redirects=False,
    )
    query = parse_qs(urlparse(r.headers["location"]).query)
    assert query["level"] == [level]
    if level != "ok":
        assert "not posted: down" in query["msg"][0].split(" · ")[0]
    saved = db.get_record(cfg, ct, "p")
    assert bool(saved.get("mastodon_url")) == masto_ok
    assert bool(saved.get("bluesky_url")) == bsky_ok
