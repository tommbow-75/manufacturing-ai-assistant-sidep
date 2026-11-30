"""SOP format checker (D26): is a Markdown SOP ready to be chunked and filtered?

    check_sop(text, filename=None) -> ["DRL-001.md: YAML 欄位 process: 缺少此欄位", ...]
    check_file(path)               -> the same, for a file on disk
    python -m rag.sop_check data/sop   # every SOP in the folder; exit code 0 = all pass
"""

from __future__ import annotations

import argparse
import re
import sys
from collections.abc import Sequence
from pathlib import Path

import yaml

FRONT_MATTER_FENCE = "---"
REQUIRED_FIELDS = ("doc_id", "title", "process", "related_failures", "version")
# Optional: status marks a draft that still waits for the owner's review; author says who wrote it.
OPTIONAL_FIELDS = ("status", "author")
STATUSES = ("draft", "reviewed")
# Controlled vocabulary for the process filter of search_sop (D33). drilling = 鑽孔,
# equipment = 設備保養, quality = 品質管理; routing = 成型, plating = 電鍍 and
# inspection = 檢查（AOI） are reserved for the optional SOPs of ticket 22 (D27).
PROCESSES = ("drilling", "equipment", "quality", "routing", "plating", "inspection")
# The five AI4I failure modes, plus GENERAL for content that applies to every failure.
FAILURE_CODES = ("TWF", "HDF", "PWF", "OSF", "RNF", "GENERAL")
# The 7 body sections, as "## <name>" headings, in this order (docs/sop-format.md).
SECTIONS = ("目的", "適用範圍", "權責", "名詞定義", "作業步驟", "異常處理", "紀錄與參考文件")
ABNORMAL_SECTION = "異常處理"
TABLE_HEADER = ("現象", "可能原因", "處置方式")

_DOC_ID = re.compile(r"^[A-Z]{2,4}-[0-9]{3}$")
_VERSION = re.compile(r"^[0-9]+\.[0-9]+$")
_SECTION_HEADING = re.compile(r"^## +(.+?)\s*$")  # "## x" only; "### x" is a subsection
_TABLE_SEPARATOR = re.compile(r"^\|?\s*:?-+:?\s*(\|\s*:?-+:?\s*)*\|?$")
_CELL_SPLIT = re.compile(r"(?<!\\)\|")  # a pipe written as \| inside a cell is not a border


def check_sop(text: str, filename: str | None = None) -> list[str]:
    """Every format error of one SOP, as "<document>: <where>: <what>"; [] means it passes."""
    doc = filename or "<文字>"
    errors: list[str] = []
    meta, body, problem = _split_front_matter(text)
    if problem:
        errors.append(f"{doc}: YAML 開頭: {problem}")
    else:
        errors += [f"{doc}: YAML 欄位 {name}: {what}" for name, what in _field_errors(meta, filename)]
    order, sections = _sections(body)
    errors += [f"{doc}: {where}: {what}" for where, what in _section_errors(order)]
    if ABNORMAL_SECTION in sections:
        errors += [f"{doc}: 章節「{ABNORMAL_SECTION}」: {what}"
                   for what in _table_errors(sections[ABNORMAL_SECTION])]
    return errors


def parse_front_matter(text: str, filename: str | None = None) -> tuple[dict, str, list[str]]:
    """(metadata, body, errors) where errors are the front-matter errors of check_sop only
    (the section rules are not checked). The chunker (ticket 11) reads documents with this."""
    doc = filename or "<文字>"
    meta, body, problem = _split_front_matter(text)
    if problem:
        return meta, body, [f"{doc}: YAML 開頭: {problem}"]
    return meta, body, [f"{doc}: YAML 欄位 {name}: {what}" for name, what in _field_errors(meta, filename)]


def _split_front_matter(text: str) -> tuple[dict, str, str | None]:
    """(metadata, body, problem): problem is None when the front matter parsed into a mapping.

    When there is a problem the metadata is empty and the body is still returned, so the
    section checks run anyway and every error is reported in one pass.
    """
    text = text.removeprefix("\ufeff").replace("\r\n", "\n")  # files saved on Windows
    lines = text.split("\n")
    if lines[0].strip() != FRONT_MATTER_FENCE:
        return {}, text, "找不到（檔案第一行必須是 ---）"
    end = next((i for i in range(1, len(lines)) if lines[i].strip() == FRONT_MATTER_FENCE), None)
    if end is None:
        return {}, text, "沒有結束的 --- 行"
    body = "\n".join(lines[end + 1:])
    try:
        meta = yaml.safe_load("\n".join(lines[1:end]))
    except yaml.YAMLError as exc:
        mark = getattr(exc, "problem_mark", None)
        where = f"第 {mark.line + 2} 行附近：" if mark else ""  # +2: the YAML starts on line 2
        return {}, body, f"無法解析（{where}{getattr(exc, 'problem', None) or exc}）"
    if not isinstance(meta, dict):
        return {}, body, "必須是「欄位: 值」的對應表"
    return meta, body, None


