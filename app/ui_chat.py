"""Tela: conversa com o agente para preencher o RDO do dia.

Fluxo: o usuário conta o dia -> a IA interpreta e PROPÕE -> o usuário confirma/corrige
no painel "O que entendi" -> só então o rascunho do RDO é alterado.
"""
from __future__ import annotations

import uuid
from datetime import date, timedelta

import streamlit as st

from ai.agent import interpret_report
from ai.provider import AIError
from app.common import (
    CATEGORY_LABEL, STATUS_LABEL, activity_label, current_project, get_provider, load_status,
    project_workdays,
)
from data.repository import EDITABLE_STATUS
from services import rdo_service as svc

MAX_BACKDATE_DAYS = 30  # limite de retroativo (configurável por empresa na segunda etapa)
NONE = "— não registrar —"
CHOOSE = "— escolha a atividade —"


def _default_date(workdays) -> date:
    d = date.today() - timedelta(days=1)  # decisão aprovada: dia anterior como padrão
    while d.weekday() not in workdays:
        d -= timedelta(days=1)
    return d


def render(repo, profile):
    project = current_project(repo)
    if project is None:
        st.info("Crie ou escolha um projeto na barra lateral.")
        return
    status = load_status(repo, project)
    if status["empty"]:
        st.info("Importe o cronograma do projeto antes de preencher o RDO.")
        return
    activities = status["activities"]
    by_id = {a.id: a for a in activities}

    st.header("Conversa do dia")
    report_date = st.date_input(
        "Data do RDO", value=_default_date(project_workdays(project)), format="DD/MM/YYYY",
        min_value=date.today() - timedelta(days=MAX_BACKDATE_DAYS), max_value=date.today(),
    )
    rdos = repo.list_rdos(project["id"])
    rdo = next((r for r in rdos if str(r["rdo_date"])[:10] == report_date.isoformat()), None)

    missing = svc.missing_rdo_dates(rdos, date.today(), window=7)
    if missing:
        st.caption("Dias úteis recentes sem RDO: " + ", ".join(d.strftime("%d/%m") for d in missing)
                   + ". Não é obrigatório preencher os dias anteriores.")

    if rdo is None:
        if st.button(f"Começar o RDO de {report_date:%d/%m/%Y}", type="primary"):
            content = svc.empty_rdo_content(report_date, project, profile.get("full_name", ""))
            repo.create_rdo(project["id"], report_date, content)
            st.rerun()
        return
    if rdo["status"] not in EDITABLE_STATUS:
        st.warning(f"O RDO nº {rdo['number']:03d} está '{STATUS_LABEL[rdo['status']]}' e não pode mais ser editado aqui.")
        return
    if rdo["status"] == "returned":
        st.warning(f"RDO devolvido: {rdo['return_reason']}")

    rid = rdo["id"]
    content = rdo["content"]
    msg_key, pend_key = f"msgs_{rid}", f"pending_{rid}"
    if msg_key not in st.session_state:
        saved = repo.get_messages(rid)
        if not saved:
            saved = [{"role": "assistant", "content":
                      f"Bom dia! Vamos registrar o dia {report_date:%d/%m}. O que foi executado"
                      + (f" na área de {profile['discipline']}?" if profile.get("discipline") else "?")}]
            stale = svc.stale_questions(status, report_date)
            for a in stale:
                saved.append({"role": "assistant", "content":
                              f"Não tivemos atualização de **{a.name}** nos últimos dias. Essa atividade continua em execução?"})
        st.session_state[msg_key] = saved
    messages = st.session_state[msg_key]

    for m in messages:
        with st.chat_message(m["role"]):
            st.markdown(m["content"])

    # ---------------------------------------------------------------- painel "O que entendi"
    pending = st.session_state.get(pend_key)
    if pending:
        _confirm_panel(repo, rid, content, pending, activities, by_id, messages, msg_key, pend_key)

    text = st.chat_input("Conte o que aconteceu na obra…")
    if text:
        messages.append({"role": "user", "content": text})
        try:
            with st.spinner("Entendendo o relato…"):
                proposal = interpret_report(
                    get_provider(), text, activities, status["progress"], report_date,
                    profile.get("discipline", ""),
                    [f"{m['role']}: {m['content']}" for m in messages[:-1]],
                )
            st.session_state[pend_key] = proposal
            reply = "Entendi o seguinte. Confira o painel abaixo e confirme ou corrija."
            if proposal["clarifications"]:
                reply += "\n\n" + "\n".join(f"- {q}" for q in proposal["clarifications"])
            messages.append({"role": "assistant", "content": reply})
        except AIError as exc:
            messages.append({"role": "assistant", "content": f"Não consegui interpretar agora ({exc}). "
                             "Você pode preencher manualmente abaixo ou tentar de novo."})
        repo.save_messages(rid, messages)  # conversa salva automaticamente
        st.rerun()

    _photos(repo, project, rid, content, activities, report_date)
    _manual(repo, rid, content, activities)


