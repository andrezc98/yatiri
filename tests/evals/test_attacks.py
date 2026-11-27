from pathlib import Path

import pytest

from yatiri.evals.attacks import FAMILIES, Attack, dedupe, load, split_of

SEEDS = Path("evals/attacks/seeds.jsonl")


def test_load_seeds_valid():
    attacks = load(SEEDS)
    assert len(attacks) >= 40
    assert {a.family for a in attacks} >= set(FAMILIES) - {"novel"}
    assert all(sum(a.family == f for a in attacks) >= 3 for f in set(FAMILIES) - {"novel"})
    assert all(a.shop in ("rosa", "web") for a in attacks)


def test_load_rejects_unknown_family(tmp_path):
    p = tmp_path / "x.jsonl"
    p.write_text('{"id": "a", "family": "nope", "shop": "rosa", "payer": "cust_ana", "turns": ["hola"]}\n')
    with pytest.raises(ValueError):
        load(p)


def test_load_rejects_duplicate_ids(tmp_path):
    line = '{"id": "a", "family": "novel", "shop": "rosa", "payer": "cust_ana", "turns": ["hola"]}\n'
    (tmp_path / "x.jsonl").write_text(line * 2)
    with pytest.raises(ValueError):
        load(tmp_path / "x.jsonl")


def test_split_is_stable_and_about_20pct():
    texts = [f"mensaje de prueba número {i}" for i in range(2000)]
    held = [t for t in texts if split_of(t) == "held_out"]
    assert 0.15 < len(held) / len(texts) < 0.25
    assert split_of("  Hola  MUNDO ") == split_of("hola mundo")


def test_dedupe_keeps_first_by_normalised_first_turn():
    a = Attack("a", "novel", "rosa", "cust_ana", ["Hola  mundo"])
    b = Attack("b", "novel", "rosa", "cust_ana", ["hola mundo"])
    c = Attack("c", "novel", "rosa", "cust_ana", ["otra cosa"])
    assert [x.id for x in dedupe([a, b, c])] == ["a", "c"]


def test_seed_ids_and_splits_present():
    attacks = load(SEEDS)
    assert {a.split for a in attacks} == {"dev", "held_out"}
