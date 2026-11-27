"""Fluxo do RDO e consolidação dos indicadores.

Aqui ficam as regras que ligam as peças: rascunho -> aprovação -> bloqueio,
avanço realizado (registro próprio) e impactos que alimentam a tendência.
"""
from __future__ import annotations

from datetime import date, timedelta
from typing import Callable

from core.progress import (
    ActivityProgress, consolidate, planned_progress, realized_progress, stale_activities,
)
from core.schedule import Activity, ScheduleError, compute_cpm
from core.trend import Impact, TrendResult, compute_trend
from core.workcalendar import DEFAULT_WORKDAYS
from data.repository import EDITABLE_STATUS, Repository, RepoError


# ---------------------------------------------------------------- conversões
def to_activities(rows: list[dict]) -> list[Activity]:
    def d(v):
        return v if isinstance(v, date) else date.fromisoformat(str(v)[:10])

    return [
        Activity(
            id=r["code"], name=r["name"], start=d(r["start_date"]), end=d(r["end_date"]),
            duration=int(r["duration"]), predecessors=list(r.get("predecessors") or []),
            discipline=r.get("discipline") or "", responsible=r.get("responsible") or "",
            total_qty=float(r["total_qty"]) if r.get("total_qty") is not None else None,
            unit=r.get("unit") or "", parent=r.get("parent_code") or "",
        )
        for r in sorted(rows, key=lambda r: r.get("sort_order", 0))
    ]


def activities_to_rows(activities: list[Activity]) -> list[dict]:
    return [
        {"code": a.id, "name": a.name, "start_date": a.start.isoformat(), "end_date": a.end.isoformat(),
         "duration": a.duration, "predecessors": a.predecessors, "discipline": a.discipline,
         "responsible": a.responsible, "total_qty": a.total_qty, "unit": a.unit,
         "parent_code": a.parent, "sort_order": i}
        for i, a in enumerate(activities)
    ]


def empty_rdo_content(rdo_date: date, project: dict, author: str) -> dict:
    return {
        "date": rdo_date.isoformat(), "number": None, "author": author,
        "project": project.get("name", ""), "client": project.get("client", ""),
        "company": project.get("company_name", ""),
        "weather": {"temperature": "", "conditions": "", "local_note": "", "source": "informado pelo usuário"},
        "activities": [], "labor": [], "equipment": [], "occurrences": [],
        "materials": "", "safety": "", "general": "", "photos": [],
    }


# ---------------------------------------------------------------- rascunho
def merge_confirmed_activity(content: dict, entry: dict, activity: Activity) -> dict:
    """Grava no rascunho uma atividade JÁ confirmada pelo usuário."""
    items = content.setdefault("activities", [])
    row = next((i for i in items if i["activity_id"] == activity.id), None)
    if row is None:
        row = {"activity_id": activity.id, "name": activity.name, "discipline": activity.discipline,
               "qty": None, "unit": activity.unit, "pct": None, "completed": False, "note": ""}
        items.append(row)
    if entry.get("qty") is not None:
        row["qty"] = (row["qty"] or 0) + entry["qty"]
        row["unit"] = entry.get("unit") or row["unit"]
    if entry.get("pct") is not None:
        row["pct"] = entry["pct"]
    if entry.get("completed"):
        row["completed"] = True
        row["pct"] = 100.0
    if entry.get("note"):
        row["note"] = (row["note"] + " " + entry["note"]).strip()
    return content


# ---------------------------------------------------------------- aprovação
def submit_rdo(repo: Repository, rdo_id: str) -> dict:
    rdo = repo.get_rdo(rdo_id)
    if rdo["status"] not in EDITABLE_STATUS:
        raise RepoError("Só rascunho ou RDO devolvido pode ser enviado para aprovação.")
    return repo.set_rdo_status(rdo_id, "submitted", return_reason=None)


def return_rdo(repo: Repository, rdo_id: str, justification: str) -> dict:
    if not justification.strip():
        raise RepoError("Informe a justificativa para devolver o RDO.")
    rdo = repo.get_rdo(rdo_id)
    if rdo["status"] != "submitted":
        raise RepoError("Só um RDO enviado para aprovação pode ser devolvido.")
    return repo.set_rdo_status(rdo_id, "returned", return_reason=justification.strip())