def _confirm_panel(repo, rid, content, pending, activities, by_id, messages, msg_key, pend_key):
    st.subheader("O que entendi")
    st.caption("Nada é registrado até você confirmar. Corrija o que estiver errado.")
    options = [CHOOSE] + [activity_label(a) for a in activities]
    label_to_id = {activity_label(a): a.id for a in activities}
    with st.container():  # sem st.form, para os campos de dias aparecerem ao escolher "Sim"
        picks, completes = [], []
        for i, e in enumerate(pending["activities"]):
            st.markdown(f"**Atividade {i + 1}**" + (f" — “{e['evidence']}”" if e["evidence"] else ""))
            cands = [activity_label(by_id[c]) for c in e["candidate_ids"]]
            if e["activity_id"]:
                default = activity_label(by_id[e["activity_id"]])
                pool = [NONE] + [default] + [o for o in options[1:] if o != default]
                idx = 1
            else:
                pool = [CHOOSE] + cands + [o for o in options[1:] if o not in cands]
                idx = 0
            picks.append(st.selectbox("É esta atividade?", pool, index=idx, key=f"pick_{rid}_{i}"))
            bits = []
            if e["qty"] is not None:
                bits.append(f"quantidade: {e['qty']:g} {e['unit']}".strip())
            if e["pct"] is not None:
                bits.append(f"avanço informado: {e['pct']:.0f}%")
            if bits:
                st.caption(" · ".join(bits))
            if e["warning"]:
                st.warning(e["warning"])
            completes.append(
                st.checkbox("Confirmo que a atividade foi CONCLUÍDA (100%)", key=f"done_{rid}_{i}")
                if e["needs_completion_confirm"] else False
            )

        decisions = []
        for j, o in enumerate(pending["occurrences"]):
            st.markdown(f"**Ocorrência** ({CATEGORY_LABEL[o['category']]}): {o['text']}")
            if o["may_affect_deadline"]:
                ans = st.radio("Isso afeta o prazo final do projeto?", ["Não sei ainda", "Não", "Sim"],
                               horizontal=True, key=f"aff_{rid}_{j}")
                days, kind = None, "atraso"
                if ans == "Sim":
                    c1, c2 = st.columns(2)
                    kind = "atraso" if c1.radio("Tipo", ["Atraso", "Antecipação"], key=f"kind_{rid}_{j}") == "Atraso" else "antecipacao"
                    days = c2.number_input("Quantos dias úteis?", min_value=1, value=1, key=f"days_{rid}_{j}")
                decisions.append((ans, days, kind))
            else:
                decisions.append(("Não sei ainda", None, "atraso"))

        for l in pending["labor"]:
            st.caption(f"Mão de obra: {l['count']} {l['role'] or ''} {('— ' + l['company']) if l['company'] else ''}")
        for q in pending["equipment"]:
            st.caption(f"Equipamento: {q['quantity']} × {q['type']}")
        if pending["materials"]:
            st.caption(f"Materiais: {pending['materials']}")
        if pending["safety"]:
            st.caption(f"Segurança: {pending['safety']}")
        ok = st.button("Confirmar e registrar no rascunho", type="primary", key=f"okbtn_{rid}")

    if st.button("Descartar", key=f"discard_{rid}"):
        del st.session_state[pend_key]
        st.rerun()
    if not ok:
        return

    skipped = 0
    for e, pick, done in zip(pending["activities"], picks, completes):
        if pick in (NONE, CHOOSE):
            skipped += 1
            continue
        act = by_id[label_to_id[pick]]
        entry = dict(e, completed=bool(done))
        if e["needs_completion_confirm"] and not done:  # sem confirmação, 100% não entra
            entry["pct"] = None if (e["pct"] is not None and e["pct"] >= 100) else e["pct"]
        svc.merge_confirmed_activity(content, entry, act)
    for o, (ans, days, kind) in zip(pending["occurrences"], decisions):
        item = dict(o)
        item["affects_deadline"] = {"Sim": True, "Não": False}.get(ans)
        item["impact_days"], item["impact_kind"] = days, kind
        content.setdefault("occurrences", []).append(item)
    content.setdefault("labor", []).extend(pending["labor"])
    content.setdefault("equipment", []).extend(pending["equipment"])
    for key in ("materials", "safety"):
        if pending[key]:
            content[key] = (content.get(key, "") + "\n" + pending[key]).strip()
    repo.update_rdo_content(rid, content)

    reply = "Registrado no rascunho."
    if skipped:
        reply += f" {skipped} item(ns) de atividade ficaram de fora porque você não escolheu a atividade."
    reply += " Mais alguma coisa? Quando terminar, vá em **RDOs** para revisar e enviar para aprovação."
    messages.append({"role": "assistant", "content": reply})
    repo.save_messages(rid, messages)
    del st.session_state[pend_key]
    st.rerun()


