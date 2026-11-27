"""Login (Supabase Auth, e-mail e senha) e criação do acesso aos dados do usuário."""
from __future__ import annotations

import streamlit as st

from data.supabase_repo import SupabaseRepository


def _client():
    from supabase import create_client

    return create_client(st.secrets["SUPABASE_URL"], st.secrets["SUPABASE_ANON_KEY"])


def _logout():
    for key in list(st.session_state.keys()):
        del st.session_state[key]


def require_login() -> dict:
    """Mostra a tela de login se for preciso e devolve o perfil do usuário logado."""
    if "profile" in st.session_state:
        return st.session_state["profile"]

    st.title("🏗️ Diário de Obra")
    st.caption("Acesso restrito aos testadores.")
    with st.form("login"):
        email = st.text_input("E-mail")
        password = st.text_input("Senha", type="password")
        go = st.form_submit_button("Entrar", type="primary", use_container_width=True)
    if go:
        try:
            sb = _client()
            res = sb.auth.sign_in_with_password({"email": email.strip(), "password": password})
            try:  # garante que as consultas usem o token do usuário (regras de acesso do banco)
                sb.postgrest.auth(res.session.access_token)
            except Exception:
                pass
            rows = sb.table("profiles").select("*").eq("user_id", res.user.id).execute().data or []
        except Exception:
            st.error("E-mail ou senha incorretos, ou o servidor não respondeu. Tente de novo.")
            st.stop()
        if not rows:
            st.error("Seu usuário existe, mas não está vinculado a uma empresa. Veja o README (passo 4).")
            st.stop()
        profile = {**rows[0], "email": res.user.email}
        st.session_state["sb"] = sb
        st.session_state["profile"] = profile
        st.rerun()
    st.stop()


def get_repo() -> SupabaseRepository:
    p = st.session_state["profile"]
    return SupabaseRepository(st.session_state["sb"], p["company_id"], p["user_id"])


def logout_button():
    if st.sidebar.button("Sair", use_container_width=True):
        _logout()
        st.rerun()
