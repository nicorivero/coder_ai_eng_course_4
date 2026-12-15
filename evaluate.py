from typing import get_args

from dotenv import load_dotenv
from pydantic import BaseModel, Field, TypeAdapter

from config import configure_logging, get_settings
from ingest import markdown_paths
from rag import Mode, RAGSystem

MODES: tuple[Mode, ...] = get_args(Mode)


class GoldenItem(BaseModel):
    pregunta: str = Field(min_length=1)
    documento_id_esperado: str = Field(min_length=1)  # source file name, e.g. "04_troubleshooting_faq.md"


class Result(BaseModel):
    precision: float
    recall: float
    retrieved: list[str]


def load_golden_set() -> list[GoldenItem]:
    settings = get_settings()
    items = TypeAdapter(list[GoldenItem]).validate_json(settings.golden_set_path.read_text(encoding="utf-8"))
    # Exact names instead of is_file(): Windows paths ignore case, but the metric compares sources by equality.
    sources = {path.name for path in markdown_paths(settings.data_dir)}
    missing = [item.documento_id_esperado for item in items if item.documento_id_esperado not in sources]
    if missing:
        raise ValueError(f"Golden set references documents not in {settings.data_dir}: {missing}")
    return items


def score(sources: list[str], expected: str, k: int) -> tuple[float, float]:
    """Precision@k: share of the k results from the expected file. Recall@k: 1 if any result comes from it."""
    hits = sum(source == expected for source in sources[:k])
    return hits / k, float(hits > 0)


def evaluate(rag: RAGSystem, items: list[GoldenItem]) -> dict[Mode, list[Result]]:
    results: dict[Mode, list[Result]] = {mode: [] for mode in MODES}
    for item in items:
        for mode in MODES:
            docs = rag.retrieve(item.pregunta, mode=mode)
            precision, recall = score([doc.metadata["source"] for doc in docs], item.documento_id_esperado, rag.k)
            results[mode].append(Result(precision=precision, recall=recall, retrieved=[doc.metadata["id"] for doc in docs]))
    return results


def _mean(values: list[float]) -> float:
    return sum(values) / len(values) if values else 0.0


def print_report(items: list[GoldenItem], results: dict[Mode, list[Result]], k: int) -> None:
    print(f"\n=== Evaluación de recuperación (k={k}, {len(items)} preguntas) ===")
    for i, item in enumerate(items):
        print(f"\n[{i + 1}] {item.pregunta}\n    esperado: {item.documento_id_esperado}")
        for mode in MODES:
            r = results[mode][i]
            print(f"    {mode:<7} P@{k}={r.precision:.2f}  R@{k}={r.recall:.0f}  {r.retrieved}")

    print(f"\n=== Promedios ===\n{'modo':<8}{f'Precision@{k}':>14}{f'Recall@{k}':>12}")
    means = {mode: (_mean([r.precision for r in results[mode]]), _mean([r.recall for r in results[mode]])) for mode in MODES}
    for mode, (precision, recall) in means.items():
        print(f"{mode:<8}{precision:>14.2f}{recall:>12.2f}")

    # Rounded so means that are equal on paper (0.2+0.4 vs 0.6) tie despite float error.
    rounded = {mode: (round(precision, 6), round(recall, 6)) for mode, (precision, recall) in means.items()}
    top = max(rounded.values())
    best = ", ".join(mode for mode in MODES if rounded[mode] == top)
    precision, recall = means["hybrid"]
    print(
        f"\nResumen: la búsqueda híbrida obtuvo Precision@{k}={precision:.2f} y Recall@{k}={recall:.2f}; "
        f"mejor resultado (precision, recall): {best}."
    )


def main() -> None:
    load_dotenv()
    configure_logging()
    items = load_golden_set()
    rag = RAGSystem()
    print_report(items, evaluate(rag, items), rag.k)


if __name__ == "__main__":
    main()
