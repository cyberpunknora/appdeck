"""Лёгкие тайминги для ``--profile`` без накладных расходов в обычном режиме.

Модуль намеренно не импортирует ничего тяжёлого: его можно подключить в
``main.py`` до PySide6 и контроллера. Пока ``ENABLED`` ложно, все вызовы —
один ``if`` и возврат.
"""

from __future__ import annotations

import sys
import time

START = time.perf_counter()
ENABLED = False
_marks: list[tuple[str, float]] = []


def enable(flag: bool = True) -> None:
    """Включить или выключить вывод таймингов."""

    global ENABLED
    ENABLED = bool(flag)


def now() -> float:
    """Монотонная точка отсчёта для ``measure``."""

    return time.perf_counter()


def _print(label: str, milliseconds: float, *, detail: str = "") -> None:
    suffix = f" ({detail})" if detail else ""
    print(
        f"[profile] {label}: {milliseconds:.2f} ms{suffix}",
        file=sys.stderr,
        flush=True,
    )


def mark(label: str, *, detail: str = "") -> float:
    """Отметить момент от старта процесса; вернуть текущее время."""

    current = time.perf_counter()
    if ENABLED:
        elapsed = (current - START) * 1000.0
        _marks.append((label, elapsed))
        _print(label, elapsed, detail=detail)
    return current


def measure(label: str, since: float, *, detail: str = "") -> float:
    """Вывести длительность операции от ``since`` до текущего момента."""

    if not ENABLED:
        return since
    current = time.perf_counter()
    _print(label, (current - since) * 1000.0, detail=detail)
    return current


def marks() -> list[tuple[str, float]]:
    """Сохранённые отметки (для тестов и отчётов)."""

    return list(_marks)


def reset() -> None:
    """Очистить историю отметок (не сбрасывая ``START``)."""

    _marks.clear()
