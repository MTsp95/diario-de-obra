"""Avanço físico: planejado, realizado e atividades sem atualização.

Regras:
- O avanço realizado vive num registro próprio e NUNCA altera o cronograma
  vigente nem a tendência (decisão D2).
- Quantidade só vira percentual se a quantidade total da atividade for
  conhecida (decisão D3).
- Concluir (100%) exige confirmação do usuário (feita antes de chegar aqui).
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date

from .workcalendar import DEFAULT_WORKDAYS, count_workdays
from .schedule import Activity, CPMResult


def pct_from_quantity(qty_done: float, total_qty: float | None) -> float | None:
    """Percentual a partir da quantidade, ou None se não há total válido."""
    if total_qty is None or total_qty <= 0:
        return None
    return max(0.0, min(100.0, qty_done / total_qty * 100.0))


@dataclass
class ActivityProgress:
    pct: float | None  # None = sem medição
    qty_done: float
    last_update: date | None
    source: str  # "concluida" | "percentual" | "quantidade" | "sem_medicao"


def consolidate(entries: list[dict], activities: list[Activity]) -> dict[str, ActivityProgress]:
    """Junta os registros de avanço (só de RDOs aprovados) por atividade.

    Cada registro: {activity_id, rdo_date (date), qty (opcional), pct (opcional), completed (bool)}.
    Prioridade: concluída > último percentual informado > quantidade acumulada / total.
    """
    by_id = {a.id: a for a in activities}
    out: dict[str, ActivityProgress] = {}
    for aid, act in by_id.items():
        mine = sorted((e for e in entries if e["activity_id"] == aid), key=lambda e: e["rdo_date"])
        if not mine:
            out[aid] = ActivityProgress(None, 0.0, None, "sem_medicao")
            continue
        qty = sum(float(e.get("qty") or 0) for e in mine)
        last = mine[-1]["rdo_date"]
        if any(e.get("completed") for e in mine):
            out[aid] = ActivityProgress(100.0, qty, last, "concluida")
            continue
        pcts = [e for e in mine if e.get("pct") is not None]
        if pcts:
            out[aid] = ActivityProgress(float(pcts[-1]["pct"]), qty, last, "percentual")
            continue
        pct = pct_from_quantity(qty, act.total_qty)
        out[aid] = ActivityProgress(pct, qty, last, "quantidade" if pct is not None else "sem_medicao")
    return out


def _weight(a: Activity) -> int:
    return max(a.duration, 0)


def planned_progress(
    activities: list[Activity], as_of: date, workdays: tuple[int, ...] = DEFAULT_WORKDAYS
) -> float:
    """Avanço planejado (0-100) em uma data, ponderado pela duração das atividades."""
    total_w = sum(_weight(a) for a in activities)
    if total_w == 0:
        return 0.0
    acc = 0.0
    for a in activities:
        if as_of < a.start:
            frac = 0.0
        elif as_of >= a.end:
            frac = 1.0
        else:
            frac = count_workdays(a.start, as_of, workdays) / max(count_workdays(a.start, a.end, workdays), 1)
        acc += _weight(a) * frac
    return acc / total_w * 100.0


def realized_progress(
    activities: list[Activity], progress: dict[str, ActivityProgress]
) -> tuple[float, int]:
    """Avanço realizado (0-100) ponderado pela duração + nº de atividades sem medição."""
    total_w = sum(_weight(a) for a in activities)
    if total_w == 0:
        return 0.0, 0
    acc = 0.0
    unmeasured = 0
    for a in activities:
        p = progress.get(a.id)
        if p is None or p.pct is None:
            unmeasured += 1
            continue
        acc += _weight(a) * p.pct / 100.0
    return acc / total_w * 100.0, unmeasured


def stale_activities(
    activities: list[Activity],
    cpm: CPMResult | None,
    progress: dict[str, ActivityProgress],
    as_of: date,
    min_workdays_without_update: int = 3,
    limit: int = 3,
    workdays: tuple[int, ...] = DEFAULT_WORKDAYS,
) -> list[Activity]:
    """Atividades em andamento sem atualização recente e relevantes para o prazo.

    A ausência de informação NÃO é tratada como ausência de execução: aqui só
    se decide se vale perguntar. Critério: deveria estar em execução (ou já
    iniciou e não concluiu), está há N dias úteis sem atualização e, quanto
    menor a folga, maior a prioridade (crítica primeiro).
    """
    candidates: list[tuple[int, Activity]] = []
    for a in activities:
        p = progress.get(a.id)
        if p is not None and p.pct is not None and p.pct >= 100:
            continue
        in_window = a.start <= as_of <= a.end
        started = p is not None and p.last_update is not None
        if not (in_window or started):
            continue
        if p is not None and p.last_update is not None:
            gap = count_workdays(p.last_update, as_of, workdays) - 1
        else:
            gap = count_workdays(a.start, as_of, workdays) - 1
        if gap < min_workdays_without_update:
            continue
        row = cpm.rows.get(a.id) if cpm else None
        float_days = row.total_float if row and row.total_float is not None else 999
        candidates.append((float_days, a))
    candidates.sort(key=lambda t: (t[0], t[1].end))
    return [a for _, a in candidates[:limit]]
