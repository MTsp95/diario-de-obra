"""Implementação do Repository sobre o Supabase.

ATENÇÃO: este arquivo não pôde ser executado no ambiente em que foi escrito
(sem internet e sem o pacote supabase). Ele segue o contrato testado em
InMemoryRepository; a validação real acontece no primeiro teste com o seu
projeto Supabase (etapa E1/E2 do plano).

O isolamento entre empresas é garantido no banco (RLS, ver schema.sql): mesmo
que este código erre, o banco só devolve dados da empresa do usuário logado.
"""
from __future__ import annotations

from datetime import date, datetime, timezone

from .repository import EDITABLE_STATUS, RepoError

BUCKET = "rdo-files"


def _rows(resp) -> list[dict]:
    return resp.data or []


class SupabaseRepository:
    def __init__(self, client, company_id: str, user_id: str):
        self.sb = client  # já autenticado com o token do usuário
        self.company_id = company_id
        self.user_id = user_id

    # projetos e cronograma
    def list_projects(self):
        return _rows(self.sb.table("projects").select("*").order("created_at", desc=True).execute())

    def create_project(self, data):
        row = {**data, "company_id": self.company_id, "created_by": self.user_id}
        return _rows(self.sb.table("projects").insert(row).execute())[0]

    def save_initial_schedule(self, project_id, activities):
        if self.get_baseline(project_id):
            raise RepoError("Este projeto já tem Linha de Base. Replanejamento fica para a segunda etapa.")
        rows = [{**a, "project_id": project_id, "company_id": self.company_id} for a in activities]
        self.sb.table("activities").insert(rows).execute()
        self.sb.table("baselines").insert({
            "project_id": project_id, "company_id": self.company_id, "label": "Linha de Base Inicial",
            "created_by": self.user_id, "snapshot": activities,
        }).execute()

    def list_activities(self, project_id):
        return _rows(self.sb.table("activities").select("*").eq("project_id", project_id)
                     .order("sort_order").execute())

    def get_baseline(self, project_id):
        rows = _rows(self.sb.table("baselines").select("*").eq("project_id", project_id)
                     .order("created_at").limit(1).execute())
        return rows[0] if rows else None

    def update_activity_meta(self, project_id, code, responsible, total_qty, unit):
        self.sb.table("activities").update(
            {"responsible": responsible, "total_qty": total_qty, "unit": unit}
        ).eq("project_id", project_id).eq("code", code).execute()

    # RDOs
    def list_rdos(self, project_id):
        return _rows(self.sb.table("rdos").select("*").eq("project_id", project_id)
                     .order("rdo_date").execute())

    def get_rdo(self, rdo_id):
        rows = _rows(self.sb.table("rdos").select("*").eq("id", rdo_id).execute())
        if not rows:
            raise RepoError("RDO não encontrado.")
        return rows[0]

    def create_rdo(self, project_id, rdo_date: date, content):
        existing = self.list_rdos(project_id)
        if any(str(r["rdo_date"])[:10] == rdo_date.isoformat() for r in existing):
            raise RepoError("Já existe RDO para esta data.")
        number = max((r["number"] for r in existing), default=0) + 1
        row = {"project_id": project_id, "company_id": self.company_id, "number": number,
               "rdo_date": rdo_date.isoformat(), "status": "draft",
               "content": {**content, "number": number}, "created_by": self.user_id}
        return _rows(self.sb.table("rdos").insert(row).execute())[0]

    def update_rdo_content(self, rdo_id, content):
        rdo = self.get_rdo(rdo_id)
        if rdo["status"] not in EDITABLE_STATUS:
            raise RepoError("RDO aprovado ou em aprovação não pode ser editado.")
        return _rows(self.sb.table("rdos").update({"content": content}).eq("id", rdo_id).execute())[0]

    def set_rdo_status(self, rdo_id, status, **fields):
        update = {"status": status, **fields}
        if status == "approved":
            update["approved_at"] = datetime.now(timezone.utc).isoformat()
        return _rows(self.sb.table("rdos").update(update).eq("id", rdo_id).execute())[0]

    # avanço e impactos
    def add_progress_entries(self, project_id, entries):
        rows = [{**e, "project_id": project_id, "company_id": self.company_id, "recorded_by": self.user_id}
                for e in entries]
        self.sb.table("progress_entries").insert(rows).execute()

    def list_progress_entries(self, project_id):
        return _rows(self.sb.table("progress_entries").select("*").eq("project_id", project_id).execute())

    def add_impacts(self, project_id, impacts):
        rows = [{**i, "project_id": project_id, "company_id": self.company_id} for i in impacts]
        self.sb.table("impacts").insert(rows).execute()

    def list_impacts(self, project_id):
        return _rows(self.sb.table("impacts").select("*").eq("project_id", project_id).execute())

    # conversa e arquivos
    def save_messages(self, rdo_id, messages):
        self.sb.table("messages").delete().eq("rdo_id", rdo_id).execute()
        if messages:
            rows = [{"rdo_id": rdo_id, "company_id": self.company_id, "position": i,
                     "role": m["role"], "content": m["content"]} for i, m in enumerate(messages)]
            self.sb.table("messages").insert(rows).execute()

    def get_messages(self, rdo_id):
        return _rows(self.sb.table("messages").select("role,content").eq("rdo_id", rdo_id)
                     .order("position").execute())

    def upload_file(self, path, data: bytes, content_type: str):
        full = f"{self.company_id}/{path}"
        self.sb.storage.from_(BUCKET).upload(full, data, {"content-type": content_type, "upsert": "true"})
        return full

    def download_file(self, path):
        return self.sb.storage.from_(BUCKET).download(path)
