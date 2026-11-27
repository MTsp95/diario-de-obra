"""Tela: acompanhamento do prazo (só RDOs aprovados). Mostra o que é fato, cálculo ou limitação."""
from __future__ import annotations

from datetime import date

import pandas as pd
import streamlit as st

from app.common import DATE_FMT, current_project, load_status
from reports.schedule_summary import deviation_label, fmt_date
from services import rdo_service as svc

SOURCE_LABEL = {"concluida": "concluída (confirmada)", "percentual": "percentual informado",
                "quantidade": "calculado: quantidade ÷ total", "sem_medicao": "sem medição"}


def render(repo, profile):
    project = current_project(repo)
    if project is None:
        st.info("Crie ou escolha um projeto na barra lateral.")
        return
    status = load_status(repo, project)
    if status["empty"]:
        st.info("Importe o cronograma para acompanhar o prazo.")
        return
    t = status["trend"]

    st.header("Acompanhamento do prazo")
    st.caption("Considera somente RDOs aprovados. Rascunhos não entram nos indicadores oficiais.")

    c1, c2, c3 = st.columns(3)
    c1.metric("Término da baseline", fmt_date(status["baseline_finish"], DATE_FMT))
    c2.metric("Tendência de término", fmt_date(t.trend_finish, DATE_FMT) if t.reliable else "não calculável")
    c3.metric("Desvio", deviation_label(t.deviation_workdays))

    st.markdown("**Avanço físico**")
    st.progress(min(status["planned"], 100.0) / 100, text=f"Planejado: {status['planned']:.0f}%  (cálculo)")
    st.progress(min(status["realized"], 100.0) / 100, text=f"Realizado: {status['realized']:.0f}%  (de RDOs aprovados)")
    if status["unmeasured"]:
        st.caption(f"{status['unmeasured']} atividade(s) ainda sem medição entram como 0% no realizado.")
    st.caption("Avanço abaixo do planejado é um desvio registrado, mas não altera a tendência por si só. "
               "A tendência só muda com impacto confirmado, calculado pela lógica do cronograma.")

    st.markdown("**Impactos no prazo**")
    if t.rows:
        st.dataframe(pd.DataFrame([{
            "RDO": r.impact.rdo_number, "Atividade": r.impact.activity_id,
            "Tipo": "Antecipação" if r.informed_days < 0 else "Atraso",
            "Informado (dias úteis)": abs(r.informed_days),
            "Calculado (dias úteis)": "não quantificado" if r.calculated_days is None else abs(r.calculated_days),
            "Observação": r.reason or r.impact.note,
        } for r in t.rows]), hide_index=True, use_container_width=True)
    else:
        st.caption("Nenhum impacto confirmado até agora.")
    for lim in t.limitations:
        st.warning(lim)

    st.markdown("**Atividades**")
    cpm, progress = status["cpm"], status["progress"]
    st.dataframe(pd.DataFrame([{
        "Código": a.id, "Atividade": a.name, "Responsável": a.responsible,
        "Folga (dias úteis)": (cpm.rows[a.id].total_float if cpm and cpm.rows[a.id].total_float is not None else "não calculada"),
        "Crítica": "Sim" if cpm and cpm.rows[a.id].critical else "",
        "Avanço": f"{progress[a.id].pct:.0f}%" if progress[a.id].pct is not None else "—",
        "Origem do avanço": SOURCE_LABEL[progress[a.id].source],
    } for a in status["activities"]]), hide_index=True, use_container_width=True)

    rdos = repo.list_rdos(project["id"])
    missing = svc.missing_rdo_dates(rdos, date.today(), window=14)
    if missing:
        st.markdown("**Dias úteis sem RDO (últimos 14 dias)**")
        st.caption(", ".join(d.strftime("%d/%m") for d in missing) + " — apenas informativo.")
    pend = [r for r in rdos if r["status"] == "submitted"]
    if pend:
        st.info(f"{len(pend)} RDO(s) aguardando aprovação.")
