"""Spec for the embedding providers behind one thin interface (D24, D40):
embed(texts) -> vectors, dimension, name. Which one is used is a setting.

The Ollama client is tested against a stand-in HTTP server (httpx.MockTransport): the
request and response shapes come from the Ollama API (POST /api/embed, {"model", "input"}
-> {"embeddings"}; docs/embedding-research.md section 4), not from our code. Calls to a
real Ollama with a real model are in tests/integration/test_ollama_embedding.py (marker
ollama, skipped without OLLAMA_BASE_URL).
"""

import json
import math
import socket

import httpx
import pytest

from common.config import RagSettings
from rag.embedding import EmbeddingError, FakeEmbedder, OllamaEmbedder, make_embedder


def cosine(a, b):
    return sum(x * y for x, y in zip(a, b)) / (math.sqrt(sum(x * x for x in a)) * math.sqrt(sum(y * y for y in b)))


# --- fake embedder ----------------------------------------------------------------------


def test_fake_vectors_have_the_declared_dimension_and_unit_length():
    embedder = FakeEmbedder(dimension=64)
    vectors = embedder.embed(["鑽針斷了", "冷卻水溫度過高"])
    assert [len(v) for v in vectors] == [64, 64]
    assert [round(math.sqrt(sum(x * x for x in v)), 9) for v in vectors] == [1.0, 1.0]
    assert (embedder.dimension, embedder.name) == (64, "fake-ngram-64")


def test_fake_vectors_are_the_same_in_every_run():
    # Python's hash() of a str changes between processes; the fake embedder must not use it.
    assert FakeEmbedder().embed(["斷針處理"]) == FakeEmbedder().embed(["斷針處理"])


def test_fake_scores_follow_shared_characters_not_meaning():
    [question, drill, cooling] = FakeEmbedder().embed(["鑽針斷了怎麼辦", "鑽針斷針時立即停機", "冷卻水溫度過高"])
    assert cosine(question, question) == pytest.approx(1.0)
    assert cosine(question, drill) > cosine(question, cooling)


def test_fake_embedder_of_no_texts_is_an_empty_list():
    assert FakeEmbedder().embed([]) == []


# --- Ollama embedder -------------------------------------------------------------------


class FakeOllama:
    """A stand-in Ollama server: records requests, answers /api/embed with 3-d vectors."""

    def __init__(self, status=200, body=None):
        self.requests = []
        self.status = status
        self.body = body

    def __call__(self, request: httpx.Request) -> httpx.Response:
        payload = json.loads(request.content)
        self.requests.append((request.method, request.url.path, payload))
        if self.body is not None or self.status != 200:
            return httpx.Response(self.status, json=self.body)
        return httpx.Response(200, json={
            "model": payload["model"],
            "embeddings": [[float(len(text)), 1.0, 0.0] for text in payload["input"]],
        })


def ollama(server, **kwargs) -> OllamaEmbedder:
    client = httpx.Client(base_url="http://ollama.test", transport=httpx.MockTransport(server))
    return OllamaEmbedder("http://ollama.test", "granite-embedding:278m", client=client, **kwargs)


def test_ollama_posts_the_model_and_the_texts_to_api_embed():
    server = FakeOllama()
    vectors = ollama(server).embed(["斷針", "冷卻水"])
    assert server.requests == [("POST", "/api/embed", {"model": "granite-embedding:278m", "input": ["斷針", "冷卻水"]})]
    assert vectors == [[2.0, 1.0, 0.0], [3.0, 1.0, 0.0]]


def test_ollama_sends_long_lists_in_batches_and_keeps_the_order():
    server = FakeOllama()
    vectors = ollama(server, batch_size=2).embed(["a", "bb", "ccc"])
    assert [payload["input"] for _, _, payload in server.requests] == [["a", "bb"], ["ccc"]]
    assert [v[0] for v in vectors] == [1.0, 2.0, 3.0]


def test_ollama_dimension_is_asked_once_from_the_model_itself():
    server = FakeOllama()
    embedder = ollama(server)
    assert (embedder.dimension, embedder.dimension) == (3, 3)
    assert len(server.requests) == 1
    assert embedder.name == "granite-embedding:278m"


def test_a_model_that_was_not_pulled_gives_the_pull_command():
    server = FakeOllama(status=404, body={"error": 'model "granite-embedding:278m" not found, try pulling it first'})
    with pytest.raises(EmbeddingError) as excinfo:
        ollama(server).embed(["斷針"])
    message = str(excinfo.value)
    assert "granite-embedding:278m" in message
    assert "docker compose exec ollama ollama pull granite-embedding:278m" in message


def test_other_ollama_errors_show_the_status_and_the_server_message():
    server = FakeOllama(status=500, body={"error": "out of memory"})
    with pytest.raises(EmbeddingError, match="HTTP 500.*out of memory"):
        ollama(server).embed(["斷針"])


def test_a_reply_with_the_wrong_number_of_vectors_is_an_error():
    server = FakeOllama(body={"model": "x", "embeddings": [[1.0, 0.0, 0.0]]})
    with pytest.raises(EmbeddingError, match="收到 2 段文字，卻回傳了 1 個向量"):
        ollama(server).embed(["a", "b"])


def test_ollama_not_running_is_a_readable_error_naming_the_url():
    with socket.socket() as s:  # a port nothing listens on
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    embedder = OllamaEmbedder(f"http://127.0.0.1:{port}", "granite-embedding:278m", timeout_s=2)
    with pytest.raises(EmbeddingError, match=f"無法連線到 Ollama（http://127.0.0.1:{port}）"):
        embedder.embed(["斷針"])


# --- choosing the provider by setting -----------------------------------------------------


def settings(provider, model="granite-embedding:278m"):
    return RagSettings(qdrant_url="http://127.0.0.1:6333", embedding_provider=provider,
                       embedding_model=model, ollama_base_url="http://127.0.0.1:11434")


def test_the_fake_provider_setting_gives_the_fake_embedder():
    assert make_embedder(settings("fake")).name == "fake-ngram-512"


def test_the_ollama_provider_setting_gives_the_configured_model_and_server():
    embedder = make_embedder(settings("ollama", model="other-embed:1b"))
    assert isinstance(embedder, OllamaEmbedder)
    assert (embedder.name, embedder.base_url) == ("other-embed:1b", "http://127.0.0.1:11434")
