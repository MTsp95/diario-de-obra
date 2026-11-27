"""Cronograma tendência.

Regras (Prompt Mestre, 5.3 e regras 5 a 7):
- Avanço físico abaixo do planejado NÃO muda a tendência. Só impactos
  confirmados pelo usuário mudam.
- Um impacto de 3 dias NÃO soma 3 dias ao término: o efeito real é calculado
  pela lógica do cronograma (folgas, caminho crítico, sucessoras).
- Fica sempre separado: impacto informado, impacto calculado e impacto
  não quantificado (quando não há relações para calcular).
- Impactos simultâneos são calculados juntos (captura as sobreposições).
- A tendência é uma projeção separada: nunca altera baseline nem vigente.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date

from .workcalendar import DEFAULT_WORKDAYS, add_workdays
from .schedule import Activity, ScheduleError, compute_cpm


@dataclass
class Impact:
    activity_id: str
    days: int  # em dias úteis: positivo = atraso, negativo = antecipação
    note: str = ""
    rdo_number: int | None = None

    @property
    def kind(self) -> str:
        return "atraso" if self.days > 0 else "antecipacao"


@dataclass
class ImpactRow:
    impact: Impact
    informed_days: int
    calculated_days: int | None  # None = não quantificado
    status: str  # "calculado" | "nao_quantificado"
    reason: str = ""


@dataclass
class TrendResult:
    vigente_finish: date
    trend_finish: date
    deviation_workdays: int | None  # None = projeção não confiável
    rows: list[ImpactRow] = field(default_factory=list)
    limitations: list[str] = field(default_factory=list)

    @property
    def reliable(self) -> bool:
        return self.deviation_workdays is not None


def compute_trend(
    activities: list[Activity],
    impacts: list[Impact],
    workdays: tuple[int, ...] = DEFAULT_WORKDAYS,
) -> TrendResult:
    vigente_finish = max(a.end for a in activities)
    if not impacts:
        return TrendResult(vigente_finish, vigente_finish, 0)

    by_id = {a.id: a for a in activities}
    limitations: list[str] = []
    try:
        base = compute_cpm(activities, workdays)
    except ScheduleError as exc:
        return TrendResult(
            vigente_finish, vigente_finish, None,
            [ImpactRow(i, i.days, None, "nao_quantificado", str(exc)) for i in impacts],
            [f"Tendência não calculável: {exc}"],
        )
    if base.finish_idx is None:
        limitations.append(
            "Sem relações entre atividades, a tendência não pode ser calculada. "
            "Os impactos ficam registrados como informados e não quantificados."
        )

    rows: list[ImpactRow] = []
    combined: dict[str, int] = {}
    for imp in impacts:
        act = by_id.get(imp.activity_id)
        if act is None:
            rows.append(ImpactRow(imp, imp.days, None, "nao_quantificado", "Atividade não encontrada no cronograma."))
            continue
        row = base.rows[act.id]
        if not row.networked:
            rows.append(
                ImpactRow(imp, imp.days, None, "nao_quantificado",
                          "A atividade não tem relações no cronograma, então o efeito no prazo não pode ser calculado.")
            )
            continue
        alone = compute_cpm(activities, workdays, {act.id: imp.days})
        rows.append(ImpactRow(imp, imp.days, alone.finish_idx - base.finish_idx, "calculado"))
        combined[act.id] = combined.get(act.id, 0) + imp.days

    if not combined:
        if rows:
            limitations.append("Nenhum impacto pôde ser calculado; a data tendência permanece igual à vigente.")
        return TrendResult(vigente_finish, vigente_finish, None if base.finish_idx is None else 0, rows, limitations)

    together = compute_cpm(activities, workdays, combined)
    delta = together.finish_idx - base.finish_idx
    unq = sum(1 for r in rows if r.status == "nao_quantificado")
    if unq:
        limitations.append(f"{unq} impacto(s) não quantificado(s) não entram no cálculo da data tendência.")
    return TrendResult(vigente_finish, add_workdays(vigente_finish, delta, workdays), delta, rows, limitations)
