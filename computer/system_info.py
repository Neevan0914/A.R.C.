"""Read-only system information."""

from __future__ import annotations

from dataclasses import dataclass

import psutil


@dataclass(frozen=True)
class SystemSnapshot:
    cpu_percent: float
    ram_used_gb: float
    ram_total_gb: float
    ram_percent: float
    battery_percent: float | None  # None when the machine has no battery
    plugged_in: bool | None


class SystemMonitor:
    def __init__(self) -> None:
        # The first call only sets the baseline for the next one.
        psutil.cpu_percent(interval=None)

    def read(self, cpu_seconds: float | None = None) -> SystemSnapshot:
        """Read everything now.

        CPU use covers the time since this thread's last call. A caller without
        one should pass `cpu_seconds`, which measures (and blocks) for that long.
        """
        memory = psutil.virtual_memory()
        battery = self._battery()
        return SystemSnapshot(
            cpu_percent=psutil.cpu_percent(interval=cpu_seconds),
            ram_used_gb=(memory.total - memory.available) / 1024**3,
            ram_total_gb=memory.total / 1024**3,
            ram_percent=memory.percent,
            battery_percent=battery.percent if battery else None,
            plugged_in=battery.power_plugged if battery else None,
        )

    @staticmethod
    def _battery():
        try:
            return psutil.sensors_battery()
        except (AttributeError, OSError, RuntimeError):
            return None