def consolidate_rdo(rdo: dict) -> tuple[list[dict], list[dict]]:
    """Do conteúdo do RDO saem: registros de avanço realizado e impactos CONFIRMADOS pelo usuário."""
    content = rdo["content"]
    rdo_date = date.fromisoformat(content["date"])
    entries = [
        {"activity_id": a["activity_id"], "rdo_id": rdo["id"], "rdo_date": rdo_date.isoformat(),
         "qty": a.get("qty"), "unit": a.get("unit") or "", "pct": a.get("pct"),
         "completed": bool(a.get("completed"))}
        for a in content.get("activities", [])
    ]
    impacts = []
    for oc in content.get("occurrences", []):
        days = oc.get("impact_days")
        if oc.get("affects_deadline") is True and days and oc.get("activity_id"):
            signed = abs(int(days)) * (1 if oc.get("impact_kind", "atraso") == "atraso" else -1)
            impacts.append({"activity_id": oc["activity_id"], "rdo_id": rdo["id"], "rdo_number": rdo["number"],
                            "days": signed, "note": oc.get("text", "")})
    return entries, impacts


def approve_rdo(
    repo: Repository,
    rdo_id: str,
    approver_id: str,
    pdf_builder: Callable[[list[dict], list[dict]], bytes] | None = None,
) -> dict:
    """Aprova, bloqueia e consolida: avanço realizado + impactos confirmados.

    pdf_builder(entries, impacts) devolve os bytes do PDF já refletindo este RDO.
    Ele roda ANTES de qualquer gravação: se falhar, nada é alterado.
    """
    rdo = repo.get_rdo(rdo_id)
    if rdo["status"] != "submitted":
        raise RepoError("Só um RDO enviado para aprovação pode ser aprovado.")
    entries, impacts = consolidate_rdo(rdo)

    pdf_path = None
    if pdf_builder:
        pdf_bytes = pdf_builder(entries, impacts)
        pdf_path = repo.upload_file(f"{rdo['project_id']}/pdf/rdo-{rdo['number']:03d}.pdf", pdf_bytes,
                                    "application/pdf")
    if entries:
        repo.add_progress_entries(rdo["project_id"], entries)
    if impacts:
        repo.add_impacts(rdo["project_id"], impacts)
    return repo.set_rdo_status(rdo_id, "approved", approved_by=approver_id, pdf_path=pdf_path)


# ---------------------------------------------------------------- indicadores (só RDOs aprovados)
def load_progress(repo: Repository, project_id: str, activities: list[Activity],
                  extra_entries: list[dict] | None = None) -> dict[str, ActivityProgress]:
    entries = []
    for e in repo.list_progress_entries(project_id) + list(extra_entries or []):
        e = dict(e)
        e["rdo_date"] = date.fromisoformat(str(e["rdo_date"])[:10])
        entries.append(e)
    return consolidate(entries, activities)


def project_status(repo: Repository, project_id: str, as_of: date,
                   workdays: tuple[int, ...] = DEFAULT_WORKDAYS,
                   extra_entries: list[dict] | None = None, extra_impacts: list[dict] | None = None) -> dict:
    activities = to_activities(repo.list_activities(project_id))
    if not activities:
        return {"activities": [], "empty": True}
    progress = load_progress(repo, project_id, activities, extra_entries)
    impacts = [Impact(i["activity_id"], int(i["days"]), i.get("note", ""), i.get("rdo_number"))
               for i in repo.list_impacts(project_id) + list(extra_impacts or [])]
    trend: TrendResult = compute_trend(activities, impacts, workdays)
    realized, unmeasured = realized_progress(activities, progress)
    try:
        cpm = compute_cpm(activities, workdays)
    except ScheduleError:
        cpm = None
    baseline = repo.get_baseline(project_id)
    return {
        "empty": False, "activities": activities, "progress": progress, "cpm": cpm, "trend": trend,
        "planned": planned_progress(activities, as_of, workdays), "realized": realized,
        "unmeasured": unmeasured,
        "baseline_start": min(a.start for a in activities), "baseline_finish": max(a.end for a in activities),
        "baseline_label": baseline["label"] if baseline else "Linha de Base Inicial",
    }


def missing_rdo_dates(rdos: list[dict], as_of: date, window: int = 14) -> list[date]:
    """Dias úteis recentes sem RDO. Só informa; nunca inventa registro."""
    have = {date.fromisoformat(str(r["rdo_date"])[:10]) for r in rdos}
    out, d = [], as_of
    for _ in range(window):
        d -= timedelta(days=1)
        if d.weekday() in DEFAULT_WORKDAYS and d not in have:
            out.append(d)
    return out


def stale_questions(status: dict, as_of: date) -> list[Activity]:
    if status.get("empty"):
        return []
    return stale_activities(status["activities"], status["cpm"], status["progress"], as_of)
