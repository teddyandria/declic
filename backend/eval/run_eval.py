"""Génère les cartes des leçons de référence et écrit un rapport lisible par leçon dans eval/out/.

À relancer après chaque changement de prompt ou de modèle, puis comparer avec `git diff eval/out/`.
Mesure aussi la latence et le coût de chaque génération (résumé en fin de sortie).

    uv run python eval/run_eval.py             # 1 génération par leçon
    uv run python eval/run_eval.py --runs 3    # 3 générations par leçon : chiffres plus stables
"""

import argparse
import statistics
import sys
from collections import Counter
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))  # pour importer app/

from app.config import settings  # noqa: E402
from app.generate import MAX_CARDS, CardDraft, DeckCall, clean_card, count_words, request_deck_measured  # noqa: E402

EVAL_DIR = Path(__file__).resolve().parent
LESSONS_DIR = EVAL_DIR / "lessons"
OUT_DIR = EVAL_DIR / "out"

# Prix OpenAI en $ par million de tokens : (entrée, entrée en cache, sortie).
# À vérifier sur https://openai.com/api/pricing quand on change de modèle.
PRICES_PER_MILLION: dict[str, tuple[float, float, float]] = {
    "gpt-4.1-mini": (0.40, 0.10, 1.60),
    "gpt-4.1-nano": (0.10, 0.025, 0.40),
    "gpt-4.1": (2.00, 0.50, 8.00),
    "gpt-4o-mini": (0.15, 0.075, 0.60),
}


def cost_usd(call: DeckCall) -> float | None:
    prices = PRICES_PER_MILLION.get(settings.llm_model)
    if prices is None:
        return None
    price_in, price_cached, price_out = prices
    uncached = call.input_tokens - call.cached_tokens
    return (uncached * price_in + call.cached_tokens * price_cached + call.output_tokens * price_out) / 1_000_000


def format_card(index: int, card: CardDraft) -> str:
    lines = [f"{index}. **[{card.type}]** {card.question} _({count_words(card.question)} mots)_"]
    if card.choices:
        lines.append("   - Choix : " + " · ".join(f"**{c}**" if c == card.answer else c for c in card.choices))
    lines.append(f"   - Réponse : {card.answer}")
    lines.append(f"   - Explication : {card.explanation}")
    return "\n".join(lines)


def evaluate(lesson_path: Path) -> tuple[int, DeckCall]:
    """Écrit eval/out/<leçon>.md et renvoie (cartes gardées, appel mesuré)."""
    text = lesson_path.read_text(encoding="utf-8")
    call = request_deck_measured(text)
    deck = call.deck

    kept: list[CardDraft] = []
    rejected: list[CardDraft] = []
    for draft in deck.cards:
        card = clean_card(draft)
        if card:
            kept.append(card)
        else:
            rejected.append(draft)
    kept = kept[:MAX_CARDS]
    types = Counter(card.type for card in kept)

    report = [
        f"# {text.splitlines()[0]}",
        "",
        f"- Modèle : `{settings.llm_model}` — {date.today().isoformat()}",
        f"- Cartes gardées : **{len(kept)}** / {len(deck.cards)} générées",
        f"- Types : qcm {types['qcm']} · vrai_faux {types['vrai_faux']} · trou {types['trou']}",
        "",
        "## Cartes",
        "",
        *(format_card(i, card) for i, card in enumerate(kept, 1)),
    ]
    if rejected:
        report += ["", "## Écartées par la validation", "", *(format_card(i, c) for i, c in enumerate(rejected, 1))]
    report += [
        "",
        "## À vérifier à la main",
        "",
        "- [ ] Chaque info est bien dans la leçon (aucune invention)",
        "- [ ] Une seule bonne réponse possible par QCM",
        "- [ ] Questions claires pour un collégien",
        "",
    ]

    (OUT_DIR / f"{lesson_path.stem}.md").write_text("\n".join(report), encoding="utf-8")
    return len(kept), call


def print_summary(calls: list[DeckCall]) -> None:
    seconds = sorted(c.seconds for c in calls)
    p95 = seconds[min(len(seconds) - 1, round(0.95 * (len(seconds) - 1)))]
    print(f"\n── Coût et latence ({len(calls)} générations, modèle {settings.llm_model}) ──")
    print(f"Latence   : médiane {statistics.median(seconds):.1f} s · moyenne {statistics.mean(seconds):.1f} s"
          f" · p95 {p95:.1f} s · max {seconds[-1]:.1f} s")
    print(f"Tokens    : {statistics.mean(c.input_tokens for c in calls):.0f} en entrée"
          f" · {statistics.mean(c.output_tokens for c in calls):.0f} en sortie (moyenne par leçon)")
    costs = [cost for c in calls if (cost := cost_usd(c)) is not None]
    if costs:
        mean = statistics.mean(costs)
        print(f"Coût      : {mean:.5f} $ par leçon · {mean * 1000:.2f} $ pour 1 000 leçons")
    else:
        print(f"Coût      : prix inconnu pour {settings.llm_model}, ajoute-le dans PRICES_PER_MILLION")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--runs", type=int, default=1, help="générations par leçon (le rapport garde la dernière)")
    args = parser.parse_args()

    OUT_DIR.mkdir(exist_ok=True)
    calls: list[DeckCall] = []
    for lesson_path in sorted(LESSONS_DIR.glob("*.txt")):
        for _ in range(args.runs):
            kept, call = evaluate(lesson_path)
            calls.append(call)
            print(f"{lesson_path.stem:32} {kept:2} cartes gardées / {len(call.deck.cards)} générées"
                  f" · {call.seconds:4.1f} s · {call.input_tokens} + {call.output_tokens} tokens")
    print_summary(calls)
    print(f"\nRapports dans {OUT_DIR.relative_to(Path.cwd()) if OUT_DIR.is_relative_to(Path.cwd()) else OUT_DIR}")


if __name__ == "__main__":
    main()
