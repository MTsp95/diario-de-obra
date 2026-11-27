"""Agente: a IA interpreta e PROPÕE; o código valida; o usuário confirma.

Nada sai daqui direto para o banco. As funções devolvem propostas em dicionários
simples, que a tela mostra ("O que entendi") e só são gravadas após confirmação.
"""
from __future__ import annotations

import json
from datetime import date

from core.progress import ActivityProgress, pct_from_quantity
from core.schedule import Activity

from .prompts import CATEGORIES, EDIT_SYSTEM, INTERPRET_SYSTEM
from .provider import LLMProvider

MAX_ACTIVITIES_IN_CONTEXT = 60


def build_activity_context(
    activities: list[Activity],
    progress: dict[str, ActivityProgress],
    report_date: date,
    user_discipline: str = "",
) -> list[Activity]:
    """Escolhe as atividades relevantes para o dia (e a disciplina do usuário vem primeiro)."""

    def relevance(a: Activity):
        p = progress.get(a.id)
        done = p is not None and p.pct is not None and p.pct >= 100
        near = (a.start - report_date).days <= 15 and (report_date - a.end).days <= 15
        same_disc = bool(user_discipline) and a.discipline.lower() == user_discipline.lower()
        return (done, not near, not same_disc, a.start)

    return sorted(activities, key=relevance)[:MAX_ACTIVITIES_IN_CONTEXT]


def _context_text(activities: list[Activity], progress: dict[str, ActivityProgress]) -> str:
    lines = []
    for a in activities:
        p = progress.get(a.id)
        pct = f"{p.pct:.0f}%" if p and p.pct is not None else "sem medição"
        qty = f"; total {a.total_qty:g} {a.unit}" if a.total_qty else ""
        lines.append(
            f"- {a.id} | {a.name} | disciplina: {a.discipline or '-'} | "
            f"{a.start:%d/%m} a {a.end:%d/%m} | avanço: {pct}{qty}"
        )
    return "\n".join(lines)


def interpret_report(
    provider: LLMProvider,
    text: str,
    activities: list[Activity],
    progress: dict[str, ActivityProgress],
    report_date: date,
    user_discipline: str = "",
    previous_turns: list[str] | None = None,
) -> dict:
    ctx = build_activity_context(activities, progress, report_date, user_discipline)
    history = "\n".join(previous_turns[-6:]) if previous_turns else "(início da conversa)"
    prompt = (
        f"Data do RDO: {report_date:%d/%m/%Y}\n"
        f"Disciplina do usuário: {user_discipline or 'não informada'}\n\n"
        f"ATIVIDADES DO CRONOGRAMA VIGENTE:\n{_context_text(ctx, progress)}\n\n"
        f"CONVERSA ATÉ AQUI:\n{history}\n\n"
        f"NOVO RELATO DO USUÁRIO:\n{text}"
    )
    raw = provider.generate_json(INTERPRET_SYSTEM, prompt)
    return validate_proposal(raw, activities)


# ---------------------------------------------------------------- validação em código
def _as_int(value, default: int | None = None) -> int | None:
    try:
        n = int(float(value))
        return n if n >= 0 else default
    except (TypeError, ValueError):
        return default


