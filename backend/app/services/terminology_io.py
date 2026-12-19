import csv
import io
import json
import unicodedata
from dataclasses import dataclass, field
from typing import Any

from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.entities import TerminologyAlias, TerminologyEntry
from app.schemas.api import TerminologyCreate

CSV_COLUMNS = [
    "canonical_name",
    "hanzi",
    "pronunciation",
    "term_type",
    "description",
    "source",
    "aliases",
    "verified",
]
ALIAS_SEPARATOR = "|"
FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")
EDITABLE_FIELDS = ("canonical_name", "hanzi", "pronunciation", "term_type", "description", "source")


class TerminologyFormatError(ValueError):
    pass


@dataclass
class ImportReport:
    created: int = 0
    updated: int = 0
    unchanged: int = 0
    errors: list[dict[str, Any]] = field(default_factory=list)


def _nfc(value: str | None) -> str | None:
    if value is None:
        return None
    cleaned = unicodedata.normalize("NFC", value).strip()
    return cleaned or None


def _csv_safe(value: str | None) -> str:
    text = value or ""
    return f"'{text}" if text.startswith(FORMULA_PREFIXES) else text


def _csv_unescape(value: str | None) -> str | None:
    if value and value.startswith("'") and value[1:].startswith(FORMULA_PREFIXES):
        return value[1:]
    return value


def _key(canonical_name: str, hanzi: str | None, term_type: str) -> tuple[str, str, str]:
    return (canonical_name.casefold(), hanzi or "", term_type.casefold())


async def _aliases_by_entry(session: AsyncSession) -> dict[Any, list[str]]:
    result: dict[Any, list[str]] = {}
    for alias in (await session.scalars(select(TerminologyAlias))).all():
        result.setdefault(alias.entry_id, []).append(alias.alias)
    return result


async def export_terminology(session: AsyncSession) -> list[dict[str, Any]]:
    entries = (
        await session.scalars(
            select(TerminologyEntry).order_by(
                TerminologyEntry.canonical_name, TerminologyEntry.term_type
            )
        )
    ).all()
    aliases = await _aliases_by_entry(session)
    return [
        {
            "canonical_name": entry.canonical_name,
            "hanzi": entry.hanzi,
            "pronunciation": entry.pronunciation,
            "term_type": entry.term_type,
            "description": entry.description,
            "source": entry.source,
            "aliases": sorted(aliases.get(entry.id, [])),
            "verified": entry.verified,
        }
        for entry in entries
    ]


def rows_to_csv(rows: list[dict[str, Any]]) -> str:
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(CSV_COLUMNS)
    for row in rows:
        writer.writerow(
            [
                _csv_safe(row["canonical_name"]),
                _csv_safe(row["hanzi"]),
                _csv_safe(row["pronunciation"]),
                _csv_safe(row["term_type"]),
                _csv_safe(row["description"]),
                _csv_safe(row["source"]),
                _csv_safe(ALIAS_SEPARATOR.join(row["aliases"])),
                "true" if row["verified"] else "false",
            ]
        )
    return "\ufeff" + output.getvalue()


def parse_terminology_file(data: bytes, filename: str) -> list[dict[str, Any]]:
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise TerminologyFormatError("Tệp phải mã hóa UTF-8") from exc
    suffix = filename.rsplit(".", 1)[-1].casefold() if "." in filename else ""
    if suffix == "json":
        try:
            payload = json.loads(text)
        except json.JSONDecodeError as exc:
            raise TerminologyFormatError(f"JSON không hợp lệ: dòng {exc.lineno}") from exc
        if isinstance(payload, dict) and isinstance(payload.get("items"), list):
            payload = payload["items"]
        if not isinstance(payload, list) or not all(isinstance(item, dict) for item in payload):
            raise TerminologyFormatError('JSON phải là mảng object hoặc {"items": [...]}')
        return payload
    if suffix == "csv":
        reader = csv.DictReader(io.StringIO(text))
        missing = {"canonical_name", "term_type"} - set(reader.fieldnames or [])
        if missing:
            raise TerminologyFormatError(f"CSV thiếu cột: {', '.join(sorted(missing))}")
        rows: list[dict[str, Any]] = []
        for raw in reader:
            row: dict[str, Any] = {
                key: _csv_unescape(value) for key, value in raw.items() if key is not None
            }
            aliases = row.get("aliases") or ""
            row["aliases"] = [item for item in aliases.split(ALIAS_SEPARATOR) if item.strip()]
            rows.append(row)
        return rows
    raise TerminologyFormatError("Chỉ hỗ trợ tệp .csv hoặc .json")


