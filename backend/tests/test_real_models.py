"""Integration: small real models (skipped unless the `models` extra is installed and downloadable)."""
import asyncio

import pytest

pytestmark = pytest.mark.integration
st = pytest.importorskip("sentence_transformers")
pytest.importorskip("transformers")


def test_real_embedder_and_nli():
    from contextforge.intelligence.embeddings import SentenceTransformerEmbeddingProvider
    from contextforge.intelligence.nli import DeBERTaNLIModel

    try:
        emb = SentenceTransformerEmbeddingProvider("sentence-transformers/all-MiniLM-L6-v2")
        nli = DeBERTaNLIModel()
    except Exception as exc:  # noqa: BLE001 - any download/load failure means offline CI
        pytest.skip(f"models unavailable: {exc}")
    a, b, c = asyncio.run(emb.embed(["I like cats", "I love cats", "Quarterly tax filing"]))
    dot = lambda x, y: sum(i * j for i, j in zip(x, y))
    assert dot(a, b) > dot(a, c)
    res = asyncio.run(nli.classify("The budget is 50000 rupees.", "The budget is 100000 rupees."))
    assert res is not None
