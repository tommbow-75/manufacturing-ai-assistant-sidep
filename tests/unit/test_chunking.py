"""Spec for SOP chunking (D25): split by "## " section, re-split sections over 500
characters at paragraph / table-row / sentence boundaries with about 80 characters of
overlap, and start every chunk with "<document name> > <section>". The fixed-length
chunker (same length and overlap, blind to headings) is the baseline for ticket 12.

"Characters" are Python string characters: one Chinese character, one ASCII letter, one
space, one newline and one "|" each count 1. The expected values below are counted by
hand from the literal documents in this file.
"""

from pathlib import Path

import pytest

from rag.chunking import (
    MAX_CHARS,
    OVERLAP_CHARS,
    chunk_by_heading,
    chunk_fixed,
    load_sop,
    parse_sop,
)
from rag.sop_check import sop_files

SOP_DIR = Path(__file__).resolve().parents[2] / "data" / "sop"

FRONT = """---
doc_id: TST-001
title: 測試文件
process: drilling
related_failures: [TWF, OSF]
version: "1.0"
---

# TST-001 測試文件

> 草稿：這段引言不屬於任何章節。

"""

SMALL = FRONT + """## 目的

預防斷針。

## 權責

| 角色 | 負責事項 |
|---|---|
| 操作員 | 換針 |
"""

TABLE_HEADER = "| 現象 | 可能原因 | 處置方式 |"  # 20 characters
TABLE_SEPARATOR = "|---|---|---|"            # 13 characters


def row(i: int) -> str:
    """A table row of exactly 100 characters whose first cell names it: 現象01, 現象02, ..."""
    start = f"| 現象{i:02d} | "                # 9 characters
    end = " | 處置 |"                          # 7 characters
    return start + "因" * (100 - len(start) - len(end)) + end


def sentence(i: int) -> str:
    """A sentence of exactly 50 characters: 49 copies of one character and a full stop."""
    return chr(ord("甲") + i) * 49 + "。"


def test_the_limits_are_the_ones_of_d25():
    assert (MAX_CHARS, OVERLAP_CHARS) == (500, 80)


def test_parse_reads_the_metadata_from_the_front_matter():
    doc = parse_sop(SMALL)
    assert (doc.doc_id, doc.title, doc.process, doc.related_failures) == (
        "TST-001", "測試文件", "drilling", ("TWF", "OSF"))


def test_each_short_section_is_one_chunk_starting_with_document_and_section_name():
    chunks = chunk_by_heading(parse_sop(SMALL))
    assert [c.text for c in chunks] == [
        "TST-001 測試文件 > 目的\n預防斷針。",
        "TST-001 測試文件 > 權責\n| 角色 | 負責事項 |\n|---|---|\n| 操作員 | 換針 |",
    ]


def test_chunks_carry_the_metadata_needed_for_filtering_and_citation():
    first, second = chunk_by_heading(parse_sop(SMALL))
    assert (first.doc_id, first.section_path, first.sections, first.process, first.related_failures,
            first.seq, first.chunking) == (
        "TST-001", "TST-001 測試文件 > 目的", ("目的",), "drilling", ("TWF", "OSF"), 0, "heading")
    assert (second.section_path, second.seq) == ("TST-001 測試文件 > 權責", 1)


def test_text_before_the_first_section_is_not_indexed():
    assert all("草稿" not in c.text for c in chunk_by_heading(parse_sop(SMALL)))


def test_a_section_of_exactly_500_characters_is_not_split():
    body = sentence(0) * 10  # 10 x 50 = 500
    chunks = chunk_by_heading(parse_sop(FRONT + "## 目的\n\n" + body + "\n"))
    assert [c.body for c in chunks] == [body]


def test_a_long_paragraph_is_split_at_sentence_ends_with_whole_sentences_overlapping():
    # 12 sentences of 50 characters = 600 > 500. The first chunk takes 10 sentences (500).
    # Overlap: whole sentences from the end until at least 80 characters -> 2 sentences (100).
    sentences = [sentence(i) for i in range(12)]
    chunks = chunk_by_heading(parse_sop(FRONT + "## 目的\n\n" + "".join(sentences) + "\n"))
    assert [c.body for c in chunks] == [
        "".join(sentences[:10]),
        "".join(sentences[8:]),
    ]
    assert [c.text.split("\n")[0] for c in chunks] == ["TST-001 測試文件 > 目的"] * 2
    assert [c.seq for c in chunks] == [0, 1]


