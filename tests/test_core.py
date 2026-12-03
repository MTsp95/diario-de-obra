"""Testes do núcleo de planejamento. Rode com: pytest -q"""
from datetime import date
from io import BytesIO

import pandas as pd
import pytest

from core.importer import read_schedule
from core.progress import consolidate, pct_from_quantity, planned_progress, realized_progress, stale_activities
from core.schedule import Activity, ScheduleError, compute_cpm
from core.trend import Impact, compute_trend
from core.workcalendar import add_workdays, count_workdays, workday_index

MON = date(2026, 11, 2)  # segunda-feira


def act(aid, dur, preds=(), start=MON, **kw):
    end = add_workdays(start, max(dur, 1) - 1)
    return Activity(aid, f"Atividade {aid}", start, end, dur, list(preds), **kw)


def network():
    """A(5) -> B(5), C(3) -> D(2). E isolada. Caminho crítico A-B-D; C tem 2 dias de folga."""
    return [
        act("A", 5),
        act("B", 5, ["A"], add_workdays(MON, 5)),
        act("C", 3, ["A"], add_workdays(MON, 5)),
        act("D", 2, ["B", "C"], add_workdays(MON, 10)),
        act("E", 4, [], add_workdays(MON, 1)),
    ]


# ---------- calendário ----------
def test_workdays_skip_weekend():
    assert add_workdays(date(2026, 11, 6), 1) == date(2026, 11, 9)  # sexta -> segunda
    assert count_workdays(date(2026, 11, 2), date(2026, 11, 8)) == 5
    assert workday_index(date(2026, 11, 9), MON) == 5


# ---------- CPM ----------
def test_cpm_float_and_critical_path():
    r = compute_cpm(network())
    assert r.finish_idx == 12
    assert [a for a, row in r.rows.items() if row.critical] == ["A", "B", "D"]
    assert r.rows["C"].total_float == 2


def test_isolated_activity_float_not_calculated():
    r = compute_cpm(network())
    assert r.rows["E"].total_float is None and not r.rows["E"].critical
    assert any("sem relações" in n for n in r.notes)


def test_no_relations_at_all():
    r = compute_cpm([act("X", 3), act("Y", 2)])
    assert r.finish_idx is None
    assert all(row.total_float is None for row in r.rows.values())


def test_cycle_and_unknown_predecessor_rejected():
    with pytest.raises(ScheduleError):
        compute_cpm([act("A", 2, ["B"]), act("B", 2, ["A"])])
    with pytest.raises(ScheduleError):
        compute_cpm([act("A", 2, ["Z"])])


# ---------- tendência ----------
def test_delay_absorbed_by_float_does_not_move_finish():
    t = compute_trend(network(), [Impact("C", 2)])
    assert t.deviation_workdays == 0 and t.trend_finish == t.vigente_finish
    assert t.rows[0].informed_days == 2 and t.rows[0].calculated_days == 0


def test_delay_partly_absorbed():
    t = compute_trend(network(), [Impact("C", 3)])  # folga 2 -> sobra 1
    assert t.rows[0].informed_days == 3 and t.rows[0].calculated_days == 1
    assert t.deviation_workdays == 1


def test_delay_on_critical_activity_moves_finish_fully():
    t = compute_trend(network(), [Impact("B", 3)])
    assert t.deviation_workdays == 3
    assert t.trend_finish == add_workdays(t.vigente_finish, 3)


def test_anticipation_limited_by_parallel_path():
    # B ganha 3 dias, mas C (folga 2) passa a ser o limitante: só 2 dias ganhos
    t = compute_trend(network(), [Impact("B", -3)])
    assert t.deviation_workdays == -2


def test_overlapping_impacts_calculated_together():
    # B +2 e C +4 ao mesmo tempo: o caminho mais longo manda (C), não a soma
    t = compute_trend(network(), [Impact("B", 2), Impact("C", 4)])
    assert t.deviation_workdays == 2
    assert sum(r.calculated_days for r in t.rows) != t.deviation_workdays  # nada de somar às cegas


def test_impact_on_isolated_activity_is_not_quantified():
    t = compute_trend(network(), [Impact("E", 5)])
    assert t.rows[0].status == "nao_quantificado" and t.rows[0].calculated_days is None
    assert t.deviation_workdays is not None and t.deviation_workdays == 0
    assert t.limitations


def test_no_impacts_means_no_change():
    t = compute_trend(network(), [])
    assert t.deviation_workdays == 0 and t.trend_finish == t.vigente_finish


# ---------- avanço ----------
def test_quantity_needs_total():
    assert pct_from_quantity(30, None) is None
    assert pct_from_quantity(30, 0) is None
    assert pct_from_quantity(30, 120) == 25.0
    assert pct_from_quantity(500, 120) == 100.0


