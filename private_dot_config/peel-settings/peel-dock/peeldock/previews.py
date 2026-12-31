"""macOS-style hover previews with live window thumbnails."""

from __future__ import annotations

from .previews_lifecycle import PreviewLifecycleMixin
from .previews_render import PreviewRenderMixin
from .previews_thumbnails import PreviewThumbnailsMixin

PREVIEW_REFRESH_MS = 800
THUMBNAIL_TTL = 8.0
THUMBNAIL_MAX_SIZE = (640, 400)
THUMBNAIL_CACHE_LIMIT = 64


class PreviewMixin(
    PreviewLifecycleMixin,
    PreviewThumbnailsMixin,
    PreviewRenderMixin,
):
    pass
