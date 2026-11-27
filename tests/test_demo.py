"""A IA simulada da demo, com o cronograma de exemplo e os relatos de exemplo."""
from datetime import date

import pytest

from ai.agent import edit_rdo, interpret_report
from ai.demo_provider import DemoProvider
from core.importer import read_schedule

ACTS = read_schedule("exemplos/cronograma-teste.xlsx").activities
D = date(2026, 11, 5)


def run(text):
    return interpret_report(DemoProvider(), text, ACTS, {}, D, "Mecânica")


def test_quantity_goes_to_pipe_activity():
    p = run("Ontem instalamos uns 45 metros de tubulação na casa de máquinas.")
    e = p["activities"][0]
    assert e["activity_id"] == "A10" and e["qty"] == 45 and e["needs_confirmation"]
    assert e["pct"] is None  # A10 tem total 600 m, mas quem calcula é o sistema, não a IA


def test_supports_without_total_only_warns():
    e = run("Fizemos 20 suportes hoje, uns 20 un.")["activities"][0]
    assert e["activity_id"] == "A20" and e["warning"]


def test_completion_needs_confirmation():
    e = run("Terminamos os suportes.")["activities"][0]
    assert e["activity_id"] == "A20" and e["needs_completion_confirm"] and not e["completed"]


def test_ambiguous_report_asks_user_to_choose():
    p = run("Montamos os suportes e os painéis, terminamos a montagem.")
    e = p["activities"][0]
    assert e["activity_id"] is None and set(e["candidate_ids"]) >= {"A20", "A30"}


def test_nothing_invented_for_calm_day():
    p = run("Hoje foi tranquilo, sem novidades.")
    assert p["activities"] == [] and p["occurrences"] == []


def test_occurrence_asks_about_deadline():
    p = run("Tivemos atraso na entrega das conexões da tubulação.")
    assert p["occurrences"][0]["category"] == "fornecimento" and p["occurrences"][0]["may_affect_deadline"]


def test_labor_and_equipment():
    p = run("Hoje trabalharam 12 montadores e 3 soldadores. Usamos 1 guindaste.")
    assert [(l["role"], l["count"]) for l in p["labor"]] == [("montadores", 12), ("soldadores", 3)]
    assert p["equipment"] == [{"type": "guindaste", "quantity": 1}]


def test_objective_edit_changes_only_one_field():
    content = {"labor": [{"company": "X", "discipline": "", "role": "montadores", "count": 12},
                         {"company": "X", "discipline": "", "role": "soldadores", "count": 3}],
               "equipment": [], "occurrences": [], "activities": [], "materials": "", "safety": "",
               "general": "", "weather": {}}
    new, changes, msg = edit_rdo(DemoProvider(), content, "Altere a quantidade de montadores para 14")
    assert new["labor"][0]["count"] == 14 and new["labor"][1]["count"] == 3 and not msg
    same, ch, msg2 = edit_rdo(DemoProvider(), content, "Altere a quantidade para 14")
    assert same == content and not ch and msg2  # ambíguo: pergunta, não adivinha
