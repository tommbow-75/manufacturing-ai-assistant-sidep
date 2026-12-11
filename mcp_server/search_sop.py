"""The search_sop tool (ticket 15, D33): the best SOP passages for a question, with their
source, or an explicit "nothing relevant enough".

    search_sop(question, process=None, related_failure=None)
        -> at most 5 passages: doc_id, title, section path, cosine score, text
        -> or found = 0 and a message telling the LLM not to make an answer up

"Don't know, say so" is the point of this tool. A vector search always returns the k
nearest chunks, however far away they are: ask about the cafeteria menu and you still get
five SOP passages. Passages scoring below SOP_MIN_SCORE (calibrated with the evaluation
questions of ticket 12, rag/calibration.py) are dropped, so an unrelated question gets an
empty result, and the description tells the LLM what an empty result means.

The index (Qdrant + the embedding model) is opened on the first call and reused: building
it only creates clients, and a Qdrant or Ollama that is not running is reported by the
call that needs it, as a readable error.
"""

from __future__ import annotations

import json
import logging
import threading
import time
from collections.abc import Callable
from typing import Annotated, Any, Literal

from mcp.server.mcpserver import MCPServer
from mcp_types import CallToolResult, TextContent, ToolAnnotations
from pydantic import Field

from common.config import McpSettings
from rag.embedding import EmbeddingError, FakeEmbedder
from rag.sop_check import FAILURE_CODES, PROCESSES
from rag.store import DEFAULT_TOP_K, SopIndex, VectorStoreError, open_index
from mcp_server.call_log import CallLog

logger = logging.getLogger("mcp_server")

SCORE_DIGITS = 4
MAX_QUESTION_CHARS = 500

IndexFactory = Callable[[], SopIndex]

DESCRIPTION = f"""\
Search the factory's standard operating procedures (SOPs) and get the passages that answer a
question, each with its source. Use it for "how do I / what should I do" questions about
drilling, equipment, cooling, spindle load, tool wear, quality checks and abnormal
situations, e.g. "鑽孔斷針該怎麼處理？", "主軸過熱要做什麼？".

Returns at most {DEFAULT_TOP_K} passages, best first. Each has doc_id, title, section_path
(document > section), score (cosine similarity, -1 to 1, higher is more relevant) and text.
Passages below the minimum score are left out.

When answering:
- Base the answer ONLY on the returned passages, and cite every point with its doc_id and
  section, e.g. 「依 DRL-001〈異常處理〉…」. Do not add steps that are not in the passages.
- If `found` is 0, the SOPs do not cover the question well enough: tell the user so plainly.
  Do NOT answer from general knowledge as if it were the factory's procedure; you may offer
  general advice only if clearly labelled as not coming from an SOP.
- Passages from different documents can disagree in scope; say which document each point
  comes from.

Optional filters (exact match on the SOP metadata; leave them out when unsure, a wrong
filter hides the answer):
- process: {", ".join(PROCESSES)}
- related_failure: the AI4I failure mode the SOP covers. TWF tool wear failure, HDF heat
  dissipation failure, PWF power failure, OSF overstrain failure, RNF random failure,
  GENERAL applies to every failure.

The SOPs are fictional documents written for this project (no real company's procedures).
"""

Question = Annotated[str, Field(min_length=1, max_length=MAX_QUESTION_CHARS,
                                description="the question in the user's words (Chinese is fine)")]
Process = Annotated[Literal[PROCESSES] | None, Field(description="only SOPs of this process")]
RelatedFailure = Annotated[Literal[FAILURE_CODES] | None,
                           Field(description="only SOPs that list this failure mode")]


def register(server: MCPServer, settings: McpSettings, *, index_factory: IndexFactory | None = None) -> None:
    """Add search_sop. Tests pass an index_factory returning an in-memory index."""
    log = CallLog(settings.log_dir, "search_sop")
    index = _LazyIndex(index_factory or (lambda: open_index(settings.rag, chunking=settings.rag.sop_chunking)))

    def search_sop(question: Question, process: Process = None,
                   related_failure: RelatedFailure = None) -> CallToolResult:
        return answer(question, process, related_failure, settings, index, log)

    server.add_tool(
        search_sop,
        name="search_sop",
        title="Search the SOPs (cite doc_id and section)",
        description=DESCRIPTION,
        annotations=ToolAnnotations(read_only_hint=True, destructive_hint=False, open_world_hint=False),
    )


