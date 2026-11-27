"""Testes do agente, do fluxo do RDO (rascunho -> aprovação -> bloqueio) e do PDF."""
from datetime import date

import pytest

from ai.agent import EditRejected, apply_edits, edit_rdo, interpret_report, validate_proposal
from ai.provider import FakeProvider
from core.schedule import Activity
from core.workcalendar import add_workdays
from data.repository import InMemoryRepository, RepoError
from reports.pdf import build_rdo_pdf
from reports.schedule_summary import summarize
from services import rdo_service as svc

MON = date(2026, 11, 2)


def acts():
    def a(aid, name, dur, preds, start, **kw):
        return Activity(aid, name, start, add_workdays(start, dur - 1), dur, preds, **kw)

    return [
        a("A10", "Instalação das tubulações", 5, [], MON, discipline="Mecânica", total_qty=100.0, unit="m"),
        a("A20", "Montagem dos suportes", 5, ["A10"], add_workdays(MON, 5), discipline="Mecânica"),
        a("A21", "Montagem dos suportes elétricos", 3, ["A10"], add_workdays(MON, 5), discipline="Elétrica"),
        a("A30", "Testes de pressão", 2, ["A20", "A21"], add_workdays(MON, 10)),
        a("A99", "Limpeza geral", 2, [], add_workdays(MON, 1)),
    ]


# ---------------------------------------------------------------- validação da IA
def test_unknown_activity_never_passes_and_needs_choice():
    p = validate_proposal({"activities": [{"activity_id": "ZZZ", "candidate_ids": ["ZZZ", "A20"],
                                           "progress": {"kind": "none"}}]}, acts())
    e = p["activities"][0]
    assert e["activity_id"] is None and e["needs_activity_choice"] and e["candidate_ids"] == ["A20"]


def test_ambiguous_activity_is_not_picked():
    p = validate_proposal({"activities": [{"activity_id": None, "candidate_ids": ["A20", "A21"],
                                           "progress": {"kind": "milestone_done"}}]}, acts())
    e = p["activities"][0]
    assert e["needs_activity_choice"] and not e["completed"] and e["needs_confirmation"]


def test_quantity_without_total_is_not_converted():
    p = validate_proposal({"activities": [{"activity_id": "A20", "progress": {"kind": "quantity", "value": 30, "unit": "m"}}]}, acts())
    e = p["activities"][0]
    assert e["qty"] == 30 and e["pct"] is None and "Sem quantidade total" in e["warning"]


def test_completion_always_needs_confirmation():
    for prog in ({"kind": "percent", "value": 100}, {"kind": "milestone_done"}):
        e = validate_proposal({"activities": [{"activity_id": "A10", "progress": prog}]}, acts())["activities"][0]
        assert e["needs_completion_confirm"] and not e["completed"]


def test_invalid_values_discarded():
    p = validate_proposal({
        "activities": [{"activity_id": "A10", "progress": {"kind": "percent", "value": 250}}],
        "labor": [{"company": "X", "count": "abc"}, {"company": "Y", "role": "montadores", "count": 12}],
        "occurrences": [{"text": "Falta de cabos", "category": "inventada", "may_affect_deadline": True}],
    }, acts())
    assert p["activities"][0]["pct"] is None and p["activities"][0]["warning"]
    assert [l["count"] for l in p["labor"]] == [12]
    assert p["occurrences"][0]["category"] == "outro" and p["occurrences"][0]["affects_deadline"] is None


def test_agent_sends_activity_context_to_provider():
    fake = FakeProvider({"activities": [], "clarifications": []})
    interpret_report(fake, "Instalamos 45 m", acts(), {}, date(2026, 11, 3), "Mecânica")
    prompt = fake.calls[0][1]
    assert "A10" in prompt and "Instalação das tubulações" in prompt and "Instalamos 45 m" in prompt


# ---------------------------------------------------------------- edição objetiva
def content():
    return {"labor": [{"company": "X", "discipline": "Mec", "role": "montadores", "count": 12},
                      {"company": "Y", "discipline": "Sol", "role": "soldadores", "count": 3}],
            "equipment": [], "occurrences": [], "activities": [], "materials": "", "safety": "",
            "general": "", "weather": {}}


