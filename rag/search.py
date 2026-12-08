"""Search the SOP index from the command line (ticket 11).

    python -m rag.search "鑽針斷了怎麼辦"
    python -m rag.search "主軸過熱" --process equipment --failure HDF --top-k 3
    python -m rag.search "斷針" --min-score 0.5 --full

Prints the ranked chunks: cosine score, citation (doc_id and section path) and the text.
Exit code 0 (also when nothing matches), 2 = bad option value, or Qdrant / Ollama error.
"""

from __future__ import annotations

import argparse
import sys
from collections.abc import Callable, Sequence

from common.config import load_rag_settings
from rag.chunking import CHUNKERS
from rag.embedding import EmbeddingError, FakeEmbedder
from rag.store import DEFAULT_TOP_K, SopIndex, VectorStoreError, open_index

SNIPPET_CHARS = 160


def main(argv: Sequence[str] | None = None,
         index_factory: Callable[..., SopIndex] = open_index) -> int:
    parser = argparse.ArgumentParser(prog="python -m rag.search", description="Search the SOP index.")
    parser.add_argument("question")
    parser.add_argument("--process", help="drilling / equipment / quality / ...")
    parser.add_argument("--failure", help="TWF / HDF / PWF / OSF / RNF / GENERAL")
    parser.add_argument("--top-k", type=int, default=DEFAULT_TOP_K)
    parser.add_argument("--min-score", type=float, help="drop hits below this cosine score")
    parser.add_argument("--chunking", choices=list(CHUNKERS),
                        help="chunking method (default: SOP_CHUNKING in .env, else fixed)")
    parser.add_argument("--full", action="store_true", help="print whole chunks, not one line each")
    args = parser.parse_args(argv)
    if args.chunking is None:
        try:
            args.chunking = load_rag_settings().sop_chunking
        except ValueError as exc:
            print(f"錯誤：{exc}", file=sys.stderr)
            return 2

    filters = [f"process={args.process}" if args.process else "",
               f"related_failure={args.failure}" if args.failure else "",
               f"最低分數 {args.min_score:g}" if args.min_score is not None else ""]
    filters = [f for f in filters if f]
    scope = f"過濾：{'、'.join(filters)}；" if filters else ""
    try:
        index = index_factory(chunking=args.chunking)
        hits = index.search(args.question, top_k=args.top_k, process=args.process,
                            related_failure=args.failure, min_score=args.min_score)
    except (VectorStoreError, EmbeddingError, ValueError) as exc:
        print(f"錯誤：{exc}", file=sys.stderr)
        return 2

    print(f"問題：{args.question}（{scope}前 {args.top_k} 段）")
    fake = "；假 embedding，分數沒有語意意義" if isinstance(index.embedder, FakeEmbedder) else ""
    print(f"collection：{index.collection}（分數為餘弦相似度，-1～1，越大越相似{fake}）")
    if not hits:
        print("找不到符合條件的段落")
        return 0
    for rank, hit in enumerate(hits, start=1):
        print(f"{rank}. 分數 {hit.score:.4f}  {hit.section_path}  [{hit.doc_id} 第 {hit.seq + 1} 段]")
        body = hit.text.split("\n", 1)[1] if "\n" in hit.text else hit.text  # without the prefix line
        if args.full:
            print("\n".join(f"   {line}" for line in body.split("\n")))
        else:
            line = " ".join(body.split("\n"))
            print(f"   {line[:SNIPPET_CHARS]}{'…' if len(line) > SNIPPET_CHARS else ''}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
