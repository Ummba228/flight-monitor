from __future__ import annotations

import hashlib
import json
import time
from pathlib import Path
from typing import Any


class FileCache:
    """Файловый кэш с поддержкой TTL (времени жизни записей)."""

    def __init__(self, cache_dir: str | Path, ttl_seconds: int = 300) -> None:
        self.cache_dir = Path(cache_dir)
        self.ttl_seconds = ttl_seconds
        self.cache_dir.mkdir(parents=True, exist_ok=True)

    def _key_path(self, key: str) -> Path:
        digest = hashlib.sha256(key.encode("utf-8")).hexdigest()
        return self.cache_dir / f"{digest}.json"

    def get(self, key: str) -> Any | None:
        path = self._key_path(key)
        if not path.exists():
            return None
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
            created_at = float(payload["created_at"])
            if time.time() - created_at > self.ttl_seconds:
                return None
            return payload["data"]
        except (ValueError, KeyError, OSError):
            return None

    def set(self, key: str, data: Any) -> None:
        path = self._key_path(key)
        payload = {"created_at": time.time(), "data": data}
        path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")

    def clear(self) -> int:
        count = 0
        for file_path in self.cache_dir.glob("*.json"):
            file_path.unlink(missing_ok=True)
            count += 1
        return count
