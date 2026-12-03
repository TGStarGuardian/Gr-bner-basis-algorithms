"""Named-capacity Resources with FIFO-per-resource-set waiting (spec §9.3)."""

from __future__ import annotations

import asyncio
from collections import deque
from contextlib import asynccontextmanager
from dataclasses import dataclass


@dataclass
class _Waiter:
    key: tuple
    needs: dict[str, int]
    fut: asyncio.Future


class ResourcePool:
    def __init__(self, capacities: dict[str, int]):
        self.capacities = dict(capacities)
        self.used = {k: 0 for k in capacities}
        self._waiters: deque[_Waiter] = deque()

    def _fits(self, needs: dict[str, int]) -> bool:
        return all(self.used[r] + n <= self.capacities[r] for r, n in needs.items())

    def _take(self, needs: dict[str, int]) -> None:
        for r, n in needs.items():
            self.used[r] += n

    async def acquire(self, needs: dict[str, int]) -> None:
        for r, n in needs.items():
            if r not in self.capacities:
                raise KeyError(f"unknown resource {r!r}")
            if n > self.capacities[r]:
                raise ValueError(f"resource {r!r}: need {n} exceeds capacity {self.capacities[r]}")
        key = tuple(sorted(needs.items()))
        if not any(w.key == key for w in self._waiters) and self._fits(needs):
            self._take(needs)
            return
        w = _Waiter(key, needs, asyncio.get_running_loop().create_future())
        self._waiters.append(w)
        try:
            await w.fut
        except asyncio.CancelledError:
            if w.fut.done() and not w.fut.cancelled():
                self.release(needs)       # granted just as we were cancelled
            else:
                try:
                    self._waiters.remove(w)
                except ValueError:
                    pass
                self._wake()
            raise

    def release(self, needs: dict[str, int]) -> None:
        for r, n in needs.items():
            self.used[r] -= n
        self._wake()

    def _wake(self) -> None:
        blocked: set[tuple] = set()
        for w in list(self._waiters):
            if w.key in blocked:
                continue
            if w.fut.done():
                self._waiters.remove(w)
                continue
            if self._fits(w.needs):
                self._take(w.needs)
                self._waiters.remove(w)
                w.fut.set_result(None)
            else:
                blocked.add(w.key)

    @asynccontextmanager
    async def hold(self, needs: dict[str, int]):
        await self.acquire(needs)
        try:
            yield
        finally:
            self.release(needs)

    def waiting(self) -> int:
        return len(self._waiters)
