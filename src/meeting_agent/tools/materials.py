"""Read business-provided materials for the material review agent, without leaking values.

Spreadsheets are summarized in code: sheet names, the header row, column formats and a
few sample rows whose values are reduced to their shape (2026-01-05 -> 9999-99-99,
홍길동 -> 한글3자). Developers need the layout, not the data, so no cell value leaves the
app. Screenshots are passed through unchanged; the UI asks analysts to redact them.
"""

from __future__ import annotations

import csv
import io
import re
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from typing import Literal

from meeting_agent.errors import InputValidationError

TABLE_EXTENSIONS = {".xlsx", ".csv"}
IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg"}
MAX_MATERIAL_BYTES = 10 * 1024 * 1024
MAX_MATERIALS = 10
MAX_IMAGES = 5
SAMPLE_ROWS = 5
HANGUL_RUN = re.compile(r"[가-힣]+")


@dataclass(frozen=True)
class Material:
    name: str
    kind: Literal["table", "image"]
    content: bytes

    @property
    def size_kb(self) -> int:
        return max(1, round(len(self.content) / 1024))


def load_materials(files: list[tuple[str, bytes]]) -> list[Material]:
    """Validate uploads by type, size and count; the file name becomes the material id."""

    if not files:
        raise InputValidationError("검토할 자료 파일을 하나 이상 선택하세요.")
    if len(files) > MAX_MATERIALS:
        raise InputValidationError(f"자료는 한 번에 최대 {MAX_MATERIALS}개까지 검토할 수 있습니다.")
    materials: list[Material] = []
    for raw_name, content in files:
        name = Path(raw_name).name
        suffix = Path(name).suffix.lower()
        if suffix in TABLE_EXTENSIONS:
            kind: Literal["table", "image"] = "table"
        elif suffix in IMAGE_EXTENSIONS:
            kind = "image"
        else:
            raise InputValidationError(f"{name} — 엑셀(xlsx)·CSV·화면 캡처(png·jpg)만 검토할 수 있습니다.")
        if not content or len(content) > MAX_MATERIAL_BYTES:
            raise InputValidationError(f"{name} — 비어 있거나 10MB를 넘는 파일입니다.")
        if any(m.name == name for m in materials):
            raise InputValidationError(f"{name} — 같은 이름의 파일이 두 번 선택되었습니다.")
        materials.append(Material(name=name, kind=kind, content=content))
    if sum(m.kind == "image" for m in materials) > MAX_IMAGES:
        raise InputValidationError(f"화면 캡처는 한 번에 최대 {MAX_IMAGES}개까지 검토할 수 있습니다.")
    return materials


def mask_value(value: object) -> str:
    """Keep only the shape of a cell value: digits -> 9, letters -> A/a, Hangul runs -> 한글N자."""

    if value is None:
        return ""
    if isinstance(value, datetime):
        value = value.strftime("%Y-%m-%d %H:%M") if (value.hour or value.minute) else value.strftime("%Y-%m-%d")
    elif isinstance(value, date):
        value = value.isoformat()
    elif isinstance(value, float) and value.is_integer():
        value = int(value)
    text = str(value).strip()
    out: list[str] = []
    index = 0
    while index < len(text):
        run = HANGUL_RUN.match(text, index)
        if run:
            out.append(f"한글{len(run.group())}자")
            index = run.end()
            continue
        ch = text[index]
        if ch.isdigit():
            out.append("9")
        elif ch.isascii() and ch.isalpha():
            out.append("A" if ch.isupper() else "a")
        else:
            out.append(ch)
        index += 1
    return "".join(out)


def _format_of(values: list[object]) -> str:
    present = [v for v in values if v not in (None, "")]
    if not values or not present:
        return "빈 값"
    kinds = set()
    for value in present:
        if isinstance(value, (datetime, date)) or re.fullmatch(r"\d{4}[-./]\d{1,2}[-./]\d{1,2}.*", str(value)):
            kinds.add("날짜")
        elif isinstance(value, (int, float)) or re.fullmatch(r"-?[\d,]+(\.\d+)?", str(value)):
            kinds.add("숫자")
        else:
            kinds.add("텍스트")
    label = "·".join(sorted(kinds))
    empty = 1 - len(present) / len(values)
    return f"{label} (빈 값 {empty:.0%})" if empty else label


def _rows(material: Material, sheet: str) -> tuple[list[str], str, list[list[object]]]:
    if Path(material.name).suffix.lower() == ".csv":
        for encoding in ("utf-8-sig", "cp949"):
            try:
                text = material.content.decode(encoding)
                break
            except UnicodeDecodeError:
                continue
        else:
            raise InputValidationError(f"{material.name} — CSV 인코딩을 읽지 못했습니다(UTF-8·CP949).")
        try:
            dialect = csv.Sniffer().sniff(text[:4096], delimiters=",;\t|")
        except csv.Error:
            dialect = csv.excel
        return ["(CSV)"], "(CSV)", [list(row) for row in csv.reader(io.StringIO(text), dialect)]
    from openpyxl import load_workbook

    try:
        workbook = load_workbook(io.BytesIO(material.content), read_only=True, data_only=True)
    except Exception as exc:  # corrupt or password-protected workbooks
        raise InputValidationError(f"{material.name} — 엑셀 파일을 열지 못했습니다.") from exc
    sheets = list(workbook.sheetnames)
    chosen = sheet if sheet in sheets else sheets[0]
    rows = [list(row) for row in workbook[chosen].iter_rows(values_only=True)]
    workbook.close()
    return sheets, chosen, rows


def table_summary(material: Material, sheet: str = "") -> dict:
    """Layout of one sheet (or the CSV): header row, column formats and masked samples."""

    sheets, chosen, rows = _rows(material, sheet)
    filled = [i for i, row in enumerate(rows) if any(v not in (None, "") for v in row)]
    if not filled:
        return {"file": material.name, "sheets": sheets, "sheet": chosen, "columns": [], "row_count": 0}
    # The header is the first row with at least two filled cells; titles above it are kept as notes.
    header_index = next((i for i in filled if sum(v not in (None, "") for v in rows[i]) >= 2), filled[0])
    header = [str(v).strip() if v not in (None, "") else f"(열 {n + 1})" for n, v in enumerate(rows[header_index])]
    body = [row for row in rows[header_index + 1:] if any(v not in (None, "") for v in row)]
    columns = [
        {"name": name, "format": _format_of([row[n] if n < len(row) else None for row in body])}
        for n, name in enumerate(header)
    ]
    return {
        "file": material.name,
        "sheets": sheets,
        "sheet": chosen,
        "title_rows": [" ".join(str(v) for v in rows[i] if v not in (None, "")) for i in filled if i < header_index],
        "header_row": header_index + 1,
        "columns": columns,
        "row_count": len(body),
        "sample_rows_masked": [
            {header[n]: mask_value(row[n]) for n in range(min(len(header), len(row)))} for row in body[:SAMPLE_ROWS]
        ],
    }
