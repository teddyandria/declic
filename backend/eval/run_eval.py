"""Génère les cartes des leçons de référence et écrit un rapport lisible par leçon dans eval/out/.

À relancer après chaque changement de prompt ou de modèle, puis comparer avec `git diff eval/out/`.
Mesure aussi la latence et le coût de chaque génération (résumé en fin de sortie).

    uv run python eval/run_eval.py             # 1 génération par leçon
    uv run python eval/run_eval.py --runs 3    # 3 générations par leçon : chiffres plus stables
    uv run python eval/run_eval.py --model gpt-4o-mini   # comparer un autre modèle (format LiteLLM)
"""

import argparse
import statistics
import sys
from collections import Counter
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))  # pour importer app/

from app.config import settings  # noqa: E402
from app.generate import MAX_CARDS, CardDraft, DeckCall, clean_card, is_grounded, request_deck_measured  # noqa: E402
from app.text import count_words  # noqa: E402

EVAL_DIR = Path(__file__).resolve().parent
LESSONS_DIR = EVAL_DIR / "lessons"
OUT_DIR = EVAL_DIR / "out"

def format_card(index: int, card: CardDraft) -> str:
    lines = [f"{index}. **[{card.type}]** {card.question} _({count_words(card.question)} mots)_"]
    if card.choices:
        lines.append("   - Choix : " + " · ".join(f"**{c}**" if c == card.answer else c for c in card.choices))
    lines.append(f"   - Réponse : {card.answer}")
    lines.append(f"   - Explication : {card.explanation}")
    return "\n".join(lines)


def evaluate(lesson_path: Path) -> tuple[int, int, DeckCall]:
    """Écrit eval/out/<leçon>.md et renvoie (cartes gardées, cartes hors leçon, appel mesuré)."""
    text = lesson_path.read_text(encoding="utf-8")
    call = request_deck_measured(text)
    deck = call.deck

    kept: list[CardDraft] = []
    rejected: list[CardDraft] = []
    ungrounded: list[CardDraft] = []
    for draft in deck.cards:
        card = clean_card(draft)
        if card is None:
            rejected.append(draft)
        elif not is_grounded(card, text):
            ungrounded.append(card)
            print(f"  hors leçon ? {card.question} → {card.answer}")
        else:
            kept.append(card)
    kept = kept[:MAX_CARDS]
    types = Counter(card.type for card in kept)

    report = [
        f"# {text.splitlines()[0]}",
        "",
        f"- Modèle : `{call.model}` — {date.today().isoformat()}",
        f"- Génération : {call.seconds:.1f} s · {call.input_tokens} + {call.output_tokens} tokens · {call.cost_usd:.5f} $",
        f"- Cartes gardées : **{len(kept)}** / {len(deck.cards)} générées",
        f"- Types : qcm {types['qcm']} · vrai_faux {types['vrai_faux']} · trou {types['trou']}",
        "",
        "## Cartes",
        "",
        *(format_card(i, card) for i, card in enumerate(kept, 1)),
    ]
    if rejected:
        report += ["", "## Écartées par la validation", "", *(format_card(i, c) for i, c in enumerate(rejected, 1))]
    if ungrounded:
        report += ["", "## Écartées par le garde-fou : réponse absente de la leçon", "",
                   *(format_card(i, c) for i, c in enumerate(ungrounded, 1))]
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
    return len(kept), len(ungrounded), call


def print_summary(calls: list[DeckCall], kept_counts: list[int], ungrounded: int) -> None:
    seconds = sorted(c.seconds for c in calls)
    p95 = seconds[min(len(seconds) - 1, round(0.95 * (len(seconds) - 1)))]
    print(f"\n── Coût et latence ({len(calls)} générations, modèle {settings.llm_model}) ──")
    print(f"Latence   : médiane {statistics.median(seconds):.1f} s · moyenne {statistics.mean(seconds):.1f} s"
          f" · p95 {p95:.1f} s · max {seconds[-1]:.1f} s")
    print(f"Tokens    : {statistics.mean(c.input_tokens for c in calls):.0f} en entrée"
          f" · {statistics.mean(c.output_tokens for c in calls):.0f} en sortie (moyenne par leçon)")
    print(f"Qualité   : {statistics.mean(kept_counts):.1f} cartes valides sur {MAX_CARDS} (moyenne par leçon)")
    generated = sum(len(c.deck.cards) for c in calls)
    print(f"Hors leçon: {ungrounded} cartes écartées par le garde-fou sur {generated} générées"
          f" ({100 * ungrounded / generated:.0f} %)")
    mean = statistics.mean(c.cost_usd for c in calls)
    print(f"Coût      : {mean:.5f} $ par leçon · {mean * 1000:.2f} $ pour 1 000 leçons")
    # OpenAI renvoie le nom daté (« gpt-4.1-mini-2025-04-14 ») : on compare le début.
    fallback = Counter(c.model for c in calls if not c.model.startswith(settings.llm_model.split("/")[-1]))
    if fallback:
        print(f"Secours   : {sum(fallback.values())} réponse(s) venue(s) de {dict(fallback)}")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--runs", type=int, default=1, help="générations par leçon (le rapport garde la dernière)")
    parser.add_argument("--model", help="modèle à tester à la place de LLM_MODEL")
    args = parser.parse_args()
    if args.model:
        settings.llm_model = args.model

    OUT_DIR.mkdir(exist_ok=True)
    calls: list[DeckCall] = []
    kept_counts: list[int] = []
    ungrounded_total = 0
    for lesson_path in sorted(LESSONS_DIR.glob("*.txt")):
        for _ in range(args.runs):
            kept, ungrounded, call = evaluate(lesson_path)
            ungrounded_total += ungrounded
            calls.append(call)
            kept_counts.append(kept)
            print(f"{lesson_path.stem:32} {kept:2} cartes gardées / {len(call.deck.cards)} générées"
                  f" · {call.seconds:4.1f} s · {call.input_tokens} + {call.output_tokens} tokens")
    print_summary(calls, kept_counts, ungrounded_total)
    print(f"\nRapports dans {OUT_DIR.relative_to(Path.cwd()) if OUT_DIR.is_relative_to(Path.cwd()) else OUT_DIR}")


if __name__ == "__main__":
    main()
