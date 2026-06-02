"""Abstract base class for all feed adapters."""
from __future__ import annotations

from abc import ABC, abstractmethod
from enum import Enum
from typing import AsyncIterator

from shared.schemas import NormalizedTick


class FeedHealth(str, Enum):
    HEALTHY = "HEALTHY"
    UNHEALTHY = "UNHEALTHY"
    DOWN = "DOWN"
    RECOVERY_PENDING = "RECOVERY_PENDING"


class FeedAdapter(ABC):
    source_id: str  # must match DSR registration

    @abstractmethod
    async def connect(self) -> bool: ...

    @abstractmethod
    def stream(self) -> AsyncIterator[NormalizedTick]: ...

    @abstractmethod
    async def health_check(self) -> FeedHealth: ...

    @abstractmethod
    async def disconnect(self) -> None: ...
