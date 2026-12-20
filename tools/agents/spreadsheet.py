"""
Специализированный Sub-Agent для создания и чтения Excel-таблиц (.xlsx) (SpreadsheetAgent).

Обеспечивает:
- генерацию валидных .xlsx файлов по спецификации Office OpenXML (на чистой стандартной библиотеке Python);
- форматирование заголовков (жирный шрифт, заливка, границы), автоширину столбцов;
- безопасные Excel-формулы (белый список математических/агрегирующих функций, защита от Formula Injection);
- встраивание базовых диаграмм OpenXML (bar / line / pie) по запросу;
- чтение существующих .xlsx книг (sharedStrings + worksheets);
- сохранение в data/generated/spreadsheets/ и возврат AgentResult с Artifact.
"""

from __future__ import annotations

import os
from pathlib import Path
import re
import uuid
import xml.etree.ElementTree as ET
import xml.sax.saxutils as saxutils
import zipfile
from typing import Any, Dict, List, Optional, Tuple, Union

from tools.agents.base import SubAgent
from tools.agents.context import AgentContext
from tools.agents.result import AgentResult, Artifact, ArtifactType

DEFAULT_OUTPUT_DIR = Path("data/generated/spreadsheets")

SAFE_EXCEL_FUNCTIONS = {
    "SUM", "AVERAGE", "MIN", "MAX", "COUNT", "COUNTA",
    "IF", "ROUND", "ABS", "SQRT", "MEDIAN", "PRODUCT",
    "SUMIF", "COUNTIF", "STDEV", "POWER",
}

_RU_FUNC_MAP = {
    "СУММ": "SUM",
    "СРЗНАЧ": "AVERAGE",
    "МИН": "MIN",
    "МАКС": "MAX",
    "СЧЁТ": "COUNT",
    "СЧЕТ": "COUNT",
    "ЕСЛИ": "IF",
    "ОКРУГЛ": "ROUND",
}

_DANGEROUS_FORMULA_RE = re.compile(
    r"\b(?:CMD|EXEC|SHELL|SYSTEM|CALL|REGISTER|WEBSERVICE|HYPERLINK|IMPORTXML|IMPORTHTML|IMPORTRANGE|FILTERXML)\b",
    re.IGNORECASE,
)


def _xml_escape(text: Any) -> str:
    if text is None:
        return ""
    return saxutils.escape(str(text), {'"': "&quot;", "'": "&apos;"})


def _col_letter(idx_1based: int) -> str:
    result = ""
    n = idx_1based
    while n > 0:
        n, rem = divmod(n - 1, 26)
        result = chr(65 + rem) + result
    return result


def validate_safe_formula(raw_formula: str) -> str:
    """Проверяет формулу на безопасность (белый список функций, без внешних вызовов/DDE)."""
    expr = str(raw_formula or "").strip()
    if expr.startswith("="):
        expr = expr[1:].strip()
    if not expr:
        raise ValueError("Пустая формула.")
    if _DANGEROUS_FORMULA_RE.search(expr) or "|" in expr or "!" in expr:
        raise ValueError(f"Формула заблокирована политикой безопасности: '={expr}'")

    for ru_name, en_name in _RU_FUNC_MAP.items():
        expr = re.sub(rf"\b{ru_name}\b", en_name, expr, flags=re.IGNORECASE)

    # Все идентификаторы вида FUNC( должны быть в белом списке
    for fn_match in re.finditer(r"([A-Za-z_][A-Za-z0-9_]*)\s*\(", expr):
        fn_name = fn_match.group(1).upper()
        if fn_name not in SAFE_EXCEL_FUNCTIONS:
            raise ValueError(f"Неразрешённая функция в формуле: {fn_name}")

    # Разрешаем только ссылки на ячейки, числа, строки в двойных кавычках, операторы и допустимые разделители
    stripped = re.sub(r'"[^"]*"', "", expr)
    if not re.fullmatch(r"[A-Za-z0-9_:+\-*/(),.<>=!\s]+", stripped):
        raise ValueError(f"Недопустимые символы в формуле: '={expr}'")
    return expr