def _validate(row: dict[str, Any]) -> TerminologyCreate:
    values = {name: _nfc(row.get(name)) for name in EDITABLE_FIELDS}
    aliases_raw = row.get("aliases") or []
    if not isinstance(aliases_raw, list):
        raise ValueError("aliases phải là mảng")
    aliases = sorted({alias for item in aliases_raw if (alias := _nfc(str(item)))})
    return TerminologyCreate(**values, aliases=aliases, verified=False)


async def import_terminology(
    session: AsyncSession, rows: list[dict[str, Any]], *, dry_run: bool
) -> ImportReport:
    """Imported entries are never auto-verified; verified entries are never overwritten."""
    report = ImportReport()
    validated: list[tuple[int, TerminologyCreate]] = []
    seen: dict[tuple[str, str, str], int] = {}
    for index, row in enumerate(rows, start=1):
        try:
            item = _validate(row)
        except (ValidationError, ValueError, TypeError) as exc:
            message = (
                "; ".join(
                    f"{'.'.join(str(part) for part in error['loc'])}: {error['msg']}"
                    for error in exc.errors()
                )
                if isinstance(exc, ValidationError)
                else str(exc)
            )
            report.errors.append({"row": index, "message": message})
            continue
        key = _key(item.canonical_name, item.hanzi, item.term_type)
        if key in seen:
            report.errors.append(
                {"row": index, "message": f"Trùng với dòng {seen[key]} trong cùng tệp"}
            )
            continue
        seen[key] = index
        validated.append((index, item))

    entries = (await session.scalars(select(TerminologyEntry))).all()
    existing = {
        _key(entry.canonical_name, entry.hanzi, entry.term_type): entry for entry in entries
    }
    aliases = await _aliases_by_entry(session)
    for index, item in validated:
        entry = existing.get(_key(item.canonical_name, item.hanzi, item.term_type))
        if entry is None:
            report.created += 1
            if not dry_run:
                new_entry = TerminologyEntry(**item.model_dump(exclude={"aliases"}))
                session.add(new_entry)
                await session.flush()
                session.add_all(
                    [TerminologyAlias(entry_id=new_entry.id, alias=a) for a in item.aliases]
                )
            continue
        changed_fields = {
            name: getattr(item, name)
            for name in EDITABLE_FIELDS
            if getattr(item, name) != getattr(entry, name)
        }
        alias_changed = sorted(aliases.get(entry.id, [])) != item.aliases
        if not changed_fields and not alias_changed:
            report.unchanged += 1
            continue
        if entry.verified:
            report.errors.append(
                {
                    "row": index,
                    "message": "Thuật ngữ đã xác minh khác với tệp import; "
                    "cần người có chuyên môn sửa thủ công",
                }
            )
            continue
        report.updated += 1
        if not dry_run:
            for name, value in changed_fields.items():
                setattr(entry, name, value)
            if alias_changed:
                for alias in (
                    await session.scalars(
                        select(TerminologyAlias).where(TerminologyAlias.entry_id == entry.id)
                    )
                ).all():
                    await session.delete(alias)
                await session.flush()
                session.add_all(
                    [TerminologyAlias(entry_id=entry.id, alias=a) for a in item.aliases]
                )
    return report
