"""Importação de cronograma a partir de Excel/CSV, com prévia e avisos.

O importador só lê e valida. Nada é gravado aqui: o usuário vê a prévia e
confirma antes (regra do Prompt Mestre, item 4.3).
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import IO

import pandas as pd

from .workcalendar import DEFAULT_WORKDAYS, add_workdays, count_workdays, next_workday
from .schedule import Activity, ScheduleError, compute_cpm

# nome normalizado da coluna -> campo interno
ALIASES = {
    "id": "id", "codigo": "id", "cod": "id", "atividade_id": "id", "id_atividade": "id",
    "nome": "name", "atividade": "name", "descricao": "name", "name": "name",
    "inicio": "start", "start": "start", "data_inicio": "start",
    "fim": "end", "termino": "end", "end": "end", "data_fim": "end", "data_termino": "end",
    "duracao": "duration", "duration": "duration", "duracao_dias": "duration",
    "predecessoras": "predecessors", "predecessora": "predecessors", "predecessors": "predecessors",
    "predecessoras_id": "predecessors", "predecessora_id": "predecessors", "predecessoras_ids": "predecessors",
    "disciplina": "discipline", "discipline": "discipline",
    "responsavel": "responsible", "responsible": "responsible",
    "quantidade_total": "total_qty", "qtd_total": "total_qty", "quantidade": "total_qty",
    "unidade": "unit", "unit": "unit",
    "pai": "parent", "parent": "parent", "wbs": "parent", "resumo": "parent",
}


@dataclass
class Issue:
    level: str  # "erro" | "aviso"
    message: str


@dataclass
class ImportResult:
    activities: list[Activity] = field(default_factory=list)
    issues: list[Issue] = field(default_factory=list)

    @property
    def has_errors(self) -> bool:
        return any(i.level == "erro" for i in self.issues)


def _norm(text: str) -> str:
    text = unicodedata.normalize("NFKD", str(text)).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "_", text.lower()).strip("_")


def _to_date(value) -> date | None:
    if value is None or (isinstance(value, float) and pd.isna(value)) or pd.isna(value):
        return None
    try:
        return pd.to_datetime(value, dayfirst=True).date()
    except (ValueError, TypeError):
        return None


def _to_float(value) -> float | None:
    if value is None or pd.isna(value):
        return None
    try:
        return float(str(value).replace(",", "."))
    except ValueError:
        return None


_PRED_RE = re.compile(r"^(?P<id>.+?)\s*(?P<type>FS|SS|FF|SF)?\s*(?P<lag>[+-]\s*\d+\s*d?)?$", re.IGNORECASE)


_EMPTY_MARKS = {"", "-", "—", "–", "nan", "nenhuma", "nenhum", "n/a", "na", "none"}


def _as_text(value) -> str:
    """Texto limpo de uma célula; número inteiro vira '2' (e não '2.0')."""
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value).strip()


def parse_predecessors(raw, issues: list[Issue], activity_id: str) -> list[str]:
    if raw is None or (not isinstance(raw, str) and pd.isna(raw)):
        return []
    if _as_text(raw).lower() in _EMPTY_MARKS:
        return []
    raw = _as_text(raw)
    result: list[str] = []
    for part in re.split(r"[;,]", str(raw)):
        part = part.strip()
        if part.lower() in _EMPTY_MARKS:
            continue
        m = _PRED_RE.match(part)
        pid = (m.group("id").strip() if m else part)
        if m and (m.group("lag") or (m.group("type") and m.group("type").upper() != "FS")):
            issues.append(
                Issue(
                    "aviso",
                    f"{activity_id}: a relação '{part}' tem tipo ou defasagem que o MVP ainda não trata. "
                    "Foi usada como término-início (FS) sem defasagem.",
                )
            )
        result.append(pid)
    return result


def read_schedule(source: str | IO, workdays: tuple[int, ...] = DEFAULT_WORKDAYS) -> ImportResult:
    """Lê .xlsx ou .csv e devolve as atividades e os avisos para a prévia."""
    result = ImportResult()
    name = getattr(source, "name", source if isinstance(source, str) else "")
    try:
        if str(name).lower().endswith(".csv"):
            raw = pd.read_csv(source, sep=None, engine="python", header=None)
        else:
            raw = pd.read_excel(source, header=None)
    except Exception as exc:  # arquivo ilegível
        result.issues.append(Issue("erro", f"Não consegui ler o arquivo: {exc}"))
        return result

    # O cabeçalho pode não estar na primeira linha (títulos e observações acima): procura nas 30 primeiras.
    header_at = 0
    for idx in range(min(30, len(raw))):
        fields = {ALIASES.get(_norm(c)) for c in raw.iloc[idx] if not pd.isna(c)}
        if {"id", "name"} <= fields:
            header_at = idx
            break
    df = raw.iloc[header_at + 1:].copy()
    df.columns = [c if not pd.isna(c) else f"coluna_{n}" for n, c in enumerate(raw.iloc[header_at])]
    df = df.dropna(how="all")  # mantém o número da linha original da planilha
    df = df.rename(columns={c: ALIASES.get(_norm(c), _norm(c)) for c in df.columns})
    df = df.loc[:, ~df.columns.duplicated()]
    for required in ("id", "name"):
        if required not in df.columns:
            result.issues.append(Issue("erro", f"Falta a coluna obrigatória '{required}' (código e nome da atividade)."))
    if "start" not in df.columns and "duration" not in df.columns:
        result.issues.append(Issue("erro", "É preciso ter ao menos a data de início ou a duração."))
    if result.has_errors:
        return result

    # Linhas depois da última atividade (notas de rodapé, legendas) são ignoradas.
    named = df["name"].notna() & (df["name"].astype(str).str.strip() != "")
    if named.any():
        df = df.loc[: named[named].index[-1]]

    seen: set[str] = set()
    for i, row in df.iterrows():
        line = int(i) + 1  # linha na planilha (índice 0 = linha 1)
        aid = _as_text(row["id"]) if not pd.isna(row["id"]) else ""
        name_ = str(row["name"]).strip() if not pd.isna(row["name"]) else ""
        if not aid or not name_:
            result.issues.append(Issue("erro", f"Linha {line}: código ou nome da atividade vazio."))
            continue
        if aid in seen:
            result.issues.append(Issue("erro", f"Linha {line}: o código {aid} aparece mais de uma vez."))
            continue
        seen.add(aid)

        start = _to_date(row.get("start"))
        end = _to_date(row.get("end"))
        duration = _to_float(row.get("duration"))
        duration = int(round(duration)) if duration is not None else None

        if start is None and end is None:
            result.issues.append(Issue("erro", f"{aid}: sem data de início nem de término."))
            continue
        if duration is None:
            if start is not None and end is not None:
                duration = count_workdays(start, end, workdays)
            else:
                result.issues.append(Issue("erro", f"{aid}: sem duração e sem as duas datas para calculá-la."))
                continue
        if start is None:
            start = add_workdays(end, -(max(duration, 1) - 1), workdays)
        if end is None:
            end = add_workdays(next_workday(start, workdays), max(duration, 1) - 1, workdays)
        if end < start:
            result.issues.append(Issue("erro", f"{aid}: o término é anterior ao início."))
            continue

        total_qty = _to_float(row.get("total_qty"))
        result.activities.append(
            Activity(
                id=aid,
                name=name_,
                start=start,
                end=end,
                duration=duration,
                predecessors=parse_predecessors(row.get("predecessors"), result.issues, aid),
                discipline=str(row.get("discipline") or "").strip() if not pd.isna(row.get("discipline")) else "",
                responsible=str(row.get("responsible") or "").strip() if not pd.isna(row.get("responsible")) else "",
                total_qty=total_qty,
                unit=str(row.get("unit") or "").strip() if not pd.isna(row.get("unit")) else "",
                parent=str(row.get("parent") or "").strip() if not pd.isna(row.get("parent")) else "",
            )
        )

    ids = {a.id for a in result.activities}
    for a in result.activities:
        missing = [p for p in a.predecessors if p not in ids]
        if missing:
            result.issues.append(
                Issue("erro", f"{a.id}: predecessora(s) {', '.join(missing)} não existem no arquivo.")
            )
    if not result.activities and not result.has_errors:
        result.issues.append(Issue("erro", "Nenhuma atividade encontrada no arquivo."))

    if not result.has_errors:
        try:
            cpm = compute_cpm(result.activities, workdays)
            for note in cpm.notes:
                result.issues.append(Issue("aviso", note))
        except ScheduleError as exc:
            result.issues.append(Issue("erro", str(exc)))
    return result