def sanitize_cell_text(value: str) -> str:
    """Предотвращает Excel Formula/CSV Injection в обычных текстовых ячейках."""
    s = str(value)
    if s and s[0] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + s
    return s


class SpreadsheetAgent(SubAgent):
    """Sub-Agent для создания и анализа Excel-таблиц (.xlsx)."""

    name: str = "spreadsheet"
    description: str = "Специализированный sub-agent создания и чтения Excel-таблиц (.xlsx) с формулами и диаграммами."
    capabilities: List[str] = ["spreadsheet", "xlsx", "excel", "table", "chart", "data"]

    def __init__(self, output_dir: Optional[Union[str, Path]] = None, enabled: bool = True):
        super().__init__(
            name=self.name,
            description=self.description,
            capabilities=self.capabilities,
            enabled=enabled,
        )
        self.output_dir = Path(output_dir) if output_dir else DEFAULT_OUTPUT_DIR

    @staticmethod
    def parse_task(task: str, metadata: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        meta = dict(metadata or {})
        title = str(meta.get("title") or task or "Таблица").strip()
        sheet_name = re.sub(r"[\\/*?:\[\]]+", "_", str(meta.get("sheet_name") or "Данные"))[:31] or "Данные"

        headers = meta.get("headers")
        rows = meta.get("rows")
        chart = meta.get("chart")

        if isinstance(headers, list) and isinstance(rows, list):
            return {
                "title": title,
                "sheet_name": sheet_name,
                "headers": [str(h) for h in headers],
                "rows": rows,
                "chart": chart,
            }

        # Пробуем разобрать многострочный текст (CSV/';'/'|')
        lines = [ln.strip() for ln in str(task or "").splitlines() if ln.strip()]
        parsed_rows: List[List[Any]] = []
        for ln in lines:
            if "|" in ln:
                cells = [c.strip() for c in ln.strip("|").split("|")]
                if cells and all(re.fullmatch(r"[-:\s]+", c) for c in cells):
                    continue
                parsed_rows.append(cells)
            elif ";" in ln:
                parsed_rows.append([c.strip() for c in ln.split(";")])

        if len(parsed_rows) >= 2:
            headers_out = [str(c) for c in parsed_rows[0]]
            body_rows = []
            for r in parsed_rows[1:]:
                conv = []
                for cell in r:
                    if isinstance(cell, str) and re.fullmatch(r"-?\d+(?:\.\d+)?", cell):
                        conv.append(float(cell) if "." in cell else int(cell))
                    else:
                        conv.append(cell)
                body_rows.append(conv)
            return {
                "title": title,
                "sheet_name": sheet_name,
                "headers": headers_out,
                "rows": body_rows,
                "chart": chart,
            }

        # По умолчанию создаём осмысленную шаблонную таблицу по теме запроса
        headers_out = ["Позиция", "Категория", "Количество", "Сумма", "Итого"]
        body_rows = [
            [title[:40], "Основное", 1, 1000, "=C2*D2"],
            ["Доп. позиция", "Опция", 2, 500, "=C3*D3"],
            ["Итого", "", "=SUM(C2:C3)", "", "=SUM(E2:E3)"],
        ]
        want_chart = chart or ({"type": "bar", "title": title[:40]} if re.search(r"диаграмм|график|chart", str(task).lower()) else None)
        return {
            "title": title,
            "sheet_name": sheet_name,
            "headers": headers_out,
            "rows": body_rows,
            "chart": want_chart,
        }

    def build_workbook_bytes(
        self,
        headers: List[str],
        rows: List[List[Any]],
        sheet_name: str = "Данные",
        chart: Optional[Dict[str, Any]] = None,
    ) -> bytes:
        """Генерирует валидный бинарный .xlsx архив OpenXML (таблица + опциональная диаграмма)."""
        max_cols = max([len(headers)] + [len(r) for r in rows] + [1])
        col_widths = [max(12, len(str(headers[c])) + 4 if c < len(headers) else 12) for c in range(max_cols)]
        for r in rows:
            for c, val in enumerate(r):
                col_widths[c] = min(48, max(col_widths[c], len(str(val)) + 3))

        cols_xml = "\n".join(
            f'<col min="{i + 1}" max="{i + 1}" width="{col_widths[i]}" customWidth="1"/>'
            for i in range(max_cols)
        )

        # Row 1: Заголовки (style s="1")
        row_xml_list: List[str] = []
        hdr_cells = []
        for c_idx, h in enumerate(headers, start=1):
            ref = f"{_col_letter(c_idx)}1"
            hdr_cells.append(f'<c r="{ref}" s="1" t="inlineStr"><is><t>{_xml_escape(h)}</t></is></c>')
        row_xml_list.append(f'<row r="1">{"".join(hdr_cells)}</row>')

        # Data rows (style s="2" для ячеек, или формулы)
        for r_idx, row in enumerate(rows, start=2):
            cells_xml = []
            for c_idx, val in enumerate(row, start=1):
                ref = f"{_col_letter(c_idx)}{r_idx}"
                if isinstance(val, bool):
                    cells_xml.append(f'<c r="{ref}" s="2" t="b"><v>{1 if val else 0}</v></c>')
                elif isinstance(val, (int, float)):
                    cells_xml.append(f'<c r="{ref}" s="2"><v>{val}</v></c>')
                elif isinstance(val, str) and val.strip().startswith("="):
                    safe_expr = validate_safe_formula(val)
                    cells_xml.append(f'<c r="{ref}" s="2"><f>{_xml_escape(safe_expr)}</f></c>')
                else:
                    safe_text = sanitize_cell_text("" if val is None else str(val))
                    cells_xml.append(f'<c r="{ref}" s="2" t="inlineStr"><is><t>{_xml_escape(safe_text)}</t></is></c>')
            row_xml_list.append(f'<row r="{r_idx}">{"".join(cells_xml)}</row>')

        has_chart = isinstance(chart, dict) and len(rows) >= 1 and len(headers) >= 2
        drawing_tag = '<drawing r:id="rId1"/>' if has_chart else ""

        sheet1_xml = f"""<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"
 xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">
  <cols>{cols_xml}</cols>
  <sheetData>
    {"".join(row_xml_list)}
  </sheetData>
  {drawing_tag}
</worksheet>"""

        styles_xml = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<styleSheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">
  <fonts count="2">
    <font><sz val="11"/><name val="Calibri"/></font>
    <font><b/><sz val="11"/><color rgb="FFFFFFFF"/><name val="Calibri"/></font>
  </fonts>
  <fills count="3">
    <fill><patternFill patternType="none"/></fill>
    <fill><patternFill patternType="gray125"/></fill>
    <fill><patternFill patternType="solid"><fgColor rgb="FF1F4E78"/></patternFill></fill>
  </fills>
  <borders count="2">
    <border/>
    <border><left style="thin"/><right style="thin"/><top style="thin"/><bottom style="thin"/></border>
  </borders>
  <cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>
  <cellXfs count="3">
    <xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0"/>
    <xf numFmtId="0" fontId="1" fillId="2" borderId="1" xfId="0" applyFont="1" applyFill="1" applyBorder="1"/>
    <xf numFmtId="0" fontId="0" fillId="0" borderId="1" xfId="0" applyBorder="1"/>
  </cellXfs>
</styleSheet>"""

        workbook_xml = f"""<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"
 xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">
  <sheets>
    <sheet name="{_xml_escape(sheet_name)}" sheetId="1" r:id="rId1"/>
  </sheets>
</workbook>"""

        wb_rels = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
  <Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/>
  <Relationship Id="rId2" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/>
</Relationships>"""

        root_rels = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
  <Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/>
</Relationships>"""

        chart_types_extra = ""
        if has_chart:
            chart_types_extra = (
                '<Override PartName="/xl/drawings/drawing1.xml" ContentType="application/vnd.openxmlformats-officedocument.drawing+xml"/>'
                '<Override PartName="/xl/charts/chart1.xml" ContentType="application/vnd.openxmlformats-officedocument.drawingml.chart+xml"/>'
            )

        content_types = f"""<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
  <Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>
  <Default Extension="xml" ContentType="application/xml"/>
  <Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>
  <Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>
  <Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/>
  {chart_types_extra}
</Types>"""

        import io
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            zf.writestr("[Content_Types].xml", content_types)
            zf.writestr("_rels/.rels", root_rels)
            zf.writestr("xl/workbook.xml", workbook_xml)
            zf.writestr("xl/_rels/workbook.xml.rels", wb_rels)
            zf.writestr("xl/styles.xml", styles_xml)
            zf.writestr("xl/worksheets/sheet1.xml", sheet1_xml)

            if has_chart:
                sheet_rels = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
  <Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/drawing" Target="../drawings/drawing1.xml"/>
</Relationships>"""
                drawing_xml = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<xdr:wsDr xmlns:xdr="http://schemas.openxmlformats.org/drawingml/2006/spreadsheetDrawing"
 xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main"
 xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">
  <xdr:twoCellAnchor>
    <xdr:from><xdr:col>0</xdr:col><xdr:colOff>0</xdr:colOff><xdr:row>6</xdr:row><xdr:rowOff>0</xdr:rowOff></xdr:from>
    <xdr:to><xdr:col>7</xdr:col><xdr:colOff>0</xdr:colOff><xdr:row>20</xdr:row><xdr:rowOff>0</xdr:rowOff></xdr:to>
    <xdr:graphicFrame macro="">
      <xdr:nvGraphicFramePr><xdr:cNvPr id="2" name="Chart 1"/><xdr:cNvGraphicFramePr/></xdr:nvGraphicFramePr>
      <a:graphic><a:graphicData uri="http://schemas.openxmlformats.org/drawingml/2006/chart">
        <c:chart xmlns:c="http://schemas.openxmlformats.org/drawingml/2006/chart" r:id="rId1"/>
      </a:graphicData></a:graphic>
    </xdr:graphicFrame>
    <xdr:clientData/>
  </xdr:twoCellAnchor>
</xdr:wsDr>"""
                drawing_rels = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
  <Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/chart" Target="../charts/chart1.xml"/>
</Relationships>"""
                last_row = len(rows) + 1
                val_col = _col_letter(len(headers))
                c_title = _xml_escape(chart.get("title") or "Диаграмма")
                c_type = str(chart.get("type") or "bar").lower()
                plot_tag = "c:lineChart" if c_type == "line" else ("c:pieChart" if c_type == "pie" else "c:barChart")
                bar_dir = '<c:barDir val="col"/>' if plot_tag == "c:barChart" else ""
                chart_xml = f"""<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<c:chartSpace xmlns:c="http://schemas.openxmlformats.org/drawingml/2006/chart"
 xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main">
  <c:chart>
    <c:title><c:tx><c:rich><a:bodyPr/><a:lstStyle/><a:p><a:r><a:t>{c_title}</a:t></a:r></a:p></c:rich></c:tx></c:title>
    <c:plotArea>
      <{plot_tag}>
        {bar_dir}
        <c:ser>
          <c:idx val="0"/><c:order val="0"/>
          <c:cat><c:strRef><c:f>'{_xml_escape(sheet_name)}'!$A$2:$A${last_row}</c:f></c:strRef></c:cat>
          <c:val><c:numRef><c:f>'{_xml_escape(sheet_name)}'!${val_col}$2:${val_col}${last_row}</c:f></c:numRef></c:val>
        </c:ser>
      </{plot_tag}>
    </c:plotArea>
  </c:chart>
</c:chartSpace>"""
                zf.writestr("xl/worksheets/_rels/sheet1.xml.rels", sheet_rels)
                zf.writestr("xl/drawings/drawing1.xml", drawing_xml)
                zf.writestr("xl/drawings/_rels/drawing1.xml.rels", drawing_rels)
                zf.writestr("xl/charts/chart1.xml", chart_xml)

        return buf.getvalue()

    @staticmethod
    def read_workbook(file_path: Union[str, Path]) -> Dict[str, Any]:
        """Читает .xlsx файл (на чистой stdlib Python) и возвращает листы и матрицу значений/формул."""
        p = Path(file_path)
        if not p.is_file():
            raise FileNotFoundError(f"Файл таблицы не найден: {p}")

        ns = {"s": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
        with zipfile.ZipFile(p, "r") as zf:
            shared: List[str] = []
            if "xl/sharedStrings.xml" in zf.namelist():
                ss_root = ET.fromstring(zf.read("xl/sharedStrings.xml"))
                for si in ss_root.findall("s:si", ns):
                    shared.append("".join(t.text or "" for t in si.iter("{http://schemas.openxmlformats.org/spreadsheetml/2006/main}t")))

            sheets: Dict[str, List[List[str]]] = {}
            sheet_files = sorted(n for n in zf.namelist() if re.fullmatch(r"xl/worksheets/sheet\d+\.xml", n))
            for sname in sheet_files:
                root = ET.fromstring(zf.read(sname))
                rows_out: List[List[str]] = []
                for row_el in root.findall(".//s:sheetData/s:row", ns):
                    row_vals: List[str] = []
                    for c_el in row_el.findall("s:c", ns):
                        c_type = c_el.attrib.get("t", "")
                        f_el = c_el.find("s:f", ns)
                        v_el = c_el.find("s:v", ns)
                        if f_el is not None and f_el.text:
                            row_vals.append("=" + f_el.text)
                        elif c_type == "inlineStr":
                            t_el = c_el.find(".//s:t", ns)
                            row_vals.append(t_el.text if t_el is not None and t_el.text is not None else "")
                        elif c_type == "s" and v_el is not None and v_el.text is not None:
                            idx = int(v_el.text)
                            row_vals.append(shared[idx] if 0 <= idx < len(shared) else "")
                        elif v_el is not None and v_el.text is not None:
                            row_vals.append(v_el.text)
                        else:
                            row_vals.append("")
                    rows_out.append(row_vals)
                sheets[Path(sname).stem] = rows_out
        return {"path": str(p), "sheets": sheets}

    def run(self, context: AgentContext) -> AgentResult:
        if not self.validate_context(context):
            return AgentResult.fail(error="Некорректный контекст для SpreadsheetAgent.")
        if not self.enabled:
            return AgentResult.fail(error=f"Субагент '{self.name}' отключён.")

        meta = dict(context.metadata or {})
        action = str(meta.get("action") or "create").strip().lower()
        if action == "read":
            target = meta.get("file") or meta.get("path") or (context.files[0] if context.files else "")
            try:
                parsed_book = self.read_workbook(target)
                return AgentResult.ok(
                    message=f"Таблица '{Path(target).name}' прочитана ({len(parsed_book['sheets'])} лист.).",
                    data=parsed_book,
                )
            except Exception as exc:
                return AgentResult.fail(error=f"Ошибка чтения таблицы: {exc}")

        parsed = self.parse_task(str(context.task or ""), meta)
        try:
            xlsx_bytes = self.build_workbook_bytes(
                headers=parsed["headers"],
                rows=parsed["rows"],
                sheet_name=parsed["sheet_name"],
                chart=parsed.get("chart"),
            )
        except Exception as exc:
            return AgentResult.fail(error=f"Ошибка генерации таблицы: {exc}")

        self.output_dir.mkdir(parents=True, exist_ok=True)
        fname = str(meta.get("filename") or f"sheet_{uuid.uuid4().hex[:8]}.xlsx")
        if not fname.lower().endswith(".xlsx"):
            fname += ".xlsx"
        out_path = self.output_dir / Path(fname).name
        out_path.write_bytes(xlsx_bytes)

        art = Artifact(
            name=out_path.name,
            type=ArtifactType.FILE,
            path=str(out_path),
            metadata={"rows": len(parsed["rows"]), "cols": len(parsed["headers"]), "has_chart": bool(parsed.get("chart"))},
        )
        return AgentResult.ok(
            message=f"Excel-таблица создана: {out_path.name} (строк: {len(parsed['rows'])})",
            created_files=[str(out_path)],
            artifacts=[art],
            data={"file_path": str(out_path), "rows_count": len(parsed["rows"]), "has_chart": bool(parsed.get("chart"))},
        )
