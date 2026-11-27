"""Geração do PDF do RDO (reportlab). Fotos ao final, com legenda e atividade."""
from __future__ import annotations

from io import BytesIO
from typing import Callable

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import CondPageBreak, Image, KeepTogether, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from .schedule_summary import fmt_date

CATEGORY_LABEL = {
    "atraso": "Atraso", "fornecimento": "Fornecimento", "interferencia": "Interferência",
    "seguranca": "Segurança", "qualidade": "Qualidade", "restricao": "Restrição",
    "paralisacao": "Paralisação", "outro": "Outro",
}


def _esc(text) -> str:
    return (str(text or "").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
            .replace("\n", "<br/>"))


def build_rdo_pdf(
    content: dict,
    schedule_summary: dict | None = None,
    photo_loader: Callable[[str], bytes] | None = None,
    status_label: str = "RASCUNHO",
    date_format: str = "%d/%m/%y",
) -> bytes:
    """Devolve os bytes do PDF. schedule_summary vem de reports.schedule_summary.summarize()."""
    ss = getSampleStyleSheet()
    body = ParagraphStyle("body", parent=ss["BodyText"], fontSize=9.5, leading=12.5)
    small = ParagraphStyle("small", parent=body, fontSize=8.5, textColor=colors.HexColor("#5B636B"))
    h2 = ParagraphStyle("h2", parent=ss["Heading2"], fontSize=11.5, spaceBefore=10, spaceAfter=4,
                        textColor=colors.HexColor("#0F5FA8"))
    title = ParagraphStyle("title", parent=ss["Title"], fontSize=17, alignment=0, spaceAfter=2)

    buf = BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=16 * mm, rightMargin=16 * mm,
                            topMargin=14 * mm, bottomMargin=14 * mm,
                            title=f"RDO nº {content.get('number') or ''}")
    grid = TableStyle([
        ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#C9CED3")),
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#EEF2F6")),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("FONTSIZE", (0, 0), (-1, -1), 8.5),
    ])

    def table(rows, widths):
        t = Table([[Paragraph(_esc(c), small if i else ParagraphStyle("hd", parent=small, textColor=colors.black))
                    for c in r] for i, r in enumerate(rows)], colWidths=widths, repeatRows=1)
        t.setStyle(grid)
        return t

    number = content.get("number")
    story = [Paragraph(f"Relatório Diário de Obra nº {number:03d}" if number else "Relatório Diário de Obra", title),
             Paragraph(f"<b>{_esc(status_label)}</b>", small), Spacer(1, 4)]

    # 1. Identificação
    from datetime import date as _d
    rdo_date = _d.fromisoformat(content["date"]).strftime(date_format)
    ident = [["Empresa", content.get("company") or "-", "Data", rdo_date],
             ["Projeto", content.get("project") or "-", "Responsável", content.get("author") or "-"],
             ["Cliente", content.get("client") or "-", "Nº do RDO", f"{number:03d}" if number else "-"]]
    t = Table([[Paragraph(f"<b>{_esc(a)}</b>", small), Paragraph(_esc(b), body),
                Paragraph(f"<b>{_esc(c)}</b>", small), Paragraph(_esc(d), body)] for a, b, c, d in ident],
              colWidths=[24 * mm, 62 * mm, 26 * mm, 62 * mm])
    t.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#C9CED3")),
                           ("BACKGROUND", (0, 0), (0, -1), colors.HexColor("#EEF2F6")),
                           ("BACKGROUND", (2, 0), (2, -1), colors.HexColor("#EEF2F6"))]))
    story += [t]

    # 2. Clima
    w = content.get("weather") or {}
    story += [Paragraph("Condições climáticas", h2),
              Paragraph(f"Temperatura: {_esc(w.get('temperature') or '-')} · Condições: {_esc(w.get('conditions') or '-')}"
                        f" <i>(informado pelo usuário)</i>", body)]
    if w.get("local_note"):
        story.append(Paragraph(f"Observações do canteiro: {_esc(w['local_note'])}", body))

    # 3. Atividades
    story.append(Paragraph("Atividades executadas", h2))
    acts = content.get("activities") or []
    if acts:
        rows = [["Código", "Atividade", "Disciplina", "Quantidade", "Avanço", "Observações"]]
        for a in acts:
            qty = f"{a['qty']:g} {a.get('unit') or ''}".strip() if a.get("qty") is not None else "-"
            pct = "Concluída (100%)" if a.get("completed") else (f"{a['pct']:.0f}%" if a.get("pct") is not None else "não medido")
            rows.append([a["activity_id"], a["name"], a.get("discipline") or "-", qty, pct, a.get("note") or ""])
        story.append(table(rows, [16 * mm, 50 * mm, 24 * mm, 24 * mm, 24 * mm, 36 * mm]))
    else:
        story.append(Paragraph("Nenhuma atividade registrada.", small))

    # 4. Mão de obra
    story.append(Paragraph("Mão de obra", h2))
    labor = content.get("labor") or []
    if labor:
        rows = [["Empresa", "Disciplina", "Função", "Quantidade"]] + [
            [l.get("company") or "-", l.get("discipline") or "-", l.get("role") or "-", l["count"]] for l in labor]
        rows.append(["Total", "", "", sum(int(l["count"]) for l in labor)])
        story.append(table(rows, [52 * mm, 42 * mm, 50 * mm, 30 * mm]))
    else:
        story.append(Paragraph("Não informada.", small))

    # 5. Equipamentos, materiais, segurança
    story.append(Paragraph("Equipamentos", h2))
    eq = content.get("equipment") or []
    story.append(table([["Equipamento", "Quantidade"]] + [[e["type"], e["quantity"]] for e in eq], [120 * mm, 54 * mm])
                 if eq else Paragraph("Não informado.", small))
    story += [Paragraph("Materiais recebidos ou utilizados", h2), Paragraph(_esc(content.get("materials") or "Não informado."), body),
              Paragraph("Segurança", h2), Paragraph(_esc(content.get("safety") or "Sem registros."), body)]

    # 6. Ocorrências
    story.append(Paragraph("Ocorrências", h2))
    occ = content.get("occurrences") or []
    if occ:
        rows = [["Categoria", "Descrição", "Atividade", "Impacto no prazo (informado)"]]
        for o in occ:
            if o.get("affects_deadline") is True and o.get("impact_days"):
                imp = f"{'Atraso' if o.get('impact_kind', 'atraso') == 'atraso' else 'Antecipação'} de {o['impact_days']} dia(s)"
            elif o.get("affects_deadline") is False:
                imp = "Sem impacto"
            else:
                imp = "Não informado"
            rows.append([CATEGORY_LABEL.get(o.get("category"), "Outro"), o["text"], o.get("activity_id") or "-", imp])
        story.append(table(rows, [26 * mm, 76 * mm, 22 * mm, 50 * mm]))
    else:
        story.append(Paragraph("Sem ocorrências.", small))

    if content.get("general"):
        story += [Paragraph("Informações gerais", h2), Paragraph(_esc(content["general"]), body)]

    # 7. Resumo do cronograma
    if schedule_summary:
        s = schedule_summary
        story.append(Paragraph("Resumo do cronograma", h2))
        story.append(table([
            ["Início (baseline)", "Término (baseline)", "Tendência de término", "Desvio", "Avanço planejado", "Avanço realizado"],
            [fmt_date(s["baseline_start"], date_format), fmt_date(s["baseline_finish"], date_format),
             fmt_date(s["trend_finish"], date_format) if s.get("trend_finish") else "não calculável",
             s["deviation_label"], f"{s['planned']:.0f}%", f"{s['realized']:.0f}%"],
        ], [29 * mm] * 6))
        story.append(Paragraph("Datas e desvio em dias úteis, calculados pelo sistema a partir de RDOs aprovados; "
                               "o avanço realizado considera apenas atividades medidas.", small))

    # 8. Fotografias (no final)
    photos = content.get("photos") or []
    if photos and photo_loader:
        story += [CondPageBreak(100 * mm), Paragraph("Registro fotográfico", h2)]
        for p in photos:
            try:
                img = Image(BytesIO(photo_loader(p["path"])))
                ratio = min(120 * mm / img.imageWidth, 90 * mm / img.imageHeight)
                img.drawWidth, img.drawHeight = img.imageWidth * ratio, img.imageHeight * ratio
                cap = Paragraph(f"<b>{_esc(p.get('activity_id') or 'Sem atividade')}</b> · {_esc(p.get('caption') or '')}", small)
                story.append(KeepTogether([img, cap, Spacer(1, 8)]))
            except Exception:
                story.append(Paragraph(f"(foto indisponível: {_esc(p.get('caption') or p.get('path'))})", small))

    doc.build(story)
    return buf.getvalue()
