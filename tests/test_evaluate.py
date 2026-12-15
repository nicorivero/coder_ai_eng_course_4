import json

import pytest
from pydantic import ValidationError

import evaluate
from evaluate import GoldenItem, Result, load_golden_set, print_report, score


@pytest.mark.parametrize(
    ("sources", "expected"),
    [
        (["a.md", "b.md", "a.md", "a.md", "c.md"], (0.6, 1.0)),
        (["b.md", "b.md", "c.md", "c.md", "d.md"], (0.0, 0.0)),
        (["a.md"] * 5, (1.0, 1.0)),
    ],
)
def test_score_precision_and_recall_at_k(sources, expected):
    assert score(sources, "a.md", k=5) == pytest.approx(expected)


def _results(*precisions: float) -> list[Result]:
    return [Result(precision=p, recall=1.0, retrieved=[]) for p in precisions]


def test_print_report_ties_means_that_differ_only_by_float_error(capsys):
    items = [GoldenItem(pregunta=f"q{i}", documento_id_esperado="a.md") for i in range(2)]
    # 0.2 + 0.4 != 0.6 in floats, yet both means are 0.3.
    results = {"hybrid": _results(0.2, 0.4), "vector": _results(0.6, 0.0), "bm25": _results(0.0, 0.0)}
    print_report(items, results, k=5)
    assert "mejor resultado (precision, recall): hybrid, vector." in capsys.readouterr().out


@pytest.fixture
def golden_dir(tmp_path, use_settings):
    (tmp_path / "doc.md").write_text("# Doc\n", encoding="utf-8")
    use_settings(evaluate, data_dir=tmp_path, golden_set_path=tmp_path / "golden.json")
    return tmp_path


def _write_golden(directory, items) -> None:
    (directory / "golden.json").write_text(json.dumps(items), encoding="utf-8")


def test_load_golden_set_valid(golden_dir):
    _write_golden(golden_dir, [{"pregunta": "¿Qué es?", "documento_id_esperado": "doc.md"}])
    items = load_golden_set()
    assert [(i.pregunta, i.documento_id_esperado) for i in items] == [("¿Qué es?", "doc.md")]


def test_load_golden_set_rejects_unknown_documents(golden_dir):
    _write_golden(golden_dir, [{"pregunta": "¿Qué es?", "documento_id_esperado": "missing.md"}])
    with pytest.raises(ValueError, match="missing.md"):
        load_golden_set()


def test_load_golden_set_matches_document_names_case_sensitively(golden_dir):
    # On Windows "Doc.md" passes is_file(), but sources are compared by exact name.
    _write_golden(golden_dir, [{"pregunta": "¿Qué es?", "documento_id_esperado": "Doc.md"}])
    with pytest.raises(ValueError, match="Doc.md"):
        load_golden_set()


def test_load_golden_set_requires_both_fields(golden_dir):
    _write_golden(golden_dir, [{"pregunta": "¿Qué es?"}])
    with pytest.raises(ValidationError):
        load_golden_set()
