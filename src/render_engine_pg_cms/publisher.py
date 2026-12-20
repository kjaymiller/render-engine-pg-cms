"""Publish the site through the local site-builder or GitHub Actions.

The homelab deployment sets ``PUBLISH_URL`` to its local site-builder
service. When that is unset, fall back to the upstream GitHub Actions
publisher so the CMS still works outside the homelab.
"""

from __future__ import annotations

import httpx

from .config import Config


class PublishError(RuntimeError):
    pass


def _local_headers(cfg: Config) -> dict[str, str]:
    headers = {"Accept": "application/json"}
    if cfg.publish_token:
        headers["Authorization"] = f"Bearer {cfg.publish_token}"
    return headers


def _local_url(cfg: Config, path: str) -> str:
    return f"{cfg.publish_url.rstrip('/')}/{path.lstrip('/')}"


def _local_trigger(cfg: Config) -> dict:
    try:
        resp = httpx.post(
            _local_url(cfg, "publish"),
            headers=_local_headers(cfg),
            timeout=10,
        )
    except httpx.HTTPError as exc:
        raise PublishError(f"Local publisher unreachable: {exc}") from exc
    if resp.status_code >= 300:
        raise PublishError(
            f"Local publisher rejected the request ({resp.status_code}): {resp.text}"
        )
    return resp.json()


def _local_latest(cfg: Config) -> dict | None:
    try:
        resp = httpx.get(
            _local_url(cfg, "status"),
            headers=_local_headers(cfg),
            timeout=10,
        )
    except httpx.HTTPError as exc:
        raise PublishError(f"Local publisher unreachable: {exc}") from exc
    if resp.status_code >= 300:
        raise PublishError(
            f"Local publisher status failed ({resp.status_code}): {resp.text}"
        )
    return resp.json().get("run")


def trigger_publish(cfg: Config) -> dict:
    """Trigger a publish and return a small status payload."""
    if cfg.publish_url:
        return _local_trigger(cfg)
    if cfg.github_token and cfg.github_repo:
        from .github import GitHubError
        from .github import trigger_publish as github_trigger

        try:
            github_trigger(cfg)
        except GitHubError as exc:
            raise PublishError(str(exc)) from exc
        return {"message": "GitHub Actions publish dispatched."}
    raise PublishError(
        "No publish target configured. Set PUBLISH_URL or GITHUB_TOKEN + GITHUB_REPO."
    )


def latest_run(cfg: Config) -> dict | None:
    """Return the most recent publish job/run, or None when unconfigured."""
    if cfg.publish_url:
        return _local_latest(cfg)
    if cfg.github_token and cfg.github_repo:
        from .github import GitHubError
        from .github import latest_run as github_latest

        try:
            return github_latest(cfg)
        except GitHubError as exc:
            raise PublishError(str(exc)) from exc
    return None
