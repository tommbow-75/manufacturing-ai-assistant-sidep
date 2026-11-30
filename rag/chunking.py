"""SOP chunking (D25): one SOP -> a list of chunks ready to embed.

    chunk_by_heading(doc)  the main method: one chunk per "## " section; a section over
                           MAX_CHARS is re-split, with about OVERLAP_CHARS of overlap
    chunk_fixed(doc)       the baseline for ticket 12: a MAX_CHARS window sliding by
                           MAX_CHARS - OVERLAP_CHARS, blind to headings
    CHUNKERS               {"heading": chunk_by_heading, "fixed": chunk_fixed}

Length is counted in Python string characters ("字"): a Chinese character, an ASCII letter,
a space, a newline and a Markdown "|" each count 1. The limit applies to the chunk body;
the "<document name> > <section>" line in front of it is not counted.

How a long section is re-split (heading method), coarsest boundary first:
1. blocks: paragraphs separated by blank lines (a table or a numbered list is one block).
   Blocks are packed whole while they fit, so a cut falls between paragraphs if it can.
2. a block that does not fit even on its own is packed by its lines; a table row is never
   cut, and every later part of a table repeats the table header so its columns stay known.
3. a line that is not a table row is packed by sentences (。！？；).
4. a single sentence over MAX_CHARS (none in data/sop) is cut every MAX_CHARS characters.
The overlap is made of whole sentences / rows taken from the end of the previous part
until they reach OVERLAP_CHARS, so it is "about 80": one table row is usually 100-150.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from rag.sop_check import parse_front_matter

MAX_CHARS = 500
OVERLAP_CHARS = 80

_SECTION_HEADING = re.compile(r"^## +(.+?)\s*$")  # same rule as rag.sop_check
_SENTENCE_END = re.compile(r"(?<=[。！？；])")
_TABLE_SEPARATOR = re.compile(r"^\|?\s*:?-+:?\s*(\|\s*:?-+:?\s*)*\|?$")


@dataclass(frozen=True)
class SopDoc:
    doc_id: str
    title: str
    process: str
    related_failures: tuple[str, ...]
    body: str  # everything after the front matter, "\n" line ends

    @property
    def name(self) -> str:
        """The document name used in chunk prefixes and citations: "DRL-001 鑽孔作業..."."""
        return f"{self.doc_id} {self.title}"


@dataclass(frozen=True)
class Chunk:
    doc_id: str
    title: str
    section_path: str               # "DRL-001 鑽孔作業與鑽針壽命管理 > 異常處理"
    sections: tuple[str, ...]       # sections the chunk covers (fixed chunks may span two)
    process: str
    related_failures: tuple[str, ...]
    seq: int                        # 0, 1, 2, ... within the document
    chunking: str                   # "heading" or "fixed"
    body: str                       # the SOP text of the chunk
    text: str                       # what is embedded and returned: prefix line + body


def parse_sop(text: str, filename: str | None = None) -> SopDoc:
    """Read one SOP. Raises ValueError listing the front-matter errors of rag.sop_check."""
    meta, body, errors = parse_front_matter(text, filename)
    if errors:
        raise ValueError("\n".join(errors))
    return SopDoc(
        doc_id=meta["doc_id"], title=str(meta["title"]).strip(), process=meta["process"],
        related_failures=tuple(meta["related_failures"]), body=body,
    )


def load_sop(path: str | Path) -> SopDoc:
    path = Path(path)
    return parse_sop(path.read_text(encoding="utf-8"), filename=path.name)


def _sections(body: str) -> tuple[list[tuple[str, str]], str, list[int]]:
    """([(section name, section text)], body from the first "## " line on, the offset of
    each section heading in that body). Text before the first "## " (the "# " title and
    the draft note) belongs to no section and is not indexed."""
    lines = body.split("\n")
    first = next((i for i, line in enumerate(lines) if _SECTION_HEADING.match(line)), None)
    if first is None:
        return [], "", []
    content = "\n".join(lines[first:]).strip()
    sections: list[tuple[str, list[str]]] = []
    starts: list[int] = []
    offset = 0
    for line in content.split("\n"):
        match = _SECTION_HEADING.match(line)
        if match:
            sections.append((match.group(1), []))
            starts.append(offset)
        else:
            sections[-1][1].append(line)
        offset += len(line) + 1
    return [(name, "\n".join(text).strip()) for name, text in sections], content, starts


# --- heading chunking ---------------------------------------------------------------

@dataclass(frozen=True)
class _Atom:
    text: str                  # includes its trailing newline(s), so "".join(atoms) is the text
    table_header: str | None   # for a table data row: the header + separator lines to repeat


def _blocks(section: str) -> list[list[_Atom]]:
    """Paragraph blocks of a section, each a list of the smallest units the cuts respect."""
    blocks: list[list[_Atom]] = []
    current: list[_Atom] = []
    header: str | None = None
    lines = section.split("\n")
    for i, line in enumerate(lines):
        end = "\n" if i < len(lines) - 1 else ""
        if not line.strip():
            if current:  # a blank line closes the block; keep it on the block's last atom
                last = current[-1]
                current[-1] = _Atom(last.text + end, last.table_header)
                blocks.append(current)
                current = []
            header = None
            continue
        is_row = line.lstrip().startswith("|")
        if is_row:
            next_line = lines[i + 1].strip() if i + 1 < len(lines) else ""
            if header is None and _TABLE_SEPARATOR.match(next_line):
                header = line + "\n" + next_line + "\n"
                current.append(_Atom(line + end, None))  # the header row itself
            elif _TABLE_SEPARATOR.match(line.strip()):
                current.append(_Atom(line + end, None))
            else:
                current.append(_Atom(line + end, header))
        else:
            header = None
            sentences = [s for s in _SENTENCE_END.split(line) if s]
            sentences[-1] += end
            current += [_Atom(s, None) for s in sentences]
    if current:
        blocks.append(current)
    return blocks


def _render(atoms: list[_Atom]) -> str:
    """A part's text: the atoms, with the table header first when the part starts mid-table."""
    if not atoms:
        return ""
    prefix = atoms[0].table_header or ""
    return (prefix + "".join(a.text for a in atoms)).strip()


