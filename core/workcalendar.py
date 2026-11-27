"""Calendário simples: apenas dias úteis da semana (sem calendários especiais).

Convenção: weekday() do Python, 0 = segunda ... 6 = domingo.
Por padrão, os dias de trabalho são segunda a sexta.
"""
from __future__ import annotations

from datetime import date, timedelta

DEFAULT_WORKDAYS: tuple[int, ...] = (0, 1, 2, 3, 4)


def is_workday(d: date, workdays: tuple[int, ...] = DEFAULT_WORKDAYS) -> bool:
    return d.weekday() in workdays


def next_workday(d: date, workdays: tuple[int, ...] = DEFAULT_WORKDAYS) -> date:
    """Devolve o próprio dia, se for útil, ou o próximo dia útil."""
    while not is_workday(d, workdays):
        d += timedelta(days=1)
    return d


def add_workdays(d: date, n: int, workdays: tuple[int, ...] = DEFAULT_WORKDAYS) -> date:
    """Move n dias úteis a partir de d (n negativo volta no tempo)."""
    step = 1 if n >= 0 else -1
    remaining = abs(n)
    cur = d
    while remaining:
        cur += timedelta(days=step)
        if is_workday(cur, workdays):
            remaining -= 1
    return cur


def count_workdays(start: date, end: date, workdays: tuple[int, ...] = DEFAULT_WORKDAYS) -> int:
    """Quantidade de dias úteis entre start e end, ambos incluídos."""
    if end < start:
        return 0
    total = 0
    cur = start
    while cur <= end:
        if is_workday(cur, workdays):
            total += 1
        cur += timedelta(days=1)
    return total


def workday_index(d: date, epoch: date, workdays: tuple[int, ...] = DEFAULT_WORKDAYS) -> int:
    """Número de dias úteis entre epoch (índice 0) e d, sem contar d."""
    if d >= epoch:
        return count_workdays(epoch, d - timedelta(days=1), workdays)
    return -count_workdays(d, epoch - timedelta(days=1), workdays)


def date_of_index(i: int, epoch: date, workdays: tuple[int, ...] = DEFAULT_WORKDAYS) -> date:
    """Inverso de workday_index para um dia útil."""
    return add_workdays(epoch, i, workdays)