def _is_text(value: object) -> bool:
    return isinstance(value, str) and value.strip() != ""


def _describe(value: object) -> str:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return repr(value)
    return f"數字 {value}"


def _field_errors(meta: dict, filename: str | None) -> list[tuple[str, str]]:
    """(field, problem) for every missing, unknown or malformed field, in a fixed order."""
    errors = [(name, "缺少此欄位") for name in REQUIRED_FIELDS if name not in meta]
    allowed = REQUIRED_FIELDS + OPTIONAL_FIELDS
    errors += [(str(name), f"未定義的欄位（允許：{'、'.join(allowed)}）") for name in meta if name not in allowed]

    doc_id = meta.get("doc_id")
    if "doc_id" in meta:
        if not (isinstance(doc_id, str) and _DOC_ID.match(doc_id)):
            errors.append(("doc_id", f"格式應為「2～4 個大寫英文字母-3 位數字」（例如 DRL-001），實際為 {_describe(doc_id)}"))
        elif filename is not None and doc_id != Path(filename).stem:
            errors.append(("doc_id", f"'{doc_id}' 與檔名 {filename} 不一致"))

    if "title" in meta and not _is_text(meta["title"]):
        errors.append(("title", "必須是非空白的文字"))

    if "process" in meta and meta["process"] not in PROCESSES:
        errors.append(("process", f"不允許的值 {_describe(meta['process'])}（允許：{'、'.join(PROCESSES)}）"))

    if "related_failures" in meta:
        errors += [("related_failures", what) for what in _related_failure_errors(meta["related_failures"])]

    if "version" in meta:
        version = meta["version"]
        if not isinstance(version, str):
            # YAML reads 1.0 as a float, and 1.10 would silently become 1.1
            errors.append(("version", f"必須加引號寫成文字（例如 \"1.0\"），實際為 {_describe(version)}"))
        elif not _VERSION.match(version):
            errors.append(("version", f"格式應為「主版本.次版本」（例如 \"1.0\"），實際為 {_describe(version)}"))

    if "status" in meta and meta["status"] not in STATUSES:
        errors.append(("status", f"不允許的值 {_describe(meta['status'])}（允許：{'、'.join(STATUSES)}）"))

    if "author" in meta and not _is_text(meta["author"]):
        errors.append(("author", "必須是非空白的文字"))
    return errors


def _related_failure_errors(value: object) -> list[str]:
    if not isinstance(value, list):
        return [f"必須是清單（例如 [TWF, OSF]），實際為 {_describe(value)}"]
    if not value:
        return ["至少要有一個值"]
    errors = [f"不允許的值 {_describe(code)}（允許：{'、'.join(FAILURE_CODES)}）"
              for code in value if code not in FAILURE_CODES]
    duplicates: list[object] = []
    for code in value:
        if value.count(code) > 1 and code not in duplicates:
            duplicates.append(code)
    errors += [f"重複的值 {_describe(code)}" for code in duplicates]
    return errors


def _sections(body: str) -> tuple[list[str], dict[str, list[str]]]:
    """(every "## " heading in file order, section name -> its lines up to the next heading).

    A duplicated section keeps the lines of its first occurrence (the duplicate is an error anyway).
    """
    order: list[str] = []
    content: dict[str, list[str]] = {}
    current: list[str] = []
    for line in body.split("\n"):
        match = _SECTION_HEADING.match(line)
        if match:
            name = match.group(1)
            order.append(name)
            current = [] if name in content else content.setdefault(name, [])
        else:
            current.append(line)
    return order, content


def _section_errors(found: list[str]) -> list[tuple[str, str]]:
    errors = [(f"章節「{name}」", "未定義的章節（其他內容請放進既有章節的 ### 小節）")
              for name in dict.fromkeys(found) if name not in SECTIONS]
    errors += [(f"章節「{name}」", "缺少此章節") for name in SECTIONS if name not in found]
    errors += [(f"章節「{name}」", f"重複出現 {found.count(name)} 次")
               for name in SECTIONS if found.count(name) > 1]
    actual = [name for name in dict.fromkeys(found) if name in SECTIONS]
    if actual != [name for name in SECTIONS if name in actual]:
        errors.append(("章節順序", f"應為 {' → '.join(SECTIONS)}，實際為 {' → '.join(actual)}"))
    return errors