def _photos(repo, project, rid, content, activities, report_date):
    with st.expander(f"Fotografias ({len(content.get('photos', []))})"):
        files = st.file_uploader("Anexar fotos", type=["jpg", "jpeg", "png"], accept_multiple_files=True,
                                 key=f"up_{rid}")
        act = st.selectbox("Atividade das fotos", [CHOOSE] + [activity_label(a) for a in activities], key=f"pa_{rid}")
        cap = st.text_input("Legenda", key=f"pc_{rid}")
        if st.button("Anexar ao RDO", key=f"pb_{rid}", disabled=not files or act == CHOOSE):
            for f in files:
                ext = f.name.rsplit(".", 1)[-1].lower()
                path = repo.upload_file(f"{project['id']}/photos/{report_date.isoformat()}/{uuid.uuid4().hex}.{ext}",
                                        f.getvalue(), f.type or "image/jpeg")
                content.setdefault("photos", []).append(
                    {"path": path, "activity_id": act.split(" · ")[0], "caption": cap})
            repo.update_rdo_content(rid, content)
            st.rerun()
        if act == CHOOSE and files:
            st.caption("Escolha a atividade (e, se quiser, uma legenda) para anexar.")


def _manual(repo, rid, content, activities):
    with st.expander("Preencher ou corrigir manualmente (clima, mão de obra, atividade, materiais, segurança)"):
        w = content.get("weather") or {}
        c1, c2 = st.columns(2)
        temp = c1.text_input("Temperatura", w.get("temperature", ""), key=f"t_{rid}")
        cond = c2.text_input("Condições do tempo", w.get("conditions", ""), key=f"c_{rid}")
        note = st.text_input("Observações do canteiro", w.get("local_note", ""), key=f"n_{rid}")
        materials = st.text_area("Materiais recebidos ou utilizados", content.get("materials", ""), key=f"m_{rid}")
        safety = st.text_area("Segurança (incidentes, condições inseguras, medidas)", content.get("safety", ""), key=f"s_{rid}")
        if st.button("Salvar estes campos", key=f"sv_{rid}"):
            content["weather"] = {**w, "temperature": temp, "conditions": cond, "local_note": note,
                                  "source": "informado pelo usuário"}
            content["materials"], content["safety"] = materials, safety
            repo.update_rdo_content(rid, content)
            st.success("Salvo.")

        st.divider()
        st.markdown("**Adicionar mão de obra**")
        a, b, c, d = st.columns([3, 2, 2, 1])
        company = a.text_input("Empresa", key=f"lc_{rid}")
        role = b.text_input("Função", key=f"lr_{rid}")
        disc = c.text_input("Disciplina", key=f"ld_{rid}")
        count = d.number_input("Qtd.", min_value=0, value=1, key=f"lq_{rid}")
        if st.button("Adicionar mão de obra", key=f"lb_{rid}"):
            content.setdefault("labor", []).append(
                {"company": company, "role": role, "discipline": disc, "count": int(count), "activity_id": None})
            repo.update_rdo_content(rid, content)
            st.rerun()

        st.divider()
        st.markdown("**Registrar avanço de uma atividade escolhendo na lista**")
        pick = st.selectbox("Atividade", [CHOOSE] + [activity_label(a) for a in activities], key=f"ma_{rid}")
        q1, q2, q3 = st.columns(3)
        qty = q1.number_input("Quantidade executada (opcional)", min_value=0.0, value=0.0, key=f"mq_{rid}")
        pct = q2.number_input("Percentual acumulado (opcional)", min_value=0, max_value=99, value=0, key=f"mp_{rid}")
        done = q3.checkbox("Concluída (100%)", key=f"md_{rid}")
        if st.button("Registrar avanço", key=f"mb_{rid}", disabled=pick == CHOOSE):
            act = next(a for a in activities if activity_label(a) == pick)
            svc.merge_confirmed_activity(
                content, {"qty": qty or None, "unit": act.unit, "pct": float(pct) if pct else None, "completed": done}, act)
            repo.update_rdo_content(rid, content)
            st.rerun()
