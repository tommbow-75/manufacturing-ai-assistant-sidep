"""Spec for the SOP format checker (D26): YAML front matter + 7 fixed sections + the
"現象｜可能原因｜處置方式" table in 異常處理.

Each deliberately broken sample in tests/fixtures/sop/ has exactly one defect, so its
expected error list is one literal line. The valid sample tests/fixtures/sop-ok/TST-001.md
is the smallest document that passes; the inline cases below edit it with str.replace.
"""

from pathlib import Path

import pytest
import yaml

from rag.sop_check import check_file, check_sop, main, sop_files

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"
BAD = FIXTURES / "sop"
VALID_PATH = FIXTURES / "sop-ok" / "TST-001.md"
VALID = VALID_PATH.read_text(encoding="utf-8")
SOP_DIR = Path(__file__).resolve().parents[2] / "data" / "sop"


def test_valid_sample_has_no_errors():
    assert check_file(VALID_PATH) == []


def test_text_without_a_filename_is_checked_without_the_filename_rule():
    assert check_sop(VALID) == []


def test_missing_yaml_front_matter():
    assert check_file(BAD / "BAD-001.md") == [
        "BAD-001.md: YAML 開頭: 找不到（檔案第一行必須是 ---）",
    ]


def test_missing_required_field():
    assert check_file(BAD / "BAD-002.md") == [
        "BAD-002.md: YAML 欄位 process: 缺少此欄位",
    ]


def test_related_failures_only_accepts_the_five_failure_modes_or_general():
    assert check_file(BAD / "BAD-003.md") == [
        "BAD-003.md: YAML 欄位 related_failures: 不允許的值 '斷針'（允許：TWF、HDF、PWF、OSF、RNF、GENERAL）",
    ]


def test_doc_id_must_match_the_file_name():
    assert check_file(BAD / "BAD-004.md") == [
        "BAD-004.md: YAML 欄位 doc_id: 'BAD-040' 與檔名 BAD-004.md 不一致",
    ]


def test_missing_section():
    assert check_file(BAD / "BAD-005.md") == [
        "BAD-005.md: 章節「權責」: 缺少此章節",
    ]


def test_sections_must_follow_the_fixed_order():
    assert check_file(BAD / "BAD-006.md") == [
        "BAD-006.md: 章節順序: 應為 目的 → 適用範圍 → 權責 → 名詞定義 → 作業步驟 → 異常處理 → 紀錄與參考文件，"
        "實際為 目的 → 適用範圍 → 權責 → 名詞定義 → 異常處理 → 作業步驟 → 紀錄與參考文件",
    ]


def test_abnormal_handling_without_a_table():
    assert check_file(BAD / "BAD-007.md") == [
        "BAD-007.md: 章節「異常處理」: 沒有表格（必須是「現象｜可能原因｜處置方式」的表格）",
    ]


def test_abnormal_handling_table_with_the_wrong_header():
    assert check_file(BAD / "BAD-008.md") == [
        "BAD-008.md: 章節「異常處理」: 表頭應為「現象｜可能原因｜處置方式」，實際為「現象｜原因｜對策」",
    ]


def test_missing_yaml_does_not_stop_the_section_checks():
    text = VALID.split("---\n", 2)[2].replace("## 權責\n", "## 責任\n")

    assert check_sop(text) == [
        "<文字>: YAML 開頭: 找不到（檔案第一行必須是 ---）",
        "<文字>: 章節「責任」: 未定義的章節（其他內容請放進既有章節的 ### 小節）",
        "<文字>: 章節「權責」: 缺少此章節",
    ]


def test_several_errors_are_listed_at_once_in_document_order():
    text = (VALID.replace("title: 測試用最小 SOP\n", "")
                 .replace('version: "1.0"', "version: 1.0")
                 .replace("## 名詞定義\n\nTWF：刀具磨耗故障。\n\n", ""))

    assert check_sop(text, filename="TST-001.md") == [
        "TST-001.md: YAML 欄位 title: 缺少此欄位",
        "TST-001.md: YAML 欄位 version: 必須加引號寫成文字（例如 \"1.0\"），實際為 數字 1.0",
        "TST-001.md: 章節「名詞定義」: 缺少此章節",
    ]


@pytest.mark.parametrize("line, expected", [
    ("doc_id: drl-1",
     "YAML 欄位 doc_id: 格式應為「2～4 個大寫英文字母-3 位數字」（例如 DRL-001），實際為 'drl-1'"),
    ("title: '  '", "YAML 欄位 title: 必須是非空白的文字"),
    ("process: 鑽孔",
     "YAML 欄位 process: 不允許的值 '鑽孔'（允許：drilling、equipment、quality、routing、plating、inspection）"),
    ("related_failures: TWF", "YAML 欄位 related_failures: 必須是清單（例如 [TWF, OSF]），實際為 'TWF'"),
    ("related_failures: []", "YAML 欄位 related_failures: 至少要有一個值"),
    ("related_failures: [TWF, TWF]", "YAML 欄位 related_failures: 重複的值 'TWF'"),
    ('version: "v1"', "YAML 欄位 version: 格式應為「主版本.次版本」（例如 \"1.0\"），實際為 'v1'"),
    ("status: final", "YAML 欄位 status: 不允許的值 'final'（允許：draft、reviewed）"),
    ("author: ''", "YAML 欄位 author: 必須是非空白的文字"),
    ("owner: me",
     "YAML 欄位 owner: 未定義的欄位（允許：doc_id、title、process、related_failures、version、status、author）"),
])
def test_field_values_are_validated(line, expected):
    key = line.split(":")[0]
    lines = VALID.split("\n")
    existing = [i for i, text in enumerate(lines[:7]) if text.startswith(key + ":")]
    if existing:
        lines[existing[0]] = line
    else:
        lines.insert(6, line)  # just before the closing ---

    assert check_sop("\n".join(lines)) == [f"<文字>: {expected}"]


