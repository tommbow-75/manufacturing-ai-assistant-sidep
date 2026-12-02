"""Spec for the token-length check of the chunks (ticket 12): does a chunk fit the model?

    embedder.token_count(text)  -> tokens the model sees: prompt_eval_count of POST /api/embed
                                   with "truncate": false (so Ollama counts, never cuts);
                                   InputTooLongError when Ollama refuses the text as too long
    embedder.context_length()   -> the model's limit from POST /api/show, model_info
                                   "<architecture>.context_length"; None when not reported
    python -m rag.token_check [--chunking heading fixed] [--top 3]

Ticket 11 chunks by characters (500), the model limits tokens (granite: 512): Ollama would
silently cut a longer chunk (truncate defaults to true). The stand-in server below follows the
Ollama API shapes (request "truncate", response "prompt_eval_count", show "model_info";
docs/embedding-research.md section 4) and counts 1 token per character, with a limit of 30.
Not verified against a real Ollama in the cloud.
"""

import json

import httpx
import pytest

from rag import token_check
from rag.embedding import EmbeddingError, FakeEmbedder, InputTooLongError, OllamaEmbedder

LIMIT = 30


class TokenOllama:
    """1 token per character; refuses inputs over LIMIT tokens when truncate is false."""

    def __init__(self, model_info=None):
        self.requests = []
        self.model_info = {"general.architecture": "xlm-roberta", "xlm-roberta.context_length": LIMIT} \
            if model_info is None else model_info

    def __call__(self, request: httpx.Request) -> httpx.Response:
        payload = json.loads(request.content)
        self.requests.append((request.url.path, payload))
        if request.url.path == "/api/show":
            return httpx.Response(200, json={"model_info": self.model_info})
        [text] = payload["input"]
        if len(text) > LIMIT and payload.get("truncate") is False:
            return httpx.Response(400, json={"error": "the input length exceeds the context length"})
        return httpx.Response(200, json={"embeddings": [[1.0]], "prompt_eval_count": min(len(text), LIMIT)})


def ollama(server) -> OllamaEmbedder:
    client = httpx.Client(base_url="http://ollama.test", transport=httpx.MockTransport(server))
    return OllamaEmbedder("http://ollama.test", "granite-embedding:278m", client=client)


# --- the two embedder calls ------------------------------------------------------------------


def test_token_count_asks_without_truncation_and_reads_prompt_eval_count():
    server = TokenOllama()
    assert ollama(server).token_count("鑽針斷了") == 4
    assert server.requests == [("/api/embed", {"model": "granite-embedding:278m", "input": ["鑽針斷了"],
                                               "truncate": False})]


def test_a_text_over_the_limit_is_refused_instead_of_silently_cut():
    with pytest.raises(InputTooLongError, match="exceeds the context length"):
        ollama(TokenOllama()).token_count("字" * 31)


def test_other_errors_stay_embedding_errors():
    def server(request):
        return httpx.Response(500, json={"error": "out of memory"})

    with pytest.raises(EmbeddingError, match="HTTP 500") as exc:
        ollama(server).token_count("a")
    assert not isinstance(exc.value, InputTooLongError)


def test_context_length_comes_from_the_model_info():
    server = TokenOllama()
    assert ollama(server).context_length() == LIMIT
    assert server.requests == [("/api/show", {"model": "granite-embedding:278m"})]


def test_context_length_is_none_when_the_model_does_not_report_it():
    assert ollama(TokenOllama(model_info={"general.architecture": "bert"})).context_length() is None


# --- the command -------------------------------------------------------------------------------

# Chunk texts (heading chunking) of the SOP below, counted by hand in characters:
#   "DRL-901 鑽孔測試 > 目的" = 7 + 1 + 4 + 3 + 2 = 17, + "\n" + "預防斷針。"(5)      = 23 tokens
#   "DRL-901 鑽孔測試 > 異常處理" = 7 + 1 + 4 + 3 + 4 = 19, + "\n" + 20 x "停"   = 40 > 30: refused
SOP = """---
doc_id: DRL-901
title: 鑽孔測試
process: drilling
related_failures: [TWF]
version: "1.0"
---

## 目的

預防斷針。

## 異常處理

停停停停停停停停停停停停停停停停停停停停
"""


@pytest.fixture
def sop_dir(tmp_path):
    (tmp_path / "DRL-901.md").write_text(SOP, encoding="utf-8")
    return tmp_path


def test_command_reports_the_limit_the_longest_chunks_and_the_ones_over_it(sop_dir, capsys):
    code = token_check.main(["--sop-dir", str(sop_dir), "--chunking", "heading"],
                            embedder_factory=lambda: ollama(TokenOllama()))
    assert code == 0
    assert capsys.readouterr().out.splitlines() == [
        "token 檢查：granite-embedding:278m（Ollama），模型上限 30 token（/api/show 的 xlm-roberta.context_length）",
        "heading：2 段；可計數的 1 段 token 最少 23、最多 23；超過上限 1 段",
        "  最長的 2 段：",
        "    超過上限（Ollama 拒絕）  20 字  DRL-901 > 異常處理（第 2 段）",
        "    23 token  5 字  DRL-901 > 目的（第 1 段）",
        "結論：有 1 段超過模型上限。用真實模型建索引時，Ollama 會把超過的部分截掉（預設 truncate），"
        "那些內容等於沒有被檢索到：請考慮調低 rag/chunking.py 的 MAX_CHARS，或換上限較長的模型。",
    ]


def test_command_when_every_chunk_fits(sop_dir, capsys):
    (sop_dir / "DRL-901.md").write_text(SOP.replace("停" * 20, "停"), encoding="utf-8")
    code = token_check.main(["--sop-dir", str(sop_dir), "--chunking", "heading", "--top", "1"],
                            embedder_factory=lambda: ollama(TokenOllama()))
    assert code == 0
    out = capsys.readouterr().out.splitlines()
    assert out[1] == "heading：2 段；可計數的 2 段 token 最少 21、最多 23；超過上限 0 段"
    assert out[2:4] == ["  最長的 1 段：", "    23 token  5 字  DRL-901 > 目的（第 1 段）"]
    assert out[-1] == "結論：所有段落都在模型上限內，沒有內容被截斷。"


def test_command_needs_a_real_model(sop_dir, capsys):
    code = token_check.main(["--sop-dir", str(sop_dir)], embedder_factory=lambda: FakeEmbedder())
    assert code == 2
    assert "token 檢查需要 Ollama 的真實模型" in capsys.readouterr().err


def test_command_with_an_unknown_limit_does_not_claim_everything_fits(sop_dir, capsys):
    (sop_dir / "DRL-901.md").write_text(SOP.replace("停" * 20, "停"), encoding="utf-8")
    code = token_check.main(["--sop-dir", str(sop_dir), "--chunking", "heading"],
                            embedder_factory=lambda: ollama(TokenOllama(model_info={})))
    assert code == 0
    out = capsys.readouterr().out.splitlines()
    assert out[0] == "token 檢查：granite-embedding:278m（Ollama），模型上限：未知（/api/show 沒有 context_length）"
    assert out[-1] == ("結論：沒有段落被 Ollama 拒絕，但模型上限未知：請對照上面的最多 token 數與模型卡"
                       "（granite-embedding:278m 是 512）。")
