"""Load CMS configuration.

The CMS is file-backed: content lives as markdown files with YAML
frontmatter under ``CONTENT_PATH`` (the site's ``content`` directory).
Each content type maps to a subdirectory of that path (``blog`` uses the
content root itself).  No database or ``[tool.render-engine.pg]`` SQL is
required.
"""

from __future__ import annotations

import json
import os
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

# Default content types for a render-engine site laid out like:
#
#   content/
#     *.md           -> blog
#     microblog/*.md -> microblog
#     notes/*.md     -> notes
#
# Override with the CONTENT_TYPES env var (JSON) or a
# [tool.render-engine.cms] table in the site's pyproject.toml.
DEFAULT_CONTENT_TYPES: dict[str, dict] = {
    "blog": {
        "path": ".",
        "fields": [
            "slug",
            "title",
            "content",
            "description",
            "external_link",
            "image_url",
            "date",
        ],
        "has_tags": True,
    },
    "microblog": {
        "path": "microblog",
        "fields": ["slug", "content", "external_link", "image_url", "date"],
        "has_tags": True,
    },
    "notes": {
        "path": "notes",
        "fields": ["slug", "title", "content", "date"],
        "has_tags": True,
    },
}


@dataclass
class ContentType:
    """A directory of markdown files managed by the CMS."""

    name: str
    # Directory relative to Config.content_path ("." means the root).
    path: str = "."
    # Fields shown in the edit form, in order.
    fields: list[str] = field(default_factory=list)
    has_tags: bool = False

    @property
    def primary_columns(self) -> list[str]:
        """Back-compat name used by templates/API for the edit fields."""
        return list(self.fields)

    @property
    def table(self) -> str:
        """Back-compat name used by templates/API; files have no table."""
        return self.name


@dataclass
class Config:
    content_types: dict[str, ContentType] = field(default_factory=dict)
    # Root directory holding the site's markdown content.
    content_path: Path = Path("content")
    # Retained for legacy one-off tools; the CMS itself no longer uses it.
    connection_string: str = ""
    github_token: str = ""
    github_repo: str = ""
    github_workflow: str = "publish.yml"
    github_ref: str = "main"
    # Local site publisher (used by the homelab deployment). When set, it
    # takes precedence over the GitHub Actions publisher.
    publish_url: str = ""
    publish_token: str = ""
    mastodon_instance: str = ""
    mastodon_access_token: str = ""
    mastodon_default_visibility: str = "public"
    site_base_url: str = ""  # used to resolve relative image_url values
    bluesky_handle: str = ""
    bluesky_app_password: str = ""
    bluesky_pds: str = "https://bsky.social"
    webmention_io_token: str = ""
    # URL template for building the public post URL from a record.
    # Placeholders: {base}, {type}, {slug}
    webmention_url_template: str = "{base}/{type}/{slug}.html"
    # Azure Blob Storage (for drag-drop image uploads)
    azure_storage_connection_string: str = ""
    azure_storage_account: str = ""
    azure_storage_key: str = ""
    azure_storage_container: str = ""
    azure_public_base_url: str = ""
    # OpenAI-chat-completions-compatible server, for AI slug/description
    # suggestions (vLLM, MLX/omlx, llama.cpp, Ollama, OpenRouter, ... all
    # speak this protocol)
    chat_base_url: str = ""
    chat_model: str = ""
    chat_api_key: str = ""
    chat_disable_thinking: bool = False
    # SearXNG instance for the editor's inline web-search panel
    searxng_url: str = "https://search.kjaymiller.dev"


def _content_types_from_mapping(raw: dict) -> dict[str, ContentType]:
    out: dict[str, ContentType] = {}
    for name, spec in raw.items():
        if isinstance(spec, str):
            spec = {"path": spec}
        spec = dict(spec or {})
        out[name] = ContentType(
            name=name,
            path=str(spec.get("path", name)),
            fields=list(spec.get("fields") or []),
            has_tags=bool(spec.get("has_tags", spec.get("tags", False))),
        )
    return out


