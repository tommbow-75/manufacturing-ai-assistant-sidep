"""Build or refresh the SOP vector index (ticket 11).

    python -m rag.index                     # data/sop, chunked as SOP_CHUNKING says (default fixed)
    python -m rag.index --chunking heading  # by section heading (own collection)
    python -m rag.index --dry-run           # chunk only: counts and lengths, no Qdrant, no model

Settings come from .env (common.config.load_rag_settings): QDRANT_URL, EMBEDDING_PROVIDER,
EMBEDDING_MODEL, OLLAMA_BASE_URL, SOP_CHUNKING. Running it again only embeds and writes what changed, and
removes the chunks of sections or files that are gone (rag.store). Exit code 0 = indexed,
1 = a document fails the format check (nothing indexed), 2 = Qdrant / Ollama error.
"""

from __future__ import annotations

import argparse
import statistics
import sys
from collections.abc import Callable, Sequence
from pathlib import Path

from common.config import load_rag_settings
from rag.chunking import CHUNKERS, MAX_CHARS, OVERLAP_CHARS, load_sop
from rag.embedding import EmbeddingError, FakeEmbedder
from rag.sop_check import check_file, sop_files
from rag.store import SopIndex, VectorStoreError, open_index

DEFAULT_SOP_DIR = "data/sop"
METHODS = {
    "heading": f"依 ## 章節，超過 {MAX_CHARS} 字再細切，重疊約 {OVERLAP_CHARS} 字",
    "fixed": f"固定 {MAX_CHARS} 字、重疊 {OVERLAP_CHARS} 字，不看標題（ticket 12 評估勝出，預設）",
}


def describe_embedder(index: SopIndex) -> str:
    if isinstance(index.embedder, FakeEmbedder):
        return f"embedding：{index.embedder.name}（假 embedding：字元 n-gram 雜湊，分數沒有語意意義，只供測試與示範）"
    return f"embedding：{index.embedder.name}（Ollama）"


def _lengths(values: list[int]) -> str:
    return f"最短 {min(values)}、中位數 {statistics.median(values):g}、最長 {max(values)} 字"


def _dry_run(files: list[Path], chunking: str, folder: str) -> int:
    print(f"SOP 切塊（不建立索引）：{folder}（{len(files)} 份），方式 {chunking}：{METHODS[chunking]}")
    everything: list[int] = []
    for path in files:
        doc = load_sop(path)
        lengths = [len(c.body) for c in CHUNKERS[chunking](doc)]
        everything += lengths
        print(f"  {doc.doc_id}  {len(lengths)} 段  {_lengths(lengths)}")
    print(f"合計 {len(everything)} 段：{_lengths(everything)}（不含開頭的「文件 > 章節」那一行）")
    return 0


def main(argv: Sequence[str] | None = None,
         index_factory: Callable[..., SopIndex] = open_index) -> int:
    parser = argparse.ArgumentParser(prog="python -m rag.index", description="Index the SOPs into Qdrant.")
    parser.add_argument("sop_dir", nargs="?", default=DEFAULT_SOP_DIR, help=f"SOP folder (default: {DEFAULT_SOP_DIR})")
    parser.add_argument("--chunking", choices=list(CHUNKERS),
                        help="chunking method (default: SOP_CHUNKING in .env, else fixed)")
    parser.add_argument("--dry-run", action="store_true", help="only chunk and print counts and lengths")
    args = parser.parse_args(argv)
    if args.chunking is None:
        try:
            args.chunking = load_rag_settings().sop_chunking
        except ValueError as exc:
            print(f"錯誤：{exc}", file=sys.stderr)
            return 2

    folder = Path(args.sop_dir)
    if not folder.is_dir():
        print(f"錯誤：找不到資料夾 {folder}", file=sys.stderr)
        return 2
    files = sop_files(folder)
    errors = [error for path in files for error in check_file(path)]
    if errors:
        print(f"SOP 格式檢查不通過（{folder}）：")
        print("\n".join(f"  - {error}" for error in errors))
        print("未建立索引：請先修正格式（python -m rag.sop_check）")
        return 1
    if args.dry_run:
        return _dry_run(files, args.chunking, args.sop_dir)

    try:
        index = index_factory(chunking=args.chunking)
        print(f"SOP 索引：{args.sop_dir}（{len(files)} 份）→ collection {index.collection}")
        print(f"切塊：{args.chunking}（{METHODS[args.chunking]}）")
        print(describe_embedder(index))
        report = index.index(files)
        total = index.count()
    except (VectorStoreError, EmbeddingError, ValueError) as exc:
        print(f"錯誤：{exc}", file=sys.stderr)
        return 2
    for doc_id, c in sorted(report.docs.items()):
        print(f"  {doc_id}  新增 {c['added']}  更新 {c['updated']}  未變動 {c['unchanged']}  刪除 {c['deleted']}")
    print(f"結果：新增 {report.added}、更新 {report.updated}、未變動 {report.unchanged}、"
          f"刪除 {report.deleted}（collection 共 {total} 段）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