def test_edit_changes_only_requested_field():
    fake = FakeProvider({"edits": [{"section": "labor", "index": 0, "field": "count", "value": 14}]})
    new, changes, msg = edit_rdo(fake, content(), "Altere os montadores para 14")
    assert new["labor"][0]["count"] == 14 and new["labor"][1] == content()["labor"][1]
    assert new["materials"] == "" and changes and not msg


def test_edit_rejects_anything_outside_whitelist():
    with pytest.raises(EditRejected):
        apply_edits(content(), [{"section": "date", "index": None, "field": "x", "value": "2020-01-01"}])
    with pytest.raises(EditRejected):
        apply_edits(content(), [{"section": "labor", "index": 9, "field": "count", "value": 1}])
    with pytest.raises(EditRejected):
        apply_edits(content(), [{"section": "labor", "index": 0, "field": "count", "value": "muitos"}])


def test_edit_asks_when_ambiguous():
    fake = FakeProvider({"edits": [], "message": "Qual empresa?"})
    new, changes, msg = edit_rdo(fake, content(), "mude a quantidade")
    assert new == content() and not changes and msg == "Qual empresa?"


# ---------------------------------------------------------------- fluxo do RDO
def setup_project():
    repo = InMemoryRepository()
    proj = repo.create_project({"name": "Projeto fictício", "client": "Cliente X", "company_name": "Empresa Y"})
    repo.save_initial_schedule(proj["id"], svc.activities_to_rows(acts()))
    return repo, proj


def draft(repo, proj, d=date(2026, 11, 4)):
    c = svc.empty_rdo_content(d, proj, "Fulano")
    activity = acts()[0]
    svc.merge_confirmed_activity(c, {"qty": 45, "unit": "m"}, activity)
    c["labor"] = [{"company": "X", "discipline": "Mec", "role": "montadores", "count": 12}]
    return repo.create_rdo(proj["id"], d, c)


def test_baseline_is_created_once_and_never_overwritten():
    repo, proj = setup_project()
    assert repo.get_baseline(proj["id"])["label"] == "Linha de Base Inicial"
    with pytest.raises(RepoError):
        repo.save_initial_schedule(proj["id"], svc.activities_to_rows(acts()))


def test_full_flow_draft_submit_approve_lock():
    repo, proj = setup_project()
    rdo = draft(repo, proj)
    assert rdo["number"] == 1 and rdo["status"] == "draft"

    # rascunho editável; indicadores oficiais NÃO veem rascunho
    repo.update_rdo_content(rdo["id"], {**rdo["content"], "general": "ok"})
    assert svc.project_status(repo, proj["id"], date(2026, 11, 4))["realized"] == 0

    svc.submit_rdo(repo, rdo["id"])
    with pytest.raises(RepoError):  # em aprovação também não edita
        repo.update_rdo_content(rdo["id"], rdo["content"])

    svc.approve_rdo(repo, rdo["id"], "u1", lambda e, i: b"%PDF-fake")
    approved = repo.get_rdo(rdo["id"])
    assert approved["status"] == "approved" and approved["pdf_path"]
    with pytest.raises(RepoError):
        repo.update_rdo_content(rdo["id"], rdo["content"])
    with pytest.raises(RepoError):
        repo.set_rdo_status(rdo["id"], "draft")

    st = svc.project_status(repo, proj["id"], date(2026, 11, 4))
    assert st["progress"]["A10"].pct == 45.0  # 45 m de 100 m
    assert st["realized"] > 0


def test_return_requires_justification_and_goes_back_to_editable():
    repo, proj = setup_project()
    rdo = draft(repo, proj)
    svc.submit_rdo(repo, rdo["id"])
    with pytest.raises(RepoError):
        svc.return_rdo(repo, rdo["id"], "  ")
    svc.return_rdo(repo, rdo["id"], "Faltou a mão de obra dos soldadores")
    r = repo.get_rdo(rdo["id"])
    assert r["status"] == "returned" and "soldadores" in r["return_reason"]
    repo.update_rdo_content(rdo["id"], r["content"])  # editável de novo
    svc.submit_rdo(repo, rdo["id"])


def test_cannot_approve_a_draft():
    repo, proj = setup_project()
    rdo = draft(repo, proj)
    with pytest.raises(RepoError):
        svc.approve_rdo(repo, rdo["id"], "u1")