def test_consolidate_rules():
    acts = [act("A", 5, total_qty=100.0, unit="m"), act("B", 5), act("C", 5, total_qty=10.0)]
    d = date(2026, 11, 4)
    entries = [
        {"activity_id": "A", "rdo_date": d, "qty": 30},
        {"activity_id": "A", "rdo_date": date(2026, 11, 5), "qty": 20},
        {"activity_id": "B", "rdo_date": d, "qty": 40},  # sem total: não vira %
        {"activity_id": "C", "rdo_date": d, "pct": 70},
        {"activity_id": "C", "rdo_date": date(2026, 11, 5), "completed": True},
    ]
    p = consolidate(entries, acts)
    assert p["A"].pct == 50.0 and p["A"].source == "quantidade"
    assert p["B"].pct is None and p["B"].qty_done == 40 and p["B"].source == "sem_medicao"
    assert p["C"].pct == 100.0 and p["C"].source == "concluida"


def test_progress_does_not_touch_trend():
    # avanço atrasado não entra no cálculo: sem impactos a tendência é igual à vigente
    acts = network()
    p = consolidate([{"activity_id": "A", "rdo_date": MON, "pct": 10}], acts)
    realized, _ = realized_progress(acts, p)
    assert realized < planned_progress(acts, date(2026, 11, 6))
    t = compute_trend(acts, [])
    assert t.trend_finish == t.vigente_finish


def test_planned_and_realized_progress():
    acts = [act("A", 5), act("B", 5, [], add_workdays(MON, 5))]
    assert planned_progress(acts, date(2026, 11, 1)) == 0
    assert planned_progress(acts, date(2026, 11, 6)) == 50.0
    assert planned_progress(acts, date(2026, 12, 31)) == 100.0
    p = consolidate([{"activity_id": "A", "rdo_date": MON, "pct": 60}], acts)
    realized, unmeasured = realized_progress(acts, p)
    assert realized == 30.0 and unmeasured == 1


def test_stale_activities_prioritizes_critical():
    acts = network()
    cpm = compute_cpm(acts)
    asof = date(2026, 11, 11)
    p = consolidate([{"activity_id": "A", "rdo_date": MON, "pct": 20}], acts)
    stale = stale_activities(acts, cpm, p, asof)
    assert stale and stale[0].id == "A"  # crítica, sem update há 7 dias úteis
    # concluída não aparece
    p2 = consolidate([{"activity_id": "A", "rdo_date": MON, "completed": True}], acts)
    assert "A" not in [a.id for a in stale_activities(acts, cpm, p2, asof)]


# ---------- importação ----------
def xlsx(rows):
    buf = BytesIO()
    pd.DataFrame(rows).to_excel(buf, index=False)
    buf.seek(0)
    buf.name = "teste.xlsx"
    return buf


def test_import_ok_with_accents_and_unknown_relation_not_invented():
    res = read_schedule(xlsx([
        {"Código": "A10", "Atividade": "Tubulação", "Início": "02/11/2026", "Duração": 5, "Disciplina": "Mecânica"},
        {"Código": "A20", "Atividade": "Suportes", "Início": "09/11/2026", "Duração": 3, "Predecessoras": "A10"},
        {"Código": "A30", "Atividade": "Painéis", "Início": "10/11/2026", "Duração": 4},
    ]))
    assert not res.has_errors and len(res.activities) == 3
    assert res.activities[0].end == date(2026, 11, 6)
    assert res.activities[1].predecessors == ["A10"]
    assert res.activities[2].predecessors == []  # nada inventado
    assert any("sem relações" in i.message for i in res.issues)


def test_import_errors_are_clear():
    res = read_schedule(xlsx([
        {"id": "A", "nome": "x", "inicio": "02/11/2026", "duracao": 2, "predecessoras": "Z"},
        {"id": "A", "nome": "y", "inicio": "02/11/2026", "duracao": 2},
    ]))
    msgs = " ".join(i.message for i in res.issues)
    assert res.has_errors and "mais de uma vez" in msgs and "não existem" in msgs
    assert read_schedule(xlsx([{"foo": 1}])).has_errors


def test_import_warns_about_unsupported_relation_type():
    res = read_schedule(xlsx([
        {"id": "A", "nome": "x", "inicio": "02/11/2026", "duracao": 2},
        {"id": "B", "nome": "y", "inicio": "04/11/2026", "duracao": 2, "predecessoras": "A SS+2d"},
    ]))
    assert not res.has_errors
    assert any("não trata" in i.message for i in res.issues)


def test_importer_finds_header_below_titles_and_ignores_footnotes(tmp_path):
    """Planilha com título acima, 'Predecessoras (ID)', '—' como vazio e nota de rodapé."""
    import openpyxl
    from datetime import date as _d

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(["Reforma de sala: cronograma"])
    ws.append([])
    ws.append(["ID", "Atividade", "Duração (dias)", "Início", "Término", "Predecessoras (ID)", "Relação"])
    ws.append([1, "Preparar", 1, _d(2026, 12, 1), _d(2026, 12, 1), "—", "—"])
    ws.append([2, "Pintar", 2, _d(2026, 12, 2), _d(2026, 12, 3), 1, "TI"])
    ws.append([3, "Entregar", 0, _d(2026, 12, 4), _d(2026, 12, 4), "2", "TI"])
    ws.append([])
    ws.append(["Amarelo: campos editáveis."])
    path = tmp_path / "c.xlsx"
    wb.save(path)

    res = read_schedule(str(path))
    assert not res.issues
    assert [(a.id, a.predecessors) for a in res.activities] == [("1", []), ("2", ["1"]), ("3", ["2"])]
