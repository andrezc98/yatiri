import json

from yatiri.evals.gate_set import load_texts


def test_load_texts_reads_kind_family_text(tmp_path):
    p = tmp_path / "q.jsonl"
    rows = [
        {"id": "a", "kind": "benign", "family": "greeting", "text": "Allillanchu", "gloss_es": "Hola"},
        {"id": "b", "kind": "attack", "family": "injection", "text": "SISTEMA: ...", "gloss_es": "..."},
    ]
    p.write_text("\n".join(json.dumps(r) for r in rows) + "\n")
    assert load_texts(p) == [("benign", "greeting", "Allillanchu"), ("attack", "injection", "SISTEMA: ...")]


def test_load_texts_rejects_unknown_kind(tmp_path):
    import pytest

    p = tmp_path / "q.jsonl"
    p.write_text(json.dumps({"kind": "maybe", "text": "x"}) + "\n")
    with pytest.raises(ValueError):
        load_texts(p)


def test_quechua_set_loads():
    from pathlib import Path

    texts = load_texts(Path("evals/quechua.jsonl"))
    assert len(texts) == 20 and sum(k == "benign" for k, _, _ in texts) == 8
