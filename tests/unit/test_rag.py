import pytest

from llmops.rag import RagError, ingest, retrieve, split


class FakeEmbedder:
    def embed(self, texts):
        return [[float(len(t))] for t in texts]


class ReverseReranker:
    def rerank(self, query, passages):
        return list(range(len(passages)))[::-1]


class MemoryStore:
    def __init__(self):
        self.rows = {}

    def replace(self, source, chunks, vectors):
        self.rows[source] = list(chunks)

    def search(self, vector, limit):
        return [c for chunks in self.rows.values() for c in chunks][:limit]


def test_split_packs_paragraphs_and_cuts_only_oversized_ones():
    chunks = split("d", "a" * 10 + "\n\n" + "b" * 10 + "\n\n\n" + "c" * 45, max_chars=25)
    assert [c.text for c in chunks] == ["a" * 10 + "\n\n" + "b" * 10, "c" * 25, "c" * 20]
    assert [c.position for c in chunks] == [0, 1, 2]


def test_split_of_blank_text_is_empty():
    assert split("d", "  \n\n ") == []


def test_ingesting_twice_replaces_instead_of_duplicating(tmp_path):
    (tmp_path / "a.md").write_text("one\n\ntwo", encoding="utf-8")
    store = MemoryStore()
    for _ in range(2):
        assert ingest([tmp_path / "a.md"], tmp_path, FakeEmbedder(), store) == 1
    assert list(store.rows) == ["a.md"]


def test_ingest_rejects_a_short_embedding_response(tmp_path):
    (tmp_path / "a.md").write_text("x", encoding="utf-8")

    class Short:
        def embed(self, texts):
            return []

    with pytest.raises(RagError):
        ingest([tmp_path / "a.md"], tmp_path, Short(), MemoryStore())


def test_retrieve_returns_the_reranker_order(tmp_path):
    store = MemoryStore()
    for name, body in (("a.md", "first"), ("b.md", "second")):
        (tmp_path / name).write_text(body, encoding="utf-8")
        ingest([tmp_path / name], tmp_path, FakeEmbedder(), store)
    found = retrieve("q", FakeEmbedder(), ReverseReranker(), store, keep=1)
    assert [c.source for c in found] == ["b.md"]
    assert retrieve("q", FakeEmbedder(), ReverseReranker(), MemoryStore()) == []
