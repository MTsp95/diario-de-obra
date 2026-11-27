"""Entrada do app. Rodar com: streamlit run app/main.py"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))  # permite importar core/, ai/, data/...

import streamlit as st  # noqa: E402

st.set_page_config(page_title="Diário de Obra", page_icon="🏗️", layout="centered")

from app import auth, ui_chat, ui_projects, ui_rdos, ui_status  # noqa: E402

NEW = "➕ Novo projeto"
PAGES = {
    "Conversa do dia": ui_chat,
    "RDOs": ui_rdos,
    "Acompanhamento": ui_status,
    "Projeto e cronograma": ui_projects,
}


def main():
    profile = auth.require_login()
    repo = auth.get_repo()

    st.sidebar.markdown(f"**{profile.get('full_name') or profile.get('email')}**")
    auth.logout_button()

    try:
        projects = repo.list_projects()
    except Exception as exc:
        if "JWT" in str(exc) or "expired" in str(exc).lower():
            st.warning("Sua sessão expirou. Entre de novo.")
            for k in list(st.session_state.keys()):
                del st.session_state[k]
            st.stop()
        raise

    options = {p["id"]: p["name"] for p in projects}
    ids = list(options) + [NEW]
    current = st.session_state.get("project_id")
    index = ids.index(current) if current in ids else (0 if projects else len(ids) - 1)
    choice = st.sidebar.selectbox("Projeto", ids, index=index, format_func=lambda i: options.get(i, NEW))
    st.session_state["project_id"] = None if choice == NEW else choice

    if choice == NEW or not projects:
        page = "Projeto e cronograma"
        st.sidebar.caption("Crie o primeiro projeto para começar.")
    else:
        page = st.sidebar.radio("Menu", list(PAGES), label_visibility="collapsed")
    PAGES[page].render(repo, profile)


main()