def test_draft_marker_fields_are_accepted():
    text = VALID.replace('version: "1.0"\n', 'version: "0.1"\nstatus: draft\nauthor: claude-draft\n')

    assert check_sop(text) == []


@pytest.mark.parametrize("front_matter, expected", [
    ("---\ndoc_id: TST-001\n\n# no closing line\n",
     "YAML 開頭: 沒有結束的 --- 行"),
    ("---\ndoc_id: [TST-001\n---\n",
     "YAML 開頭: 無法解析（第 2 行附近：expected ',' or ']', but got '<stream end>'）"),
    ("---\n- just a list\n---\n",
     "YAML 開頭: 必須是「欄位: 值」的對應表"),
])
def test_broken_front_matter(front_matter, expected):
    body = VALID.split("---\n", 2)[2]

    assert check_sop(front_matter + body)[0] == f"<文字>: {expected}"


def test_abnormal_handling_table_rows_need_three_non_empty_cells():
    text = VALID.replace("| 斷針 | 刀具磨耗超過壽命 | 停機、換刀、記錄 |",
                         "| 斷針 | 刀具磨耗超過壽命 |  |\n| 毛邊 | 鑽針鈍化 |")

    assert check_sop(text) == [
        "<文字>: 章節「異常處理」: 表格第 1 列的「處置方式」是空的",
        "<文字>: 章節「異常處理」: 表格第 2 列有 2 欄，應為 3 欄",
    ]


def test_abnormal_handling_table_without_data_rows():
    text = VALID.replace("| 斷針 | 刀具磨耗超過壽命 | 停機、換刀、記錄 |\n", "")

    assert check_sop(text) == ["<文字>: 章節「異常處理」: 表格沒有資料列"]


def test_duplicate_section():
    text = VALID + "\n## 權責\n\n重複的章節。\n"

    assert check_sop(text) == ["<文字>: 章節「權責」: 重複出現 2 次"]


def test_windows_line_endings_and_a_byte_order_mark_are_accepted():
    text = "﻿" + VALID.replace("\n", "\r\n")

    assert check_sop(text) == []


def test_cli_reports_every_document_and_exits_0_when_all_pass(tmp_path, capsys):
    (tmp_path / "TST-001.md").write_text(VALID, encoding="utf-8")
    (tmp_path / "TST-002.md").write_text(
        VALID.replace("TST-001", "TST-002").replace('version: "1.0"', 'version: "0.1"\nstatus: draft'),
        encoding="utf-8")
    (tmp_path / "_template.md").write_text("not an SOP", encoding="utf-8")
    (tmp_path / "notes.txt").write_text("not Markdown", encoding="utf-8")

    assert main([str(tmp_path)]) == 0
    assert capsys.readouterr().out.splitlines() == [
        f"SOP 格式檢查：{tmp_path}（2 份）",
        "  合格    TST-001.md  測試用最小 SOP",
        "  合格    TST-002.md  測試用最小 SOP（草稿，待擁有者審閱）",
        "  略過    _template.md（以 _ 開頭的檔案不是 SOP，例如範本）",
        "結果：2 份全部合格",
    ]


def test_cli_lists_the_reasons_and_exits_1_when_any_document_fails(capsys):
    assert main([str(BAD)]) == 1

    out = capsys.readouterr().out.splitlines()
    assert out[0] == f"SOP 格式檢查：{BAD}（8 份）"
    assert out[1:5] == [
        "  不合格  BAD-001.md",
        "          - YAML 開頭: 找不到（檔案第一行必須是 ---）",
        "  不合格  BAD-002.md",
        "          - YAML 欄位 process: 缺少此欄位",
    ]
    assert out[-1] == "結果：8 份中 0 份合格、8 份不合格"


def test_cli_with_a_missing_path_exits_2(tmp_path, capsys):
    assert main([str(tmp_path / "nowhere")]) == 2
    assert capsys.readouterr().err == f"找不到路徑：{tmp_path / 'nowhere'}\n"


def test_the_five_mvp_sops_pass_the_checker():
    files = sop_files(SOP_DIR)

    assert [path.name for path in files] == ["DRL-001.md", "EQP-001.md", "EQP-002.md", "EQP-003.md", "QA-001.md"]
    assert {path.name: check_file(path) for path in files} == {path.name: [] for path in files}


def test_the_mvp_sops_carry_the_topics_of_d27():
    topics = {}
    for path in sop_files(SOP_DIR):
        meta = yaml.safe_load(path.read_text(encoding="utf-8").split("---\n")[1])
        topics[meta["doc_id"]] = (meta["process"], meta["related_failures"])

    assert topics == {
        "DRL-001": ("drilling", ["TWF", "OSF"]),
        "EQP-001": ("equipment", ["HDF"]),
        "EQP-002": ("equipment", ["PWF"]),
        "EQP-003": ("equipment", ["RNF", "GENERAL"]),
        "QA-001": ("quality", ["PWF", "GENERAL"]),
    }


def test_the_template_itself_passes_so_it_never_drifts_from_the_checker():
    assert check_sop((SOP_DIR / "_template.md").read_text(encoding="utf-8")) == []
