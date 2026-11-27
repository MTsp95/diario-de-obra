"""Modelo de cronograma e cálculo de folgas / caminho crítico (método CPM).

Regras (do Prompt Mestre):
- O sistema NÃO inventa relações ausentes. Atividade sem nenhuma relação (nem
  predecessora, nem sucessora) fica com folga "não calculada".
- Neste MVP só existe a relação término-início (FS), sem defasagem.
- Atividades sem predecessoras começam na data informada no arquivo.
- Atividades com predecessoras começam quando a última predecessora termina.
- Durações são em dias úteis.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from graphlib import CycleError, TopologicalSorter

from .workcalendar import (
    DEFAULT_WORKDAYS,
    next_workday,
    workday_index,
)


class ScheduleError(Exception):
    pass


@dataclass
class Activity:
    id: str
    name: str
    start: date
    end: date
    duration: int  # dias úteis
    predecessors: list[str] = field(default_factory=list)
    discipline: str = ""
    responsible: str = ""
    total_qty: float | None = None
    unit: str = ""
    parent: str = ""


@dataclass(frozen=True)
class CPMRow:
    es: int
    ef: int
    ls: int | None
    lf: int | None
    total_float: int | None  # None = não calculada (atividade sem relações)
    critical: bool
    networked: bool


@dataclass
class CPMResult:
    rows: dict[str, CPMRow]
    finish_idx: int | None
    epoch: date
    notes: list[str]


def compute_cpm(
    activities: list[Activity],
    workdays: tuple[int, ...] = DEFAULT_WORKDAYS,
    duration_delta: dict[str, int] | None = None,
) -> CPMResult:
    """Calcula datas mais cedo/tarde e folga total.

    duration_delta soma (ou subtrai) dias úteis na duração de atividades
    específicas. É assim que a tendência avalia o efeito real de um impacto.
    """
    if not activities:
        raise ScheduleError("Cronograma vazio.")
    duration_delta = duration_delta or {}
    by_id = {a.id: a for a in activities}
    if len(by_id) != len(activities):
        raise ScheduleError("Há identificadores de atividade repetidos.")

    for a in activities:
        for p in a.predecessors:
            if p not in by_id:
                raise ScheduleError(f"A atividade {a.id} cita a predecessora {p}, que não existe.")

    succs: dict[str, list[str]] = {a.id: [] for a in activities}
    for a in activities:
        for p in a.predecessors:
            succs[p].append(a.id)

    try:
        order = list(TopologicalSorter({a.id: set(a.predecessors) for a in activities}).static_order())
    except CycleError as exc:
        raise ScheduleError("As relações entre atividades formam um ciclo.") from exc

    epoch = next_workday(min(a.start for a in activities), workdays)

    def dur(a: Activity) -> int:
        d = a.duration + duration_delta.get(a.id, 0)
        return max(1, d) if a.duration > 0 else max(0, d)

    es: dict[str, int] = {}
    ef: dict[str, int] = {}
    for aid in order:
        a = by_id[aid]
        if a.predecessors:
            es[aid] = max(ef[p] for p in a.predecessors)
        else:
            es[aid] = workday_index(next_workday(a.start, workdays), epoch, workdays)
        ef[aid] = es[aid] + dur(a)

    networked = {aid for aid in by_id if by_id[aid].predecessors or succs[aid]}
    notes: list[str] = []
    if not networked:
        notes.append(
            "O cronograma não tem relações entre atividades: folgas e caminho crítico não podem ser calculados."
        )
        rows = {
            aid: CPMRow(es[aid], ef[aid], None, None, None, False, False) for aid in by_id
        }
        return CPMResult(rows, None, epoch, notes)

    isolated = len(by_id) - len(networked)
    if isolated:
        notes.append(f"{isolated} atividade(s) sem relações: folga não calculada (o sistema não inventa relações).")

    finish = max(ef[aid] for aid in networked)
    ls: dict[str, int] = {}
    lf: dict[str, int] = {}
    for aid in reversed(order):
        if aid not in networked:
            continue
        lf[aid] = min((ls[s] for s in succs[aid]), default=finish)
        ls[aid] = lf[aid] - dur(by_id[aid])

    rows = {}
    for aid in by_id:
        if aid in networked:
            tf = ls[aid] - es[aid]
            rows[aid] = CPMRow(es[aid], ef[aid], ls[aid], lf[aid], tf, tf == 0, True)
        else:
            rows[aid] = CPMRow(es[aid], ef[aid], None, None, None, False, False)
    return CPMResult(rows, finish, epoch, notes)
