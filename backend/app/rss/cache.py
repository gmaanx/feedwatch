from collections import OrderedDict
from dataclasses import dataclass
from datetime import datetime
from threading import Lock


@dataclass(slots=True)
class CachedRssResponse:
    xml_bytes: bytes
    etag: str
    last_modified: datetime
    item_count: int
    cache_version: int


class RssResponseCache:
    """Bounded LRU in-memory RSS response cache invalidated on committed DB changes."""

    def __init__(self, max_entries: int = 256) -> None:
        self._max_entries = max_entries
        self._store: OrderedDict[tuple[str, int], CachedRssResponse] = OrderedDict()
        self._lock = Lock()

    def get(self, slug: str, cache_version: int) -> CachedRssResponse | None:
        key = (slug, cache_version)
        with self._lock:
            entry = self._store.get(key)
            if entry is not None:
                self._store.move_to_end(key)
            return entry

    def put(self, slug: str, entry: CachedRssResponse) -> None:
        key = (slug, entry.cache_version)
        with self._lock:
            self._store[key] = entry
            self._store.move_to_end(key)
            while len(self._store) > self._max_entries:
                self._store.popitem(last=False)

    def invalidate_slug(self, slug: str) -> None:
        with self._lock:
            keys = [k for k in self._store if k[0] == slug]
            for k in keys:
                del self._store[k]

    def invalidate_all(self) -> None:
        with self._lock:
            self._store.clear()


_rss_cache = RssResponseCache()


def get_rss_cache() -> RssResponseCache:
    return _rss_cache
