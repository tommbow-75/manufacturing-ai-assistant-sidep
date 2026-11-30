"""Spec for the retrieval question set (D29): data/eval/retrieval_questions.yaml.

    check_question_data(data, doc_ids) -> ["題 D01: doc_id: ...", ...]   ([] = passes)
    load_questions(path, sop_dir)      -> QuestionSet(questions, negatives); QuestionSetError lists
                                          every problem at once

Rules (from D29, D33 and docs/sop-format.md): 20 questions = direct 6, colloquial 6, symptom 5,
hard 3; each has a doc_id that exists in the SOP folder and at least one expected section, each
one of the 7 fixed sections; symptom questions do not name a failure code; colloquial questions
carry needs_owner_rewrite; hard questions name the document they are confused with; at least 5
off-topic negatives, which have no answer.
"""

import copy
from pathlib import Path

import pytest
import yaml

from rag.questions import QuestionSetError, check_question_data, load_questions

ROOT = Path(__file__).resolve().parents[2]
QUESTIONS = ROOT / "data" / "eval" / "retrieval_questions.yaml"
SOP_DIR = ROOT / "data" / "sop"
DOC_IDS = {"DRL-001", "EQP-001", "EQP-002", "EQP-003", "QA-001"}


# --- the committed question set ------------------------------------------------------------


def test_the_committed_question_set_passes_and_has_the_d29_mix():
    qs = load_questions(QUESTIONS, SOP_DIR)
    counts = {t: sum(q.type == t for q in qs.questions) for t in ("direct", "colloquial", "symptom", "hard")}
    assert counts == {"direct": 6, "colloquial": 6, "symptom": 5, "hard": 3}
    assert len(qs.negatives) >= 5


def test_every_sop_is_the_answer_to_at_least_one_question():
    qs = load_questions(QUESTIONS, SOP_DIR)
    assert {q.doc_id for q in qs.questions} == DOC_IDS


def test_colloquial_drafts_wait_for_the_owner_rewrite():
    qs = load_questions(QUESTIONS, SOP_DIR)
    colloquial = [q for q in qs.questions if q.type == "colloquial"]
    assert [q.needs_owner_rewrite for q in colloquial] == [True] * 6


def test_loaded_question_carries_its_answer():
    q = load_questions(QUESTIONS, SOP_DIR).questions[0]
    assert (q.id, q.type, q.doc_id, q.sections) == ("D01", "direct", "DRL-001", ("異常處理",))
    assert q.text == "鑽孔中斷針、機台停止時，處置方式是什麼？"


# --- the checker on small data sets ------------------------------------------------------------


def q(id, type, doc_id="DRL-001", sections=("異常處理",), **extra):
    item = {"id": id, "type": type, "question": f"問題 {id}", "doc_id": doc_id, "sections": list(sections)}
    if type == "colloquial":
        item["needs_owner_rewrite"] = True
    if type == "hard":
        item["confused_with"] = "EQP-003"
    item.update(extra)
    return item


def valid():
    questions = ([q(f"D0{i}", "direct") for i in range(1, 7)] + [q(f"C0{i}", "colloquial") for i in range(1, 7)]
                 + [q(f"S0{i}", "symptom") for i in range(1, 6)] + [q(f"H0{i}", "hard") for i in range(1, 4)])
    negatives = [{"id": f"N0{i}", "kind": "off_topic", "question": f"無關 {i}"} for i in range(1, 6)]
    return {"questions": questions, "negatives": negatives}


def test_a_valid_set_has_no_errors():
    assert check_question_data(valid(), DOC_IDS) == []


def test_wrong_mix_of_types_names_the_counts():
    data = valid()
    data["questions"] = [x for x in data["questions"] if x["id"] != "S05"]
    data["questions"].append(q("D07", "direct"))
    assert check_question_data(data, DOC_IDS) == [
        "題組: 題型數量: 應為 直接 6、口語 6、現象 5、困難 3，實際為 直接 7、口語 6、現象 4、困難 3"]