def validate_proposal(raw: dict, activities: list[Activity]) -> dict:
    """Aplica as regras do Prompt Mestre sobre o que a IA devolveu.

    - atividade inexistente nunca passa;
    - dúvida entre atividades => precisa o usuário escolher;
    - tudo o que a IA identificou precisa de confirmação;
    - conclusão (100% ou marco) exige confirmação específica;
    - quantidade sem quantidade total NÃO vira percentual.
    """
    by_id = {a.id: a for a in activities}
    out = {
        "activities": [], "occurrences": [], "labor": [], "equipment": [],
        "materials": str(raw.get("materials") or "").strip(),
        "safety": str(raw.get("safety") or "").strip(),
        "clarifications": [str(c) for c in (raw.get("clarifications") or [])][:2],
    }

    for item in raw.get("activities") or []:
        aid = item.get("activity_id")
        cands = [c for c in (item.get("candidate_ids") or []) if c in by_id]
        if aid not in by_id:
            aid = None
        if aid and aid not in cands:
            cands = [aid] + cands
        prog = item.get("progress") or {}
        kind = prog.get("kind") if prog.get("kind") in ("percent", "quantity", "milestone_done") else "none"
        value = prog.get("value")
        try:
            value = float(value) if value is not None else None
        except (TypeError, ValueError):
            value = None

        entry = {
            "activity_id": aid,
            "candidate_ids": cands,
            "evidence": str(item.get("evidence") or ""),
            "note": str(item.get("note") or ""),
            "needs_activity_choice": aid is None,
            "needs_confirmation": True,
            "needs_completion_confirm": False,
            "pct": None, "qty": None, "unit": str(prog.get("unit") or ""),
            "completed": False, "warning": "",
        }
        if kind == "percent" and value is not None and 0 <= value <= 100:
            entry["pct"] = value
            entry["needs_completion_confirm"] = value >= 100
        elif kind == "quantity" and value is not None and value >= 0:
            entry["qty"] = value
            total = by_id[aid].total_qty if aid else None
            pct = pct_from_quantity(value, total)
            if aid and pct is None:
                entry["warning"] = "Sem quantidade total cadastrada: registro a quantidade, sem calcular percentual."
        elif kind == "milestone_done":
            entry["needs_completion_confirm"] = True
        elif kind in ("percent", "quantity"):
            entry["warning"] = "Valor de avanço inválido foi descartado."
        out["activities"].append(entry)

    for oc in raw.get("occurrences") or []:
        text = str(oc.get("text") or "").strip()
        if not text:
            continue
        cat = oc.get("category") if oc.get("category") in CATEGORIES else "outro"
        aid = oc.get("activity_id") if oc.get("activity_id") in by_id else None
        out["occurrences"].append({
            "text": text, "category": cat, "activity_id": aid,
            "may_affect_deadline": bool(oc.get("may_affect_deadline")),
            "affects_deadline": None, "impact_days": None, "impact_kind": "atraso",
        })

    for lb in raw.get("labor") or []:
        count = _as_int(lb.get("count"))
        if count is None:
            continue
        out["labor"].append({
            "company": str(lb.get("company") or "").strip(),
            "discipline": str(lb.get("discipline") or "").strip(),
            "role": str(lb.get("role") or "").strip(),
            "count": count,
            "activity_id": lb.get("activity_id") if lb.get("activity_id") in by_id else None,
        })

    for eq in raw.get("equipment") or []:
        qty = _as_int(eq.get("quantity"))
        if qty is None or not str(eq.get("type") or "").strip():
            continue
        out["equipment"].append({"type": str(eq["type"]).strip(), "quantity": qty})
    return out


# ---------------------------------------------------------------- edição objetiva por IA
EDITABLE = {
    "labor": {"company", "discipline", "role", "count"},
    "equipment": {"type", "quantity"},
    "occurrences": {"text", "category"},
    "activities": {"note"},
    "materials": None, "safety": None, "general": None,
    "weather": {"temperature", "conditions", "local_note"},
}
INT_FIELDS = {("labor", "count"), ("equipment", "quantity")}


class EditRejected(Exception):
    pass


def apply_edits(content: dict, edits: list[dict]) -> tuple[dict, list[str]]:
    """Aplica só edições na lista branca. Qualquer coisa fora dela é recusada."""
    if len(edits) > 3:
        raise EditRejected("A IA propôs alterações demais para um pedido pontual.")
    new = json.loads(json.dumps(content))
    changes: list[str] = []
    for e in edits:
        section, field, idx, value = e.get("section"), e.get("field"), e.get("index"), e.get("value")
        if section not in EDITABLE:
            raise EditRejected(f"Seção não editável: {section}")
        allowed = EDITABLE[section]
        if allowed is None:  # campo de texto simples
            new[section] = str(value or "")
            changes.append(f"{section} atualizado")
            continue
        if field not in allowed:
            raise EditRejected(f"Campo não editável: {section}.{field}")
        if section == "weather":
            new.setdefault("weather", {})[field] = value
            changes.append(f"clima: {field}")
            continue
        items = new.get(section) or []
        if not isinstance(idx, int) or not 0 <= idx < len(items):
            raise EditRejected(f"Item inexistente em {section}.")
        if (section, field) in INT_FIELDS:
            n = _as_int(value)
            if n is None:
                raise EditRejected("Valor numérico inválido.")
            value = n
        if section == "occurrences" and field == "category" and value not in CATEGORIES:
            raise EditRejected("Categoria inválida.")
        items[idx][field] = value
        changes.append(f"{section}[{idx + 1}].{field} = {value}")
    return new, changes


def edit_rdo(provider: LLMProvider, content: dict, instruction: str) -> tuple[dict, list[str], str]:
    """Pedido objetivo do usuário -> alteração apenas do campo pedido. Devolve (novo, mudanças, mensagem)."""
    view = {k: content.get(k) for k in ("labor", "equipment", "occurrences", "materials", "safety", "general", "weather")}
    view["activities"] = [{"index": i, "activity_id": a.get("activity_id"), "note": a.get("note", "")}
                          for i, a in enumerate(content.get("activities") or [])]
    prompt = f"RDO ATUAL (JSON):\n{json.dumps(view, ensure_ascii=False)}\n\nPEDIDO: {instruction}"
    raw = provider.generate_json(EDIT_SYSTEM, prompt)
    edits = raw.get("edits") or []
    if not edits:
        return content, [], str(raw.get("message") or "Não entendi qual campo alterar. Pode dizer qual?")
    new, changes = apply_edits(content, edits)
    return new, changes, ""
