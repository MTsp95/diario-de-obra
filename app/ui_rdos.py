"""Tela: lista de RDOs, revisão, envio para aprovação, aprovação/devolução e PDF."""
from __future__ import annotations

from datetime import date

import pandas as pd
import streamlit as st

from ai.agent import EditRejected, edit_rdo
from ai.provider import AIError
from app.common import (
    CATEGORY_LABEL, CATEGORY_OPTIONS, DATE_FMT, STATUS_LABEL, current_project, get_provider, has_role,
    project_workdays,
)
from data.repository import EDITABLE_STATUS, RepoError
from reports.pdf import build_rdo_pdf
from reports.schedule_summary import summarize
from services import rdo_service as svc

AFFECTS = {None: "Não informado", True: "Sim", False: "Não"}
AFFECTS_REV = {v: k for k, v in AFFECTS.items()}


def render(repo, profile):
    project = current_project(repo)
    if project is None:
        st.info("Crie ou escolha um projeto na barra lateral.")
        return
    st.header("RDOs")
    rdos = repo.list_rdos(project["id"])
    if not rdos:
        st.info("Nenhum RDO ainda. Comece pela aba 'Conversa do dia'.")
        return

    q = st.text_input("Buscar por número ou data (ex.: 14 ou 04/11)")
    shown = [r for r in reversed(rdos)
             if not q or q.strip() in f"{r['number']} {r['number']:03d} {date.fromisoformat(str(r['rdo_date'])[:10]):%d/%m/%Y}"]
    labels = {r["id"]: f"RDO {r['number']:03d} · {date.fromisoformat(str(r['rdo_date'])[:10]):%d/%m/%Y} · {STATUS_LABEL[r['status']]}"
              for r in shown}
    if not shown:
        st.caption("Nada encontrado.")
        return
    rid = st.selectbox("Escolha o RDO", list(labels), format_func=labels.get)
    rdo = repo.get_rdo(rid)
    editable = rdo["status"] in EDITABLE_STATUS

    if rdo["status"] == "approved":
        st.success("RDO aprovado e bloqueado. Este é o registro definitivo.")
    elif rdo["status"] == "returned":
        st.warning(f"Devolvido para correção: {rdo['return_reason']}")
    elif rdo["status"] == "submitted":
        st.info("Aguardando aprovação.")

    content = rdo["content"]
    _review(repo, rdo, content, editable)
    _actions(repo, project, rdo, profile)


def _df(rows, cols):
    return pd.DataFrame(rows or [], columns=cols)


def _review(repo, rdo, content, editable):
    rid = rdo["id"]
    w = content.get("weather") or {}
    st.markdown(f"**Clima:** {w.get('temperature') or '-'} · {w.get('conditions') or '-'} "
                f"({w.get('source', 'informado pelo usuário')})")

    st.markdown("**Atividades executadas**")
    act_df = _df(content.get("activities"), ["activity_id", "name", "qty", "unit", "pct", "completed", "note"])
    act_ed = st.data_editor(
        act_df, key=f"ea_{rid}", hide_index=True, use_container_width=True, num_rows="dynamic",
        disabled=True if not editable else ["activity_id", "name"],
        column_config={"activity_id": "Código", "name": "Atividade", "qty": "Quantidade", "unit": "Un.",
                       "pct": st.column_config.NumberColumn("Avanço %", min_value=0, max_value=100),
                       "completed": "Concluída", "note": "Observações"},
    )

    st.markdown("**Mão de obra**")
    lab_ed = st.data_editor(
        _df(content.get("labor"), ["company", "discipline", "role", "count"]), key=f"el_{rid}", hide_index=True,
        use_container_width=True, num_rows="dynamic", disabled=not editable,
        column_config={"company": "Empresa", "discipline": "Disciplina", "role": "Função",
                       "count": st.column_config.NumberColumn("Qtd.", min_value=0, step=1)},
    )

    st.markdown("**Equipamentos**")
    eq_ed = st.data_editor(
        _df(content.get("equipment"), ["type", "quantity"]), key=f"ee_{rid}", hide_index=True,
        use_container_width=True, num_rows="dynamic", disabled=not editable,
        column_config={"type": "Equipamento", "quantity": st.column_config.NumberColumn("Qtd.", min_value=0, step=1)},
    )

    st.markdown("**Ocorrências** (o impacto no prazo é o que o usuário informou)")
    occ_rows = [{
        "text": o["text"], "category": o.get("category", "outro"), "activity_id": o.get("activity_id") or "",
        "affects": AFFECTS[o.get("affects_deadline")], "impact_days": o.get("impact_days"),
        "impact_kind": "Antecipação" if o.get("impact_kind") == "antecipacao" else "Atraso",
    } for o in content.get("occurrences", [])]
    occ_ed = st.data_editor(
        _df(occ_rows, ["text", "category", "activity_id", "affects", "impact_days", "impact_kind"]),
        key=f"eo_{rid}", hide_index=True, use_container_width=True, num_rows="dynamic", disabled=not editable,
        column_config={
            "text": "Descrição",
            "category": st.column_config.SelectboxColumn("Categoria", options=CATEGORY_OPTIONS),
            "activity_id": "Atividade",
            "affects": st.column_config.SelectboxColumn("Afeta o prazo?", options=list(AFFECTS.values())),
            "impact_days": st.column_config.NumberColumn("Dias úteis", min_value=0, step=1),
            "impact_kind": st.column_config.SelectboxColumn("Tipo", options=["Atraso", "Antecipação"]),
        },
    )

    materials = st.text_area("Materiais", content.get("materials", ""), key=f"rm_{rid}", disabled=not editable)
    safety = st.text_area("Segurança", content.get("safety", ""), key=f"rs_{rid}", disabled=not editable)
    general = st.text_area("Informações gerais", content.get("general", ""), key=f"rg_{rid}", disabled=not editable)

    if content.get("photos"):
        st.caption(f"{len(content['photos'])} foto(s) anexada(s); aparecem no final do PDF, com legenda.")

    if not editable:
        return
    if st.button("Salvar alterações", key=f"save_{rid}", type="primary"):
        valid_ids = {a["activity_id"] for a in content.get("activities", [])}
        new = dict(content)
        new["activities"] = [
            {**{k: (None if pd.isna(v) else v) for k, v in r.items()}, "completed": bool(r["completed"]),
             "discipline": next((a.get("discipline", "") for a in content["activities"] if a["activity_id"] == r["activity_id"]), "")}
            for r in act_ed.to_dict("records") if r["activity_id"] in valid_ids
        ]
        new["labor"] = [{"company": r["company"] or "", "discipline": r["discipline"] or "", "role": r["role"] or "",
                         "count": int(r["count"] or 0), "activity_id": None}
                        for r in lab_ed.to_dict("records") if (r["company"] or r["role"] or r["count"])]
        new["equipment"] = [{"type": r["type"], "quantity": int(r["quantity"] or 0)}
                            for r in eq_ed.to_dict("records") if r["type"]]
        occs = []
        for r in occ_ed.to_dict("records"):
            if not r["text"]:
                continue
            days = None if pd.isna(r["impact_days"]) else int(r["impact_days"])
            affects = AFFECTS_REV.get(r["affects"])
            occs.append({"text": r["text"], "category": r["category"] or "outro", "activity_id": r["activity_id"] or None,
                         "may_affect_deadline": affects is not None, "affects_deadline": affects,
                         "impact_days": days if affects else None,
                         "impact_kind": "antecipacao" if r["impact_kind"] == "Antecipação" else "atraso"})
        new["occurrences"] = occs
        new["materials"], new["safety"], new["general"] = materials, safety, general
        repo.update_rdo_content(rid, new)
        st.success("Alterações salvas.")
        st.rerun()

    st.markdown("**Pedir uma alteração pontual à IA** (salve suas edições antes)")
    ask = st.text_input("Ex.: Altere a quantidade de montadores da empresa X para 25", key=f"ai_{rid}")
    if st.button("Aplicar", key=f"aib_{rid}", disabled=not ask):
        try:
            new, changes, msg = edit_rdo(get_provider(), content, ask)
        except (AIError, EditRejected) as exc:
            st.error(f"Não apliquei nenhuma alteração: {exc}")
            return
        if msg:
            st.info(msg)
        else:
            repo.update_rdo_content(rid, new)
            st.success("Alterado: " + "; ".join(changes))
            st.rerun()