def _fits(atoms: list[_Atom]) -> bool:
    return len(_render(atoms)) <= MAX_CHARS


def _overlap(atoms: list[_Atom]) -> list[_Atom]:
    """Whole atoms from the end until they reach OVERLAP_CHARS; never the whole part."""
    taken: list[_Atom] = []
    size = 0
    for atom in reversed(atoms[1:]):
        taken.insert(0, atom)
        size += len(atom.text)
        if size >= OVERLAP_CHARS:
            break
    return taken


def _hard_cut(atom: _Atom) -> list[_Atom]:
    text = atom.text
    return [_Atom(text[i:i + MAX_CHARS], None) for i in range(0, len(text), MAX_CHARS)]


def _split_section(section: str) -> list[str]:
    if len(section) <= MAX_CHARS:
        return [section]
    parts: list[list[_Atom]] = []
    current: list[_Atom] = []

    def close() -> list[_Atom]:
        parts.append(current)
        return _overlap(current)

    for block in _blocks(section):
        if _fits(current + block):
            current = current + block
            continue
        if current:
            overlap = close()
            if _fits(overlap + block):
                current = overlap + block
                continue
            if _fits(block):  # a whole paragraph matters more than the overlap
                current = list(block)
                continue
            current = overlap
        for atom in block:  # the block is longer than one part: pack it unit by unit
            pieces = [atom] if _fits([atom]) else _hard_cut(atom)
            for piece in pieces:
                if _fits(current + [piece]):
                    current = current + [piece]
                    continue
                overlap = close() if current else []
                current = overlap + [piece] if _fits(overlap + [piece]) else [piece]
    if current:
        parts.append(current)
    return [_render(part) for part in parts]


def chunk_by_heading(doc: SopDoc) -> list[Chunk]:
    sections, _, _ = _sections(doc.body)
    chunks: list[Chunk] = []
    for name, section in sections:
        path = f"{doc.name} > {name}"
        for body in _split_section(section):
            chunks.append(_chunk(doc, path, (name,), len(chunks), "heading", body, prefix=path))
    return chunks


# --- fixed-length chunking (baseline) -------------------------------------------------

def chunk_fixed(doc: SopDoc) -> list[Chunk]:
    """Windows of MAX_CHARS characters every MAX_CHARS - OVERLAP_CHARS, cut anywhere (even
    mid-sentence or mid-row). The prefix is the document name only: the method does not
    know sections. `sections` records, for the evaluation only, which sections it covers."""
    sections, content, starts = _sections(doc.body)
    names = [name for name, _ in sections]
    chunks: list[Chunk] = []
    start = 0
    while content:
        end = min(start + MAX_CHARS, len(content))
        covered = tuple(name for name, s, e in zip(names, starts, starts[1:] + [len(content)])
                        if s < end and e > start)
        path = f"{doc.name} > {'、'.join(covered)}"
        chunks.append(_chunk(doc, path, covered, len(chunks), "fixed", content[start:end], prefix=doc.name))
        if end == len(content):
            break
        start = end - OVERLAP_CHARS
    return chunks


def _chunk(doc: SopDoc, path: str, sections: tuple[str, ...], seq: int, method: str,
           body: str, *, prefix: str) -> Chunk:
    return Chunk(
        doc_id=doc.doc_id, title=doc.title, section_path=path, sections=sections,
        process=doc.process, related_failures=doc.related_failures, seq=seq,
        chunking=method, body=body, text=f"{prefix}\n{body}",
    )


CHUNKERS: dict[str, Callable[[SopDoc], list[Chunk]]] = {
    "heading": chunk_by_heading,
    "fixed": chunk_fixed,
}
