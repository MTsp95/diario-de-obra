"""Tela: projeto e cronograma (cadastro simples, importação com prévia, responsável e quantidade total)."""
from __future__ import annotations

from io import BytesIO

import pandas as pd
import streamlit as st

from app.common import DATE_FMT, current_project, load_status
from core.importer import read_schedule
from data.repository import RepoError
from services import rdo_service as svc


def _template_bytes() -> bytes:
    df = pd.DataFrame([
        {"codigo": "A10", "atividade": "Instalação das tubulações", "inicio": "03/11/2026", "duracao": 15,
         "predecessoras": "", "disciplina": "Mecânica", "responsavel": "Fulano", "quantidade_total": 600, "unidade": "m"},
        {"codigo": "A20", "atividade": "Montagem dos suportes", "inicio": "03/11/2026", "duracao": 10,
         "predecessoras": "", "disciplina": "Mecânica", "responsavel": "Fulano", "quantidade_total": "", "unidade": ""},
        {"codigo": "A40", "atividade": "Testes de pressão", "inicio": "24/11/2026", "duracao": 8,
         "predecessoras": "A10;A20", "disciplina": "Mecânica", "responsavel": "Ciclano", "quantidade_total": "", "unidade": ""},
    ])
    buf = BytesIO()
    df.to_excel(buf, index=False)
    return buf.getvalue()


def new_project_form(repo):
    st.subheader("Novo projeto")
    with st.form("new_project"):
        name = st.text_input("Nome do projeto *")
        col1, col2 = st.columns(2)
        code = col1.text_input("Código")
        client = col2.text_input("Cliente")
        company_name = st.text_input("Empresa responsável")
        description = st.text_area("Descrição / escopo", height=80)
        location = st.text_input("Localização (cidade/endereço)")
        c1, c2 = st.columns(2)
        start = c1.date_input("Início contratual", value=None, format="DD/MM/YYYY")
        end = c2.date_input("Término contratual", value=None, format="DD/MM/YYYY")
        contractors = st.text_area("Contratadas (uma por linha: nome - disciplina)", height=80)
        ok = st.form_submit_button("Criar projeto", type="primary")
    if ok:
        if not name.strip():
            st.error("Informe o nome do projeto.")
            return
        rows = []
        for line in contractors.splitlines():
            if line.strip():
                n, _, d = line.partition("-")
                rows.append({"name": n.strip(), "discipline": d.strip()})
        project = repo.create_project({
            "name": name.strip(), "code": code.strip(), "client": client.strip(), "company_name": company_name.strip(), "description": description.strip(),
            "location": location.strip(), "contract_start": start.isoformat() if start else None,
            "contract_end": end.isoformat() if end else None, "contractors": rows,
        })
        st.session_state["project_id"] = project["id"]
        st.success("Projeto criado. Agora importe o cronograma.")
        st.rerun()


def render(repo, profile):
    project = current_project(repo)
    if project is None:
        new_project_form(repo)
        return

    st.header(project["name"])
    rows = repo.list_activities(project["id"])
    if not rows:
        _import_section(repo, project)
    else:
        _schedule_section(repo, project, profile)


def _import_section(repo, project):
    st.subheader("Importar cronograma")
    st.caption("Excel (.xlsx) ou CSV. Colunas: código, atividade, início, duração (dias úteis), predecessoras "
               "(separadas por ;), disciplina, responsável, quantidade_total e unidade. "
               "O sistema não inventa relações: sem predecessoras informadas, a folga não é calculada.")
    st.download_button("Baixar planilha-modelo", _template_bytes(), "modelo-cronograma.xlsx")
    up = st.file_uploader("Arquivo do cronograma", type=["xlsx", "csv"])
    if not up:
        return
    result = read_schedule(up)
    for issue in result.issues:
        (st.error if issue.level == "erro" else st.warning)(issue.message)
    if not result.activities:
        return
    st.markdown(f"**Prévia: {len(result.activities)} atividades lidas.** Confira antes de confirmar.")
    st.dataframe(pd.DataFrame([{
        "Código": a.id, "Atividade": a.name, "Início": a.start.strftime(DATE_FMT), "Término": a.end.strftime(DATE_FMT),
        "Dur. (dias úteis)": a.duration, "Predecessoras": ", ".join(a.predecessors) or "—",
        "Disciplina": a.discipline, "Responsável": a.responsible,
    } for a in result.activities]), hide_index=True, use_container_width=True)
    if st.button("Confirmar e criar a Linha de Base Inicial", type="primary", disabled=result.has_errors):
        try:
            repo.save_initial_schedule(project["id"], svc.activities_to_rows(result.activities))
            st.success("Cronograma importado. A Linha de Base Inicial foi registrada.")
            st.rerun()
        except RepoError as exc:
            st.error(str(exc))


def _schedule_section(repo, project, profile):
    status = load_status(repo, project)
    acts, cpm = status["activities"], status["cpm"]
    st.caption(f"{status['baseline_label']} registrada · {len(acts)} atividades. "
               "A baseline não pode ser alterada.")
    for note in (cpm.notes if cpm else []):
        st.info(note)

    df = pd.DataFrame([{
        "Código": a.id, "Atividade": a.name, "Início": a.start.strftime(DATE_FMT), "Término": a.end.strftime(DATE_FMT),
        "Dur.": a.duration,
        "Folga (dias úteis)": (cpm.rows[a.id].total_float if cpm and cpm.rows[a.id].total_float is not None else None),
        "Crítica": "Sim" if cpm and cpm.rows[a.id].critical else "",
        "Responsável pelo avanço": a.responsible, "Qtd. total": a.total_qty, "Un.": a.unit,
    } for a in acts])
    st.markdown("**Atividades** (folga e caminho crítico são calculados pelo sistema; "
                "ao lado, defina o responsável pelo avanço e a quantidade total, que são opcionais).")
    can_edit = "planner" in (profile.get("roles") or [])
    edited = st.data_editor(
        df, hide_index=True, use_container_width=True, key="sched_editor",
        disabled=[c for c in df.columns if c not in ("Responsável pelo avanço", "Qtd. total", "Un.")] if can_edit else True,
    )
    if can_edit and st.button("Salvar responsável e quantidade total"):
        n = 0
        for old, new in zip(df.to_dict("records"), edited.to_dict("records")):
            qty = new["Qtd. total"]
            qty = None if pd.isna(qty) or qty == "" else float(qty)
            if (old["Responsável pelo avanço"], old["Qtd. total"], old["Un."]) != (
                    new["Responsável pelo avanço"], new["Qtd. total"], new["Un."]):
                repo.update_activity_meta(project["id"], new["Código"], str(new["Responsável pelo avanço"] or ""),
                                          qty, str(new["Un."] or ""))
                n += 1
        st.success(f"{n} atividade(s) atualizada(s).")
        st.rerun()