def _actions(repo, project, rdo, profile):
    rid = rdo["id"]
    st.divider()
    if rdo["status"] in EDITABLE_STATUS:
        if st.button("Enviar para aprovação", key=f"sub_{rid}", type="primary"):
            svc.submit_rdo(repo, rid)
            st.rerun()
    elif rdo["status"] == "submitted":
        if not has_role(profile, "approver"):
            st.caption("Você não tem permissão para aprovar.")
        else:
            just = st.text_area("Justificativa (obrigatória para devolver)", key=f"just_{rid}")
            c1, c2 = st.columns(2)
            if c1.button("Aprovar e bloquear", key=f"ap_{rid}", type="primary", use_container_width=True):
                try:
                    svc.approve_rdo(repo, rid, profile["user_id"], _pdf_builder(repo, project, rdo, "APROVADO"))
                    st.success("RDO aprovado e bloqueado. O PDF definitivo foi guardado.")
                    st.rerun()
                except Exception as exc:
                    st.error(f"Não aprovei, nada foi alterado: {exc}")
            if c2.button("Devolver para correção", key=f"ret_{rid}", use_container_width=True):
                try:
                    svc.return_rdo(repo, rid, just)
                    st.rerun()
                except RepoError as exc:
                    st.error(str(exc))

    # PDF
    if rdo["status"] == "approved" and rdo.get("pdf_path"):
        try:
            st.download_button("Baixar PDF definitivo", repo.download_file(rdo["pdf_path"]),
                               f"RDO-{rdo['number']:03d}.pdf", "application/pdf")
        except Exception:
            st.caption("PDF definitivo indisponível no momento.")
    elif rdo["status"] != "approved":
        status = svc.project_status(repo, project["id"], date.fromisoformat(rdo["content"]["date"]),
                                    project_workdays(project))
        if st.button("Gerar prévia em PDF", key=f"pv_{rid}"):
            pdf = build_rdo_pdf(rdo["content"], summarize(status), repo.download_file,
                                STATUS_LABEL[rdo["status"]].upper(), DATE_FMT)
            st.download_button("Baixar prévia", pdf, f"previa-RDO-{rdo['number']:03d}.pdf", "application/pdf",
                               key=f"dl_{rid}")


def _pdf_builder(repo, project, rdo, label):
    def build(entries, impacts):
        status = svc.project_status(repo, project["id"], date.fromisoformat(rdo["content"]["date"]),
                                    project_workdays(project), extra_entries=entries, extra_impacts=impacts)
        return build_rdo_pdf(rdo["content"], summarize(status), repo.download_file, label, DATE_FMT)

    return build
