"""Do the chunks fit the embedding model? (ticket 12)

    python -m rag.token_check                    # heading and fixed chunks of data/sop
    python -m rag.token_check --chunking heading --top 10

Ticket 11 limits a chunk to 500 characters; the model limits its input in tokens
(granite-embedding:278m: 512, docs/embedding-research.md). Chinese text, table pipes and the
"document > section" prefix can make 500 characters close to 512 tokens, and Ollama cuts a
longer input without a word (/api/embed truncates by default): the cut part is never found.
This asks Ollama itself, chunk by chunk, with truncate false: prompt_eval_count is the token
count; a refusal means the chunk is over the limit. The limit comes from /api/show.

Needs EMBEDDING_PROVIDER=ollama and the model pulled (the fake embedding has no tokens).
Exit code 0 = checked (also when chunks are over the limit: the output says so), 2 = error.
"""

from __future__ import annotations

import argparse
import sys
from collections.abc import Callable, Sequence

from common.config import load_rag_settings
from rag.chunking import CHUNKERS, load_sop
from rag.embedding import EmbeddingError, InputTooLongError, OllamaEmbedder, make_embedder
from rag.sop_check import sop_files

DEFAULT_SOP_DIR = "data/sop"


def _default_embedder():
    return make_embedder(load_rag_settings())


def main(argv: Sequence[str] | None = None, embedder_factory: Callable[[], object] = _default_embedder) -> int:
    parser = argparse.ArgumentParser(prog="python -m rag.token_check",
                                     description="Count the tokens of every SOP chunk with the Ollama model.")
    parser.add_argument("--sop-dir", default=DEFAULT_SOP_DIR)
    parser.add_argument("--chunking", nargs="+", choices=list(CHUNKERS), default=list(CHUNKERS))
    parser.add_argument("--top", type=int, default=5, help="how many of the longest chunks to list")
    args = parser.parse_args(argv)

    embedder = embedder_factory()
    if not isinstance(embedder, OllamaEmbedder):
        print("錯誤：token 檢查需要 Ollama 的真實模型（EMBEDDING_PROVIDER=ollama）；假 embedding 沒有 token",
              file=sys.stderr)
        return 2
    docs = [load_sop(path) for path in sop_files(args.sop_dir)]
    over_total = 0
    try:
        limit = embedder.context_length()
        source = f"/api/show 的 {embedder.context_length_key}" if limit else ""
        print(f"token 檢查：{embedder.name}（Ollama），"
              + (f"模型上限 {limit} token（{source}）" if limit else "模型上限：未知（/api/show 沒有 context_length）"))
        for chunking in args.chunking:
            rows = []  # (tokens or None if refused, chunk)
            for chunk in (c for doc in docs for c in CHUNKERS[chunking](doc)):
                try:
                    rows.append((embedder.token_count(chunk.text), chunk))
                except InputTooLongError:
                    rows.append((None, chunk))
            counted = [t for t, _ in rows if t is not None]
            over = sum(t is None or (limit is not None and t > limit) for t, _ in rows)
            over_total += over
            span = f"token 最少 {min(counted)}、最多 {max(counted)}" if counted else "沒有可計數的段落"
            print(f"{chunking}：{len(rows)} 段；可計數的 {len(counted)} 段 {span}；超過上限 {over} 段")
            longest = sorted(rows, key=lambda row: float("inf") if row[0] is None else row[0], reverse=True)
            print(f"  最長的 {min(args.top, len(rows))} 段：")
            for tokens, chunk in longest[:args.top]:
                size = "超過上限（Ollama 拒絕）" if tokens is None else f"{tokens} token"
                print(f"    {size}  {len(chunk.body)} 字  {chunk.doc_id} > {'、'.join(chunk.sections)}（第 {chunk.seq + 1} 段）")
    except EmbeddingError as exc:
        print(f"錯誤：{exc}", file=sys.stderr)
        return 2
    if over_total:
        print(f"結論：有 {over_total} 段超過模型上限。用真實模型建索引時，Ollama 會把超過的部分截掉（預設 truncate），"
              "那些內容等於沒有被檢索到：請考慮調低 rag/chunking.py 的 MAX_CHARS，或換上限較長的模型。")
    elif limit is None:
        print("結論：沒有段落被 Ollama 拒絕，但模型上限未知：請對照上面的最多 token 數與模型卡"
              "（granite-embedding:278m 是 512）。")
    else:
        print("結論：所有段落都在模型上限內，沒有內容被截斷。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