def test_unknown_document_and_section_are_named():
    data = valid()
    data["questions"][0] = q("D01", "direct", doc_id="DRL-009", sections=["異常處置"])
    assert check_question_data(data, DOC_IDS) == [
        "題 D01: doc_id: DRL-009 不在 SOP 資料夾裡（現有：DRL-001、EQP-001、EQP-002、EQP-003、QA-001）",
        "題 D01: sections: 「異常處置」不是 SOP 的章節（目的、適用範圍、權責、名詞定義、作業步驟、異常處理、紀錄與參考文件）",
    ]


def test_missing_fields_and_empty_sections_are_errors():
    data = valid()
    del data["questions"][1]["doc_id"]
    data["questions"][2]["sections"] = []
    data["questions"][3]["question"] = "  "
    assert check_question_data(data, DOC_IDS) == [
        "題 D02: doc_id: 缺少此欄位",
        "題 D03: sections: 至少要有一個應命中的章節",
        "題 D04: question: 必須是非空白的文字",
    ]


def test_symptom_question_must_not_name_a_failure_code():
    data = valid()
    data["questions"][12]["question"] = "TWF 發生時孔壁粗糙"
    assert check_question_data(data, DOC_IDS) == ["題 S01: question: 現象題不可提到故障代碼（TWF）"]


def test_type_specific_fields():
    data = valid()
    del data["questions"][6]["needs_owner_rewrite"]       # C01
    data["questions"][0]["needs_owner_rewrite"] = True    # D01: only colloquial questions have it
    del data["questions"][17]["confused_with"]            # H01
    data["questions"][18]["confused_with"] = "DRL-001"    # H02: the answer itself
    assert check_question_data(data, DOC_IDS) == [
        "題 D01: needs_owner_rewrite: 只有口語題可以使用",
        "題 C01: needs_owner_rewrite: 口語題必須標明 true（待擁有者改寫）或 false（已改寫）",
        "題 H01: confused_with: 困難題必須寫出容易混淆的文件",
        "題 H02: confused_with: 不可以是標準答案本身（DRL-001）",
    ]


def test_unknown_field_type_and_duplicate_id_are_errors():
    data = valid()
    data["questions"][0]["sectoins"] = ["異常處理"]
    data["questions"][1]["type"] = "easy"
    data["questions"][2]["id"] = "D01"
    errors = check_question_data(data, DOC_IDS)
    assert "題 D01: sectoins: 不認得的欄位" in errors
    assert "題 D02: type: 必須是 direct、colloquial、symptom、hard 之一，實際為 'easy'" in errors
    assert "題 D01: id: 重複" in errors


def test_negatives_need_at_least_five_and_have_no_answer():
    data = valid()
    data["negatives"] = data["negatives"][:4]
    data["negatives"][0]["doc_id"] = "DRL-001"
    assert check_question_data(data, DOC_IDS) == [
        "負例 N01: doc_id: 不認得的欄位",
        "題組: negatives: 至少要有 5 題負例（門檻校正用），實際 4 題",
    ]


def test_the_same_question_text_twice_is_an_error():
    data = valid()
    data["negatives"][0]["question"] = data["questions"][0]["question"]
    assert check_question_data(data, DOC_IDS) == ["負例 N01: question: 與 D01 的題目相同"]


def test_load_reports_every_problem_at_once(tmp_path):
    data = valid()
    data["questions"][0]["doc_id"] = "DRL-009"
    data["negatives"] = []
    path = tmp_path / "q.yaml"
    path.write_text(yaml.safe_dump(data, allow_unicode=True), encoding="utf-8")
    with pytest.raises(QuestionSetError) as exc:
        load_questions(path, SOP_DIR)
    assert len(exc.value.errors) == 2
    assert "DRL-009" in exc.value.errors[0] and "負例" in exc.value.errors[1]


def test_a_file_that_is_not_a_mapping_is_refused(tmp_path):
    path = tmp_path / "q.yaml"
    path.write_text("- just a list\n", encoding="utf-8")
    with pytest.raises(QuestionSetError, match="questions、negatives"):
        load_questions(path, SOP_DIR)


def test_the_checker_does_not_change_the_data():
    data = valid()
    before = copy.deepcopy(data)
    check_question_data(data, DOC_IDS)
    assert data == before
