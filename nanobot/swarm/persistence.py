"""Persistence for swarm sessions."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from loguru import logger

from nanobot.swarm.types import SwarmSession


class SwarmPersistence:
    """Manages persistence of swarm sessions to disk."""

    _VERSION = 1

    def __init__(self, store_path: Path):
        self.store_path = store_path
        self._last_mtime: float = 0.0
        self._cache: dict[str, SwarmSession] | None = None

    def _load(self) -> dict[str, SwarmSession]:
        """Load swarms from disk, with caching and external modification detection."""
        if self._cache and self.store_path.exists():
            mtime = self.store_path.stat().st_mtime
            if mtime != self._last_mtime:
                logger.debug("Swarm store modified externally, reloading")
                self._cache = None

        if self._cache is not None:
            return self._cache

        if self.store_path.exists():
            try:
                data = json.loads(self.store_path.read_text(encoding="utf-8"))
                swarms = {}
                for sid, sdata in data.get("swarms", {}).items():
                    try:
                        swarms[sid] = SwarmSession.from_dict(sdata)
                    except Exception as e:
                        logger.warning("Failed to load swarm {}: {}", sid, e)
                self._cache = swarms
                self._last_mtime = self.store_path.stat().st_mtime
            except Exception as e:
                logger.warning("Failed to load swarm store: {}", e)
                self._cache = {}
        else:
            self._cache = {}

        return self._cache

    def _save(self) -> None:
        """Save swarms to disk."""
        if self._cache is None:
            return

        self.store_path.parent.mkdir(parents=True, exist_ok=True)

        data = {
            "version": self._VERSION,
            "swarms": {
                sid: s.to_dict() for sid, s in self._cache.items()
            },
        }

        self.store_path.write_text(
            json.dumps(data, indent=2, ensure_ascii=False),
            encoding="utf-8",
        )
        self._last_mtime = self.store_path.stat().st_mtime

    def list_swarms(
        self,
        status: str | None = None,
    ) -> list[SwarmSession]:
        """List all swarms, optionally filtered by status."""
        swarms = self._load()
        result = list(swarms.values())
        if status:
            result = [s for s in result if s.status.value == status]
        return sorted(result, key=lambda s: s.created_at or "", reverse=True)

    def get_swarm(self, swarm_id: str) -> SwarmSession | None:
        """Get a swarm by ID."""
        swarms = self._load()
        return swarms.get(swarm_id)

    def save_swarm(self, swarm: SwarmSession) -> None:
        """Save or update a swarm."""
        swarms = self._load()
        swarms[swarm.swarm_id] = swarm
        self._save()

    def remove_swarm(self, swarm_id: str) -> bool:
        """Remove a swarm by ID."""
        swarms = self._load()
        if swarm_id in swarms:
            del swarms[swarm_id]
            self._save()
            return True
        return False

    def get_active_swarms(self) -> list[SwarmSession]:
        """Get all active (running or pending) swarms."""
        swarms = self._load()
        return [
            s for s in swarms.values()
            if s.status.value in ("pending", "running")
        ]
