"""Real-time crypto news: trusted sources, live polling, dedupe, tagging, alerts."""

from .hub import NewsHub
from .sources import Source, default_sources
from .store import NewsItem, NewsStore

__all__ = ["NewsHub", "NewsItem", "NewsStore", "Source", "default_sources"]
