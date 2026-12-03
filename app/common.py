"""Peças compartilhadas entre as telas."""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

import streamlit as st

from ai.provider import AIError, GeminiProvider
from services import rdo_service as svc

STATUS_LABEL = {
    "draft": "Rascunho", "submitted": "Aguardando aprovação",
    "returned": "Devolvido para correção", "approved": "Aprovado",
}
CATEGORY_OPTIONS = ["atraso", "fornecimento", "interferencia", "seguranca",
                    "qualidade", "restricao", "paralisacao", "outro"]
CATEGORY_LABEL = {
    "atraso": "Atraso", "fornecimento": "Fornecimento", "interferencia": "Interferência",
    "seguranca": "Segurança", "qualidade": "Qualidade", "restricao": "Restrição",
    "paralisacao": "Paralisação", "outro": "Outro",
}
BRT = timezone(timedelta(hours=-3))  # horário de Brasília (sem horário de verão desde 2019)


def today() -> date:
    """Data de hoje em Brasília. O servidor do Streamlit Cloud roda em UTC e erraria o dia à noite."""
    return datetime.now(BRT).date()


DATE_FMT = "%d/%m/%y"  # formato configurável (DD/MM/AA) fica para a segunda etapa


@st.cache_resource
def _gemini() -> GeminiProvider:
    try:
        return GeminiProvider(st.secrets["GEMINI_API_KEY"], st.secrets.get("GEMINI_MODEL", "gemini-2.5-flash"))
    except KeyError as exc:
        raise AIError("Falta a chave GEMINI_API_KEY nos secrets.") from exc


def get_provider():
    """Na demo usa a IA simulada; no app real, o Gemini."""
    if st.session_state.get("demo"):
        from ai.demo_provider import DemoProvider

        return DemoProvider()
    return _gemini()


def has_role(profile: dict, role: str) -> bool:
    return role in (profile.get("roles") or [])


def current_project(repo) -> dict | None:
    pid = st.session_state.get("project_id")
    return next((p for p in repo.list_projects() if p["id"] == pid), None)


def project_workdays(project: dict) -> tuple[int, ...]:
    return tuple(project.get("work_days") or (0, 1, 2, 3, 4))


def activity_label(a) -> str:
    return f"{a.id} · {a.name}"


def load_status(repo, project: dict, as_of: date | None = None) -> dict:
    return svc.project_status(repo, project["id"], as_of or today(), project_workdays(project))
