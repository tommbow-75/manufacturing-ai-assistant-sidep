"""The retrieval evaluation question set (D29): data/eval/retrieval_questions.yaml.

    qs = load_questions("data/eval/retrieval_questions.yaml", "data/sop")
    qs.questions  -> (Question, ...)   20 questions with their answer (doc_id + sections)
    qs.negatives  -> (Negative, ...)   off-topic questions, for the threshold of D33 only
    check_question_data(data, doc_ids) -> [error, ...]   every problem at once; [] = passes

Rules, so that the numbers of ticket 12 mean what D29 says:
- 20 questions: direct 6, colloquial 6, symptom 5, hard 3.
- The answer is a doc_id that exists in the SOP folder (main metric) plus the sections that
  should be hit (secondary metric), each one of the 7 fixed SOP sections.
- Symptom questions describe what is seen and never name a failure code (TWF, HDF, ...):
  otherwise the code alone would find the document.
- Colloquial questions carry needs_owner_rewrite (true = Claude's draft, waiting for the
  owner's shop-floor wording); hard questions name the document they are confused with.
- At least 5 negatives: questions the SOPs cannot answer. Without them a threshold cannot be
  calibrated: we would know how high the right answers score, not how high the wrong ones do.
The fields are a closed set, so a misspelled field is an error instead of being ignored.
"""

from __future__ import annotations

from collections.abc import Collection
from dataclasses import dataclass
from pathlib import Path

import yaml

from rag.sop_check import FAILURE_CODES, SECTIONS, sop_files

DEFAULT_QUESTIONS = "data/eval/retrieval_questions.yaml"
QUESTION_TYPES = {"direct": "直接", "colloquial": "口語", "symptom": "現象", "hard": "困難"}
REQUIRED_COUNTS = {"direct": 6, "colloquial": 6, "symptom": 5, "hard": 3}
MIN_NEGATIVES = 5
NEGATIVE_KINDS = ("off_topic", "near_domain")

_QUESTION_FIELDS = ("id", "type", "question", "doc_id", "sections", "needs_owner_rewrite",
                    "confused_with", "note")
_NEGATIVE_FIELDS = ("id", "kind", "question", "note")
_CODES = tuple(code for code in FAILURE_CODES if code != "GENERAL")


@dataclass(frozen=True)
class Question:
    id: str
    type: str                       # direct / colloquial / symptom / hard
    text: str
    doc_id: str                     # the answer
    sections: tuple[str, ...]       # sections that should be hit (any of them)
    needs_owner_rewrite: bool = False
    confused_with: str | None = None
    note: str | None = None

    @property
    def type_label(self) -> str:
        return QUESTION_TYPES[self.type]


@dataclass(frozen=True)
class Negative:
    id: str
    text: str
    kind: str | None = None


@dataclass(frozen=True)
class QuestionSet:
    questions: tuple[Question, ...]
    negatives: tuple[Negative, ...]

    @property
    def pending_rewrite(self) -> int:
        """Colloquial questions still in Claude's draft wording."""
        return sum(q.needs_owner_rewrite for q in self.questions)


class QuestionSetError(ValueError):
    def __init__(self, errors: list[str]):
        self.errors = errors
        super().__init__("題組格式錯誤：\n" + "\n".join(f"  - {e}" for e in errors))


def _is_text(value: object) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _check_question(item: dict, doc_ids: Collection[str]) -> list[tuple[str, str]]:
    errors: list[tuple[str, str]] = [(key, "不認得的欄位") for key in item if key not in _QUESTION_FIELDS]
    for name in ("type", "question", "doc_id", "sections"):
        if name not in item:
            errors.append((name, "缺少此欄位"))
    kind = item.get("type")
    if "type" in item and kind not in QUESTION_TYPES:
        errors.append(("type", f"必須是 {'、'.join(QUESTION_TYPES)} 之一，實際為 {kind!r}"))
    text = item.get("question")
    if "question" in item and not _is_text(text):
        errors.append(("question", "必須是非空白的文字"))
    elif kind == "symptom" and _is_text(text):
        named = [code for code in _CODES if code in text.upper()]
        if named:
            errors.append(("question", f"現象題不可提到故障代碼（{'、'.join(named)}）"))
    doc_id = item.get("doc_id")
    if "doc_id" in item and doc_id not in doc_ids:
        errors.append(("doc_id", f"{doc_id} 不在 SOP 資料夾裡（現有：{'、'.join(sorted(doc_ids))}）"))
    if "sections" in item:
        sections = item["sections"]
        if not isinstance(sections, list) or not sections:
            errors.append(("sections", "至少要有一個應命中的章節"))
        else:
            for name in sections:
                if name not in SECTIONS:
                    errors.append(("sections", f"「{name}」不是 SOP 的章節（{'、'.join(SECTIONS)}）"))
            if len(set(map(str, sections))) != len(sections):
                errors.append(("sections", "章節重複"))
    if kind == "colloquial":
        if not isinstance(item.get("needs_owner_rewrite"), bool):
            errors.append(("needs_owner_rewrite", "口語題必須標明 true（待擁有者改寫）或 false（已改寫）"))
    elif "needs_owner_rewrite" in item:
        errors.append(("needs_owner_rewrite", "只有口語題可以使用"))
    confused = item.get("confused_with")
    if kind == "hard":
        if "confused_with" not in item:
            errors.append(("confused_with", "困難題必須寫出容易混淆的文件"))
        elif confused == doc_id:
            errors.append(("confused_with", f"不可以是標準答案本身（{doc_id}）"))
        elif confused not in doc_ids:
            errors.append(("confused_with", f"{confused} 不在 SOP 資料夾裡"))
    elif "confused_with" in item:
        errors.append(("confused_with", "只有困難題可以使用"))
    return errors