def _cells(line: str) -> list[str]:
    inner = line.strip()
    inner = inner[1:] if inner.startswith("|") else inner
    inner = inner[:-1] if inner.endswith("|") and not inner.endswith("\\|") else inner
    return [cell.strip() for cell in _CELL_SPLIT.split(inner)]


def _tables(lines: list[str]) -> list[tuple[list[str], list[list[str]]]]:
    """Every Markdown table in the lines: (header cells, data rows)."""
    tables = []
    i = 0
    while i < len(lines):
        if lines[i].strip().startswith("|") and i + 1 < len(lines) and _TABLE_SEPARATOR.match(lines[i + 1].strip()):
            rows, j = [], i + 2
            while j < len(lines) and lines[j].strip().startswith("|"):
                rows.append(_cells(lines[j]))
                j += 1
            tables.append((_cells(lines[i]), rows))
            i = j
        else:
            i += 1
    return tables


def _table_errors(lines: list[str]) -> list[str]:
    tables = _tables(lines)
    if not tables:
        return [f"沒有表格（必須是「{'｜'.join(TABLE_HEADER)}」的表格）"]
    errors = []
    for number, (header, rows) in enumerate(tables, start=1):
        label = f"第 {number} 個表格" if len(tables) > 1 else "表格"
        if tuple(header) != TABLE_HEADER:
            errors.append(f"{'' if label == '表格' else label + '的'}表頭應為「{'｜'.join(TABLE_HEADER)}」，"
                          f"實際為「{'｜'.join(header)}」")
            continue
        if not rows:
            errors.append(f"{label}沒有資料列")
        for row_number, row in enumerate(rows, start=1):
            if len(row) != len(TABLE_HEADER):
                errors.append(f"{label}第 {row_number} 列有 {len(row)} 欄，應為 {len(TABLE_HEADER)} 欄")
                continue
            errors += [f"{label}第 {row_number} 列的「{column}」是空的"
                       for column, cell in zip(TABLE_HEADER, row) if not cell]
    return errors


def check_file(path: str | Path) -> list[str]:
    path = Path(path)
    return check_sop(path.read_text(encoding="utf-8"), filename=path.name)


def sop_files(path: str | Path) -> list[Path]:
    """The SOPs in a folder: *.md, sorted, without files starting with "_" (the template)."""
    path = Path(path)
    if path.is_file():
        return [path]
    return sorted(p for p in path.glob("*.md") if not p.name.startswith("_"))


def _summary_line(path: Path) -> str:
    """ "TST-001.md  <title>", plus a draft marker while status is draft."""
    meta, _, problem = _split_front_matter(path.read_text(encoding="utf-8"))
    title = "" if problem else f"  {meta.get('title', '')}"
    draft = "（草稿，待擁有者審閱）" if not problem and meta.get("status") == "draft" else ""
    return f"{path.name}{title}{draft}"


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m rag.sop_check",
        description="Check SOP Markdown files against the template (D26). Exit code 0 = all pass.")
    parser.add_argument("paths", nargs="*", default=["data/sop"],
                        help="SOP folders or files (default: data/sop)")
    args = parser.parse_args(argv)

    files: list[Path] = []
    skipped: list[Path] = []
    for raw in args.paths:
        path = Path(raw)
        if not path.exists():
            print(f"找不到路徑：{raw}", file=sys.stderr)
            return 2
        files += sop_files(path)
        if path.is_dir():
            skipped += sorted(p for p in path.glob("_*.md"))

    print(f"SOP 格式檢查：{'、'.join(args.paths)}（{len(files)} 份）")
    failed = 0
    for path in files:
        errors = check_file(path)
        if errors:
            failed += 1
            print(f"  不合格  {path.name}")
            prefix = f"{path.name}: "
            for error in errors:
                print(f"          - {error.removeprefix(prefix)}")
        else:
            print(f"  合格    {_summary_line(path)}")
    for path in skipped:
        print(f"  略過    {path.name}（以 _ 開頭的檔案不是 SOP，例如範本）")

    if not files:
        print("結果：沒有找到 SOP 文件（*.md）")
        return 1
    if failed:
        print(f"結果：{len(files)} 份中 {len(files) - failed} 份合格、{failed} 份不合格")
        return 1
    print(f"結果：{len(files)} 份全部合格")
    return 0


if __name__ == "__main__":
    sys.exit(main())
