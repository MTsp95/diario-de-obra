"""Resumo compacto do prazo (seção 8.10 do Prompt Mestre), usado no RDO e na tela de acompanhamento."""
from __future__ import annotations

from datetime import date


def fmt_date(d: date | None, fmt: str = "%d/%m/%y") -> str:
    return d.strftime(fmt) if d else "-"


def deviation_label(deviation: int | None) -> str:
    if deviation is None:
        return "não calculável"
    if deviation == 0:
        return "0 dia"
    return f"{deviation:+d} dia(s) útil(eis)"


def summarize(status: dict) -> dict | None:
    """Converte o resultado de services.project_status em campos prontos para exibir."""
    if status.get("empty"):
        return None
    t = status["trend"]
    return {
        "baseline_label": status["baseline_label"],
        "baseline_start": status["baseline_start"],
        "baseline_finish": status["baseline_finish"],
        "trend_finish": t.trend_finish if t.reliable else None,
        "deviation": t.deviation_workdays,
        "deviation_label": deviation_label(t.deviation_workdays),
        "planned": status["planned"],
        "realized": status["realized"],
    }