def _check_negative(item: dict) -> list[tuple[str, str]]:
    errors: list[tuple[str, str]] = [(key, "不認得的欄位") for key in item if key not in _NEGATIVE_FIELDS]
    if not _is_text(item.get("question")):
        errors.append(("question", "必須是非空白的文字"))
    if "kind" in item and item["kind"] not in NEGATIVE_KINDS:
        errors.append(("kind", f"必須是 {'、'.join(NEGATIVE_KINDS)} 之一，實際為 {item['kind']!r}"))
    return errors


def check_question_data(data: object, doc_ids: Collection[str]) -> list[str]:
    """Every problem of a parsed question file, in file order; [] means it passes."""
    if not (isinstance(data, dict) and isinstance(data.get("questions"), list)
            and isinstance(data.get("negatives"), list)):
        return ["題組檔必須是含 questions、negatives 兩個清單的 YAML"]
    errors: list[str] = []
    seen_ids: set[str] = set()
    seen_texts: dict[str, str] = {}

    def check_common(item: object, label: str, number: int) -> tuple[str, dict] | None:
        if not isinstance(item, dict):
            errors.append(f"{label} #{number}: 每一題必須是一組「欄位: 值」")
            return None
        name = str(item.get("id", "")).strip() or f"#{number}"
        if not _is_text(item.get("id")):
            errors.append(f"{label} {name}: id: 缺少此欄位")
        elif name in seen_ids:
            errors.append(f"{label} {name}: id: 重複")
        seen_ids.add(name)
        return name, item

    for number, raw in enumerate(data["questions"], start=1):
        checked = check_common(raw, "題", number)
        if checked:
            name, item = checked
            errors += [f"題 {name}: {field}: {what}" for field, what in _check_question(item, doc_ids)]
            _check_duplicate_text(item, f"題 {name}", name, seen_texts, errors)
    counts = {t: sum(isinstance(x, dict) and x.get("type") == t for x in data["questions"]) for t in QUESTION_TYPES}
    if counts != REQUIRED_COUNTS:
        def mix(c: dict[str, int]) -> str:
            return "、".join(f"{QUESTION_TYPES[t]} {c[t]}" for t in QUESTION_TYPES)
        errors.append(f"題組: 題型數量: 應為 {mix(REQUIRED_COUNTS)}，實際為 {mix(counts)}")

    for number, raw in enumerate(data["negatives"], start=1):
        checked = check_common(raw, "負例", number)
        if checked:
            name, item = checked
            errors += [f"負例 {name}: {field}: {what}" for field, what in _check_negative(item)]
            _check_duplicate_text(item, f"負例 {name}", name, seen_texts, errors)
    if len(data["negatives"]) < MIN_NEGATIVES:
        errors.append(f"題組: negatives: 至少要有 {MIN_NEGATIVES} 題負例（門檻校正用），實際 {len(data['negatives'])} 題")
    return errors


def _check_duplicate_text(item: dict, label: str, name: str, seen: dict[str, str], errors: list[str]) -> None:
    text = item.get("question")
    if not _is_text(text):
        return
    key = text.strip()
    if key in seen:
        errors.append(f"{label}: question: 與 {seen[key]} 的題目相同")
    else:
        seen[key] = name


def sop_doc_ids(sop_dir: str | Path) -> set[str]:
    """doc_ids of the SOP folder: the file names, which the SOP checker ties to the doc_id."""
    return {path.stem for path in sop_files(sop_dir)}


def load_questions(path: str | Path, sop_dir: str | Path) -> QuestionSet:
    try:
        data = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    except yaml.YAMLError as exc:
        raise QuestionSetError([f"YAML 無法解析：{exc}"]) from exc
    errors = check_question_data(data, sop_doc_ids(sop_dir))
    if errors:
        raise QuestionSetError(errors)
    return QuestionSet(
        questions=tuple(Question(
            id=str(x["id"]).strip(), type=x["type"], text=x["question"].strip(), doc_id=x["doc_id"],
            sections=tuple(x["sections"]), needs_owner_rewrite=x.get("needs_owner_rewrite", False),
            confused_with=x.get("confused_with"), note=x.get("note"),
        ) for x in data["questions"]),
        negatives=tuple(Negative(id=str(x["id"]).strip(), text=x["question"].strip(), kind=x.get("kind"))
                        for x in data["negatives"]),
    )
