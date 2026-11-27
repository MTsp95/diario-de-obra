"""Contrato de acesso aos dados + versão em memória (usada nos testes).

O restante do sistema só conhece este contrato. Hoje quem o implementa em
produção é o Supabase (data/supabase_repo.py).

Estados do RDO: draft -> submitted -> approved. De submitted pode voltar a
returned (devolvido) e daí a submitted de novo. Aprovado é imutável.
"""
from __future__ import annotations

import copy
import uuid
from datetime import date, datetime, timezone
from typing import Protocol

EDITABLE_STATUS = ("draft", "returned")


class RepoError(Exception):
    pass


class Repository(Protocol):
    def list_projects(self) -> list[dict]: ...
    def create_project(self, data: dict) -> dict: ...
    def save_initial_schedule(self, project_id: str, activities: list[dict]) -> None: ...
    def list_activities(self, project_id: str) -> list[dict]: ...
    def get_baseline(self, project_id: str) -> dict | None: ...
    def update_activity_meta(self, project_id: str, code: str, responsible: str,
                             total_qty: float | None, unit: str) -> None: ...
    def list_rdos(self, project_id: str) -> list[dict]: ...
    def get_rdo(self, rdo_id: str) -> dict: ...
    def create_rdo(self, project_id: str, rdo_date: date, content: dict) -> dict: ...
    def update_rdo_content(self, rdo_id: str, content: dict) -> dict: ...
    def set_rdo_status(self, rdo_id: str, status: str, **fields) -> dict: ...
    def add_progress_entries(self, project_id: str, entries: list[dict]) -> None: ...
    def list_progress_entries(self, project_id: str) -> list[dict]: ...
    def add_impacts(self, project_id: str, impacts: list[dict]) -> None: ...
    def list_impacts(self, project_id: str) -> list[dict]: ...
    def save_messages(self, rdo_id: str, messages: list[dict]) -> None: ...
    def get_messages(self, rdo_id: str) -> list[dict]: ...
    def upload_file(self, path: str, data: bytes, content_type: str) -> str: ...
    def download_file(self, path: str) -> bytes: ...


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


class InMemoryRepository:
    """Implementação simples para testes. Reproduz as regras de bloqueio do banco."""

    def __init__(self, user_id: str = "u1", company_id: str = "c1"):
        self.user_id, self.company_id = user_id, company_id
        self.projects: dict[str, dict] = {}
        self.activities: dict[str, list[dict]] = {}
        self.baselines: dict[str, dict] = {}
        self.rdos: dict[str, dict] = {}
        self.progress: dict[str, list[dict]] = {}
        self.impacts: dict[str, list[dict]] = {}
        self.messages: dict[str, list[dict]] = {}
        self.files: dict[str, bytes] = {}

    # projetos e cronograma
    def list_projects(self):
        return [copy.deepcopy(p) for p in self.projects.values()]

    def create_project(self, data):
        p = {"id": str(uuid.uuid4()), "company_id": self.company_id, "status": "active",
             "work_days": [0, 1, 2, 3, 4], **data}
        self.projects[p["id"]] = p
        return copy.deepcopy(p)

    def save_initial_schedule(self, project_id, activities):
        if project_id in self.baselines:
            raise RepoError("Este projeto já tem Linha de Base. Replanejamento fica para a segunda etapa.")
        self.activities[project_id] = copy.deepcopy(activities)
        self.baselines[project_id] = {"label": "Linha de Base Inicial", "created_at": _now(),
                                      "snapshot": copy.deepcopy(activities)}

    def list_activities(self, project_id):
        return copy.deepcopy(self.activities.get(project_id, []))

    def get_baseline(self, project_id):
        return copy.deepcopy(self.baselines.get(project_id))

    def update_activity_meta(self, project_id, code, responsible, total_qty, unit):
        for a in self.activities.get(project_id, []):
            if a["code"] == code:
                a.update(responsible=responsible, total_qty=total_qty, unit=unit)
                return
        raise RepoError("Atividade não encontrada.")

    # RDOs
    def list_rdos(self, project_id):
        return sorted((copy.deepcopy(r) for r in self.rdos.values() if r["project_id"] == project_id),
                      key=lambda r: r["rdo_date"])

    def get_rdo(self, rdo_id):
        if rdo_id not in self.rdos:
            raise RepoError("RDO não encontrado.")
        return copy.deepcopy(self.rdos[rdo_id])

    def create_rdo(self, project_id, rdo_date, content):
        mine = [r for r in self.rdos.values() if r["project_id"] == project_id]
        if any(r["rdo_date"] == rdo_date for r in mine):
            raise RepoError("Já existe RDO para esta data.")
        number = max((r["number"] for r in mine), default=0) + 1
        r = {"id": str(uuid.uuid4()), "project_id": project_id, "number": number, "rdo_date": rdo_date,
             "status": "draft", "content": copy.deepcopy({**content, "number": number}),
             "return_reason": None, "created_by": self.user_id, "approved_by": None,
             "approved_at": None, "pdf_path": None}
        self.rdos[r["id"]] = r
        return copy.deepcopy(r)

    def update_rdo_content(self, rdo_id, content):
        r = self.rdos[rdo_id]
        if r["status"] not in EDITABLE_STATUS:
            raise RepoError("RDO aprovado ou em aprovação não pode ser editado.")
        r["content"] = copy.deepcopy(content)
        return copy.deepcopy(r)

    def set_rdo_status(self, rdo_id, status, **fields):
        r = self.rdos[rdo_id]
        if r["status"] == "approved":
            raise RepoError("RDO aprovado é imutável.")
        r["status"] = status
        r.update(fields)
        return copy.deepcopy(r)

    # avanço e impactos (só RDOs aprovados chegam aqui)
    def add_progress_entries(self, project_id, entries):
        self.progress.setdefault(project_id, []).extend(copy.deepcopy(entries))

    def list_progress_entries(self, project_id):
        return copy.deepcopy(self.progress.get(project_id, []))

    def add_impacts(self, project_id, impacts):
        self.impacts.setdefault(project_id, []).extend(copy.deepcopy(impacts))

    def list_impacts(self, project_id):
        return copy.deepcopy(self.impacts.get(project_id, []))

    # conversa e arquivos
    def save_messages(self, rdo_id, messages):
        self.messages[rdo_id] = copy.deepcopy(messages)

    def get_messages(self, rdo_id):
        return copy.deepcopy(self.messages.get(rdo_id, []))

    def upload_file(self, path, data, content_type):
        self.files[path] = data
        return path

    def download_file(self, path):
        return self.files[path]