def test_a_long_table_is_split_between_rows_and_every_part_repeats_the_table_header():
    # Header + separator + 8 rows of 100 characters, one per line (101 with the newline).
    # Part 1: header (21) + separator (14) + rows 1-4 (404) = 439; row 5 would make 540.
    # Overlap: row 4 alone is 101 >= 80 characters. Part 2: header + rows 4-7 = 35 + 404.
    # Part 3: header + rows 7-8.
    rows = [row(i) for i in range(1, 9)]
    table = "\n".join([TABLE_HEADER, TABLE_SEPARATOR, *rows])
    chunks = chunk_by_heading(parse_sop(FRONT + "## 異常處理\n\n" + table + "\n"))
    head = TABLE_HEADER + "\n" + TABLE_SEPARATOR + "\n"
    assert [c.body for c in chunks] == [
        head + "\n".join(rows[0:4]),
        head + "\n".join(rows[3:7]),
        head + "\n".join(rows[6:8]),
    ]
    assert [len(c.body) for c in chunks] == [438, 438, 236]


def test_paragraphs_are_kept_whole_when_they_fit():
    # Two paragraphs of 300 characters: 300 + blank line + 300 > 500, so each paragraph
    # becomes its own part instead of being cut in the middle of a sentence.
    first = sentence(0) * 6   # 300
    second = sentence(1) * 6  # 300
    chunks = chunk_by_heading(parse_sop(FRONT + "## 目的\n\n" + first + "\n\n" + second + "\n"))
    assert [c.body for c in chunks] == [first, sentence(0) * 2 + "\n\n" + second]


def test_a_sentence_longer_than_the_limit_is_cut_hard():
    body = "甲" * 1200  # no full stop anywhere: the last resort is a hard cut every 500
    chunks = chunk_by_heading(parse_sop(FRONT + "## 目的\n\n" + body + "\n"))
    assert [len(c.body) for c in chunks] == [500, 500, 200]


def test_fixed_chunks_ignore_headings_and_slide_a_500_character_window_by_420():
    # Body from the first section on: "## 目的\n\n" (7) + 600 x 甲 + "\n\n" (2)
    # + "## 異常處理\n\n" (9) + 300 x 乙 = 918 characters.
    text = FRONT + "## 目的\n\n" + "甲" * 600 + "\n\n## 異常處理\n\n" + "乙" * 300 + "\n"
    body = "## 目的\n\n" + "甲" * 600 + "\n\n## 異常處理\n\n" + "乙" * 300
    chunks = chunk_fixed(parse_sop(text))
    assert [c.body for c in chunks] == [body[0:500], body[420:918]]
    assert [c.text for c in chunks] == ["TST-001 測試文件\n" + body[0:500], "TST-001 測試文件\n" + body[420:918]]
    assert [c.sections for c in chunks] == [("目的",), ("目的", "異常處理")]
    assert [c.section_path for c in chunks] == ["TST-001 測試文件 > 目的", "TST-001 測試文件 > 目的、異常處理"]
    assert [(c.chunking, c.seq) for c in chunks] == [("fixed", 0), ("fixed", 1)]


def test_fixed_chunks_of_a_short_document_are_one_chunk():
    chunks = chunk_fixed(parse_sop(SMALL))
    assert [c.body for c in chunks] == [
        "## 目的\n\n預防斷針。\n\n## 權責\n\n| 角色 | 負責事項 |\n|---|---|\n| 操作員 | 換針 |"]


def test_crlf_and_bom_files_chunk_like_unix_files():
    windows = "﻿" + SMALL.replace("\n", "\r\n")
    assert [c.text for c in chunk_by_heading(parse_sop(windows))] == [
        c.text for c in chunk_by_heading(parse_sop(SMALL))]


def test_a_document_that_fails_the_format_check_is_refused():
    with pytest.raises(ValueError, match="TST-001.md: YAML 欄位 process: 缺少此欄位"):
        parse_sop(SMALL.replace("process: drilling\n", ""), filename="TST-001.md")


@pytest.mark.parametrize("path", sop_files(SOP_DIR), ids=lambda p: p.name)
def test_every_real_sop_chunks_within_the_limit_and_covers_all_seven_sections(path):
    for chunker in (chunk_by_heading, chunk_fixed):
        chunks = chunker(load_sop(path))
        assert all(len(c.body) <= MAX_CHARS for c in chunks)
        assert [c.seq for c in chunks] == list(range(len(chunks)))
    heading = chunk_by_heading(load_sop(path))
    covered = {c.sections[0] for c in heading}
    assert covered == {"目的", "適用範圍", "權責", "名詞定義", "作業步驟", "異常處理", "紀錄與參考文件"}
    assert all(c.text.startswith(c.section_path + "\n") for c in heading)
