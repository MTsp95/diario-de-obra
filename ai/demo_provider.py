"""IA SIMULADA para a versão demo: regras simples, sem internet e sem custo.

Não é inteligência de verdade. Ela só reconhece palavras-chave de relatos curtos, para dar para
ver as telas funcionando. O fluxo de validação e confirmação é o mesmo da IA real.
"""
from __future__ import annotations

import json
import re
import unicodedata

CATEGORY_WORDS = {
    "fornecimento": ["fornecimento", "entrega", "falta de", "faltou", "chegou atrasad", "cabos", "conexoes"],
    "paralisacao": ["paramos", "parada", "paralis", "chuva", "choveu"],
    "seguranca": ["escorreg", "acidente", "incidente", "quase acidente", "inseguro"],
    "qualidade": ["retrabalho", "reprovad", "nao conform"],
    "interferencia": ["interferencia", "bloqueio", "outra equipe"],
    "atraso": ["atraso", "atrasou", "atrasad"],
}
ROLES = ["montadores", "soldadores", "eletricistas", "ajudantes", "pedreiros", "encanadores", "operadores"]
EQUIPMENT = ["guindaste", "plataforma elevatoria", "plataformas elevatorias", "caminhao", "retroescavadeira", "andaime"]
DONE_WORDS = ["terminamos", "concluimos", "finalizamos", "acabamos", "terminou", "concluiu"]
NUM = r"(\d+(?:[.,]\d+)?)"


def _norm(t: str) -> str:
    return unicodedata.normalize("NFKD", t).encode("ascii", "ignore").decode().lower()


def _num(s: str) -> float:
    return float(s.replace(",", "."))


class DemoProvider:
    def generate_json(self, system: str, prompt: str) -> dict:
        if system.lstrip().startswith("Você altera UM campo"):
            return self._edit(prompt)
        return self._interpret(prompt)

    # ------------------------------------------------------------ interpretação
    def _interpret(self, prompt: str) -> dict:
        acts = []
        for line in prompt.split("ATIVIDADES DO CRONOGRAMA VIGENTE:")[-1].split("CONVERSA ATÉ AQUI:")[0].splitlines():
            parts = [p.strip() for p in line.lstrip("- ").split("|")]
            if len(parts) >= 2 and parts[0]:
                acts.append((parts[0], parts[1]))
        text = prompt.split("NOVO RELATO DO USUÁRIO:")[-1].strip()
        t = _norm(text)

        # atividades citadas: raiz de 5 letras de cada palavra do nome aparece no relato
        hits: dict[str, int] = {}
        for aid, name in acts:
            roots = {w[:5] for w in re.findall(r"[a-z]{5,}", _norm(name)) if w not in ("montagem", "instalacao")}
            roots |= {w[:6] for w in re.findall(r"[a-z]{7,}", _norm(name))}
            score = sum(1 for r in roots if r in t)
            if score:
                hits[aid] = score
        ids = sorted(hits, key=lambda a: -hits[a])
        top = [a for a in ids if hits[a] == hits[ids[0]]] if ids else []

        progress = {"kind": "none", "value": None, "unit": None}
        m_pct = re.search(NUM + r"\s*%", t)
        m_qty = re.search(NUM + r"\s*(m|metros|metro|un|unidades|kg|toneladas)\b", t)
        if m_pct:
            progress = {"kind": "percent", "value": _num(m_pct.group(1)), "unit": None}
        elif m_qty:
            progress = {"kind": "quantity", "value": _num(m_qty.group(1)), "unit": "m" if m_qty.group(2).startswith("m") else m_qty.group(2)}
        elif any(w in t for w in DONE_WORDS):
            progress = {"kind": "milestone_done", "value": None, "unit": None}

        activities = []
        has_progress = progress["kind"] != "none"
        started = any(w in t for w in ("comecamos", "iniciamos", "continuamos", "montamos", "instalamos"))
        if top and (has_progress or started):
            if len(top) == 1:
                activities.append({"activity_id": top[0], "candidate_ids": top, "evidence": text[:80],
                                   "progress": progress, "note": ""})
            else:
                activities.append({"activity_id": None, "candidate_ids": top, "evidence": text[:80],
                                   "progress": progress, "note": ""})
        elif has_progress and not top:
            activities.append({"activity_id": None, "candidate_ids": [], "evidence": text[:80],
                               "progress": progress, "note": ""})

        occurrences = []
        for cat, words in CATEGORY_WORDS.items():
            if any(w in t for w in words):
                occurrences.append({
                    "text": text, "category": cat, "activity_id": top[0] if len(top) == 1 else None,
                    "may_affect_deadline": cat in ("fornecimento", "paralisacao", "atraso"),
                })
                break

        labor = []
        for m in re.finditer(r"(\d+)\s+(" + "|".join(ROLES) + r")", t):
            labor.append({"company": "", "discipline": "", "role": m.group(2), "count": int(m.group(1)),
                          "activity_id": None})
        equipment = []
        for m in re.finditer(r"(\d+)\s+(" + "|".join(EQUIPMENT) + r")", t):
            equipment.append({"type": m.group(2), "quantity": int(m.group(1))})
        materials = text if re.search(r"\b(recebemos|chegaram|chegou)\b", t) and not occurrences else ""

        clar = []
        if len(top) > 1:
            clar.append("Isso se refere a qual atividade? Escolha no painel abaixo.")
        return {"activities": activities, "occurrences": occurrences, "labor": labor, "equipment": equipment,
                "materials": materials, "safety": "", "clarifications": clar}

    # ------------------------------------------------------------ edição objetiva
    def _edit(self, prompt: str) -> dict:
        try:
            raw = prompt.split("RDO ATUAL (JSON):")[1].split("PEDIDO:")[0].strip()
            view = json.loads(raw)
        except (IndexError, json.JSONDecodeError):
            return {"edits": [], "message": "Não consegui ler o RDO. Tente de novo."}
        ask = _norm(prompt.split("PEDIDO:")[-1])
        m = re.search(r"para\s+(\d+)", ask)
        if not m:
            return {"edits": [], "message": "Para qual valor? Ex.: altere os montadores para 14."}
        n = int(m.group(1))
        matches = []
        for i, l in enumerate(view.get("labor") or []):
            keys = [_norm(l.get("role") or ""), _norm(l.get("company") or "")]
            if any(k and k in ask for k in keys):
                matches.append(i)
        if len(matches) == 1:
            return {"edits": [{"section": "labor", "index": matches[0], "field": "count", "value": n}]}
        for i, q in enumerate(view.get("equipment") or []):
            if _norm(q.get("type") or "") in ask:
                return {"edits": [{"section": "equipment", "index": i, "field": "quantity", "value": n}]}
        return {"edits": [], "message": "Qual item você quer alterar? Cite a função ou o equipamento."}