def _resolve_content_path(pyproject_path: Path | None) -> Path:
    explicit = os.environ.get("CONTENT_PATH") or os.environ.get("SITE_CONTENT_PATH")
    if explicit:
        return Path(explicit).expanduser()

    site_pyproject = os.environ.get("SITE_PYPROJECT")
    if site_pyproject:
        return Path(site_pyproject).expanduser().resolve().parent / "content"
    if pyproject_path is not None:
        return pyproject_path.expanduser().resolve().parent / "content"
    return Path.cwd() / "content"


def load_config(pyproject_path: Path | None = None) -> Config:
    """Build Config from environment + optional site pyproject.

    Content type definitions are resolved in this order:

    1. ``CONTENT_TYPES`` env var (JSON object), if set.
    2. ``[tool.render-engine.cms.content_types]`` in the site pyproject.
    3. ``DEFAULT_CONTENT_TYPES`` (blog/microblog/notes).
    """
    pyproject_path = pyproject_path or Path(
        os.environ.get("SITE_PYPROJECT", "pyproject.toml")
    )

    raw_types: dict | None = None
    env_types = os.environ.get("CONTENT_TYPES")
    if env_types:
        raw_types = json.loads(env_types)
    else:
        try:
            with pyproject_path.open("rb") as f:
                data = tomllib.load(f)
            cms_cfg = data.get("tool", {}).get("render-engine", {}).get("cms", {})
            raw_types = cms_cfg.get("content_types")
            if raw_types is None and cms_cfg.get("content_path"):
                os.environ.setdefault(
                    "CONTENT_PATH",
                    str(pyproject_path.parent / cms_cfg["content_path"]),
                )
        except FileNotFoundError:
            pass

    content_types = _content_types_from_mapping(
        raw_types if raw_types is not None else DEFAULT_CONTENT_TYPES
    )

    return Config(
        content_types=content_types,
        content_path=_resolve_content_path(pyproject_path),
        connection_string=os.environ.get("CONNECTION_STRING", ""),
        github_token=os.environ.get("GITHUB_TOKEN", ""),
        github_repo=os.environ.get("GITHUB_REPO", ""),
        github_workflow=os.environ.get("GITHUB_WORKFLOW", "publish.yml"),
        github_ref=os.environ.get("GITHUB_REF", "main"),
        publish_url=os.environ.get("PUBLISH_URL", "").rstrip("/"),
        publish_token=(
            os.environ.get("PUBLISH_TOKEN", "") or os.environ.get("CMS_API_TOKEN", "")
        ),
        mastodon_instance=os.environ.get("MASTODON_INSTANCE", "").rstrip("/"),
        mastodon_access_token=os.environ.get("MASTODON_ACCESS_TOKEN", "").strip(),
        mastodon_default_visibility=os.environ.get("MASTODON_VISIBILITY", "public"),
        site_base_url=os.environ.get("SITE_BASE_URL", "").rstrip("/"),
        bluesky_handle=os.environ.get("BLUESKY_HANDLE", ""),
        bluesky_app_password=os.environ.get("BLUESKY_APP_PASSWORD", "").strip(),
        bluesky_pds=os.environ.get("BLUESKY_PDS", "https://bsky.social").rstrip("/"),
        webmention_io_token=os.environ.get("WEBMENTION_IO_TOKEN", ""),
        webmention_url_template=os.environ.get(
            "WEBMENTION_URL_TEMPLATE", "{base}/{type}/{slug}.html"
        ),
        azure_storage_connection_string=os.environ.get(
            "AZURE_STORAGE_CONNECTION_STRING", ""
        ),
        azure_storage_account=os.environ.get("AZURE_STORAGE_ACCOUNT", ""),
        azure_storage_key=os.environ.get("AZURE_STORAGE_KEY", ""),
        azure_storage_container=os.environ.get("AZURE_STORAGE_CONTAINER", ""),
        azure_public_base_url=os.environ.get("AZURE_PUBLIC_BASE_URL", "").rstrip("/"),
        chat_base_url=os.environ.get("CHAT_BASE_URL", "").rstrip("/"),
        chat_model=os.environ.get("CHAT_MODEL", ""),
        chat_api_key=os.environ.get("CHAT_API_KEY", "").strip(),
        chat_disable_thinking=os.environ.get("CHAT_DISABLE_THINKING", "") == "true",
        searxng_url=os.environ.get("SEARXNG_URL", "https://search.kjaymiller.dev"),
    )