def test_impact_only_enters_trend_after_approval_and_uses_schedule_logic():
    repo, proj = setup_project()
    c = svc.empty_rdo_content(date(2026, 11, 4), proj, "Fulano")
    # A21 (3 dias) tem 2 dias de folga: impacto informado de 2 não move o término
    c["occurrences"] = [{"text": "Atraso nos suportes elétricos", "category": "fornecimento", "activity_id": "A21",
                         "may_affect_deadline": True, "affects_deadline": True, "impact_days": 2, "impact_kind": "atraso"}]
    rdo = repo.create_rdo(proj["id"], date(2026, 11, 4), c)

    assert svc.project_status(repo, proj["id"], date(2026, 11, 4))["trend"].deviation_workdays == 0
    svc.submit_rdo(repo, rdo["id"])
    svc.approve_rdo(repo, rdo["id"], "u1")

    t = svc.project_status(repo, proj["id"], date(2026, 11, 4))["trend"]
    assert t.rows[0].informed_days == 2 and t.rows[0].calculated_days == 0
    assert t.deviation_workdays == 0 and t.trend_finish == t.vigente_finish  # nada de somar 2 dias

    # agora um impacto de 3 dias na A10 (crítica) move o término de fato
    c2 = svc.empty_rdo_content(date(2026, 11, 5), proj, "Fulano")
    c2["occurrences"] = [{"text": "Falta de tubos", "category": "fornecimento", "activity_id": "A10",
                          "may_affect_deadline": True, "affects_deadline": True, "impact_days": 3, "impact_kind": "atraso"}]
    r2 = repo.create_rdo(proj["id"], date(2026, 11, 5), c2)
    svc.submit_rdo(repo, r2["id"])
    svc.approve_rdo(repo, r2["id"], "u1")
    t2 = svc.project_status(repo, proj["id"], date(2026, 11, 5))["trend"]
    assert t2.deviation_workdays == 3


def test_no_impact_when_user_said_no():
    repo, proj = setup_project()
    c = svc.empty_rdo_content(date(2026, 11, 4), proj, "Fulano")
    c["occurrences"] = [{"text": "Atraso de conexões", "category": "fornecimento", "activity_id": "A10",
                         "may_affect_deadline": True, "affects_deadline": False, "impact_days": None}]
    rdo = repo.create_rdo(proj["id"], date(2026, 11, 4), c)
    svc.submit_rdo(repo, rdo["id"])
    svc.approve_rdo(repo, rdo["id"], "u1")
    assert repo.list_impacts(proj["id"]) == []


def test_missing_rdo_dates_are_listed_not_invented():
    repo, proj = setup_project()
    rdo = draft(repo, proj, date(2026, 11, 4))
    missing = svc.missing_rdo_dates(repo.list_rdos(proj["id"]), date(2026, 11, 6))
    assert date(2026, 11, 3) in missing and date(2026, 11, 4) not in missing
    assert len(repo.list_rdos(proj["id"])) == 1  # nenhum registro foi criado


# ---------------------------------------------------------------- PDF
def test_pdf_builds_with_all_sections():
    repo, proj = setup_project()
    rdo = draft(repo, proj)
    c = rdo["content"]
    c["occurrences"] = [{"text": "Atraso de conexões", "category": "fornecimento", "activity_id": "A10",
                         "affects_deadline": False}]
    st = svc.project_status(repo, proj["id"], date(2026, 11, 4))
    pdf = build_rdo_pdf(c, summarize(st), status_label="APROVADO")
    assert pdf.startswith(b"%PDF") and len(pdf) > 2000


def test_pdf_builder_sees_this_rdo_and_failure_changes_nothing():
    repo, proj = setup_project()
    rdo = draft(repo, proj)
    svc.submit_rdo(repo, rdo["id"])
    seen = {}

    def builder(entries, impacts):
        seen["pct"] = svc.project_status(repo, proj["id"], date(2026, 11, 4), extra_entries=entries,
                                         extra_impacts=impacts)["progress"]["A10"].pct
        raise RuntimeError("falha ao gerar PDF")

    with pytest.raises(RuntimeError):
        svc.approve_rdo(repo, rdo["id"], "u1", builder)
    assert seen["pct"] == 45.0  # o PDF enxerga o avanço deste RDO
    assert repo.get_rdo(rdo["id"])["status"] == "submitted"  # nada foi gravado
    assert repo.list_progress_entries(proj["id"]) == []