class _LazyIndex:
    """Builds the SopIndex on first use; a failed build is retried on the next call."""

    def __init__(self, factory: IndexFactory):
        self._factory = factory
        self._index: SopIndex | None = None
        self._lock = threading.Lock()  # sync tools run in worker threads

    def get(self) -> SopIndex:
        with self._lock:
            if self._index is None:
                self._index = self._factory()
            return self._index


def answer(question: str, process: str | None, related_failure: str | None, settings: McpSettings,
           index: _LazyIndex, log: CallLog) -> CallToolResult:
    """Search, filter by the threshold and log one call. Never raises: failures are error results."""
    started = time.monotonic()
    min_score = settings.rag.sop_min_score if settings.rag else None
    args = {"question": question, "process": process, "related_failure": related_failure, "min_score": min_score}

    def error(message: str) -> CallToolResult:
        log.write(**args, status="error", elapsed_ms=_ms(started), found=None, error=message)
        return CallToolResult(content=[TextContent(type="text", text=message)], is_error=True)

    if settings.rag is None:
        return error(f"SOP search is not configured: {settings.rag_unavailable_reason}")
    if not question.strip():
        return error("The question is empty. Pass the user's question in their own words.")
    try:
        sop_index = index.get()
        hits = sop_index.search(question.strip(), top_k=DEFAULT_TOP_K, process=process,
                                related_failure=related_failure, min_score=min_score)
    except (VectorStoreError, EmbeddingError, ValueError) as exc:
        return error(f"SOP search failed: {exc}")
    except Exception as exc:  # an unexpected client error must still be logged and readable
        logger.exception("search_sop failed")
        return error(f"SOP search failed unexpectedly: {type(exc).__name__}: {exc}")

    results = [{
        "rank": rank,
        "doc_id": hit.doc_id,
        "title": hit.title,
        "section_path": hit.section_path,
        "cite_as": f"{hit.doc_id}〈{' / '.join(hit.sections)}〉",
        "score": round(hit.score, SCORE_DIGITS),
        "text": hit.text.split("\n", 1)[1] if "\n" in hit.text else hit.text,  # without the path line
    } for rank, hit in enumerate(hits, start=1)]
    data: dict[str, Any] = {
        "question": question,
        "filters": {"process": process, "related_failure": related_failure},
        "min_score": min_score,
        "index": sop_index.collection,
        "found": len(results),
        "results": results,
    }
    if not results:
        scope = " with these filters (try again without them)" if process or related_failure else ""
        data["message"] = (f"找不到足夠相關的段落: no SOP passage scored at least {min_score}{scope}. "
                           "The SOPs do not cover this question; say so instead of answering from general knowledge.")
    else:
        data["instruction"] = "Answer only from these passages and cite each point with its doc_id and section (cite_as)."
    warnings = []
    if min_score is None:
        warnings.append("No minimum score is configured (SOP_MIN_SCORE is empty): the 5 nearest passages are "
                        "returned even when none is relevant. Judge relevance from the text yourself.")
    if isinstance(sop_index.embedder, FakeEmbedder):
        warnings.append("The index uses the fake test embedding (EMBEDDING_PROVIDER=fake): scores have no meaning.")
    if warnings:
        data["warnings"] = warnings

    log.write(**args, status="ok", elapsed_ms=_ms(started), index=sop_index.collection, found=len(results), error=None,
              hits=[{"doc_id": r["doc_id"], "section_path": r["section_path"], "score": r["score"]} for r in results])
    return CallToolResult(content=[TextContent(type="text", text=json.dumps(data, ensure_ascii=False))],
                          structured_content=data)


def _ms(started: float) -> int:
    return round((time.monotonic() - started) * 1000)
