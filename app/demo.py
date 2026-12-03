"""VERSÃO DEMO: abre sem login, sem Supabase e sem Gemini.

Rodar: streamlit run app/demo.py
Os dados ficam só na memória do servidor e somem quando o app reinicia. Todos que abrirem o link
enxergam os mesmos dados (é uma demonstração, não um ambiente de trabalho). IA simulada por palavras-chave.
"""
import sys
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import streamlit as st  # noqa: E402

st.set_page_config(page_title="Diário de Obra (demo)", page_icon="🏗️", layout="centered")

from app import ui_chat, ui_projects, ui_rdos, ui_status  # noqa: E402
from core.importer import read_schedule  # noqa: E402
from data.repository import InMemoryRepository  # noqa: E402
from services import rdo_service as svc  # noqa: E402

PROFILE = {"user_id": "demo-user", "company_id": "demo-company", "full_name": "Usuário Demo",
           "roles": ["planner", "rdo_owner", "approver"], "discipline": "Mecânica", "email": "demo@exemplo.com"}
NEW = "➕ Novo projeto"
PAGES = {"Conversa do dia": ui_chat, "RDOs": ui_rdos, "Acompanhamento": ui_status,
         "Projeto e cronograma": ui_projects}


def _last_workday(d: date) -> date:
    while d.weekday() > 4:
        d -= timedelta(days=1)
    return d


@st.cache_resource
def _repo() -> InMemoryRepository:
    """Cria o projeto de exemplo e um RDO já aprovado, para as telas não começarem vazias."""
    repo = InMemoryRepository("demo-user", "demo-company")
    proj = repo.create_project({"name": "Casa de máquinas (exemplo fictício)", "code": "DEMO-01",
                                "client": "Cliente Exemplo", "company_name": "Empresa Exemplo"})
    result = read_schedule(str(ROOT / "exemplos" / "cronograma-teste.xlsx"))
    repo.save_initial_schedule(proj["id"], svc.activities_to_rows(result.activities))
    acts = {a.id: a for a in result.activities}

    d = _last_workday(date(2026, 11, 5))
    c = svc.empty_rdo_content(d, proj, "Usuário Demo")
    svc.merge_confirmed_activity(c, {"qty": 45, "unit": "m"}, acts["A10"])
    svc.merge_confirmed_activity(c, {"pct": 20}, acts["A20"])
    c["labor"] = [{"company": "Montagens Ltda", "discipline": "Mecânica", "role": "montadores", "count": 12,
                   "activity_id": None}]
    c["weather"] = {"temperature": "24 °C", "conditions": "Parcialmente nublado", "local_note": "",
                    "source": "informado pelo usuário"}
    c["occurrences"] = [{"text": "Atraso na entrega de suportes", "category": "fornecimento", "activity_id": "A20",
                         "may_affect_deadline": True, "affects_deadline": True, "impact_days": 3,
                         "impact_kind": "atraso"}]
    rdo = repo.create_rdo(proj["id"], d, c)
    svc.submit_rdo(repo, rdo["id"])
    svc.approve_rdo(repo, rdo["id"], PROFILE["user_id"])
    return repo


def main():
    st.session_state["demo"] = True
    repo = _repo()
    st.sidebar.markdown("**Modo demonstração**")
    st.sidebar.caption("Sem login. A IA é simulada (palavras-chave). Os dados são fictícios e somem ao reiniciar.")

    projects = repo.list_projects()
    options = {p["id"]: p["name"] for p in projects}
    ids = list(options) + [NEW]
    current = st.session_state.get("project_id")
    index = ids.index(current) if current in ids else 0
    choice = st.sidebar.selectbox("Projeto", ids, index=index, format_func=lambda i: options.get(i, NEW))
    st.session_state["project_id"] = None if choice == NEW else choice
    if choice == NEW:
        page = "Projeto e cronograma"
        st.sidebar.caption("Crie o projeto e importe o cronograma.")
    else:
        page = st.sidebar.radio("Menu", list(PAGES), label_visibility="collapsed")
    st.info("Versão de demonstração com dados fictícios. Tente em “Conversa do dia”: “Instalamos 30 metros de "
            "tubulação e tivemos atraso na entrega das conexões”, depois revise, envie e aprove em “RDOs”. "
            "Para usar outro cronograma, escolha “➕ Novo projeto” no menu lateral e importe a planilha.", icon="ℹ️")
    PAGES[page].render(repo, PROFILE)


main()
