"""Génère les cartes des leçons de référence, écrit un rapport par leçon dans eval/out/
et affiche latence, coût et qualité. À relancer après chaque changement de prompt ou de modèle.

    uv run python eval/run_eval.py
    uv run python eval/run_eval.py --runs 3 --model gpt-4o-mini
"""

import argparse
import statistics
import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))  # pour importer app/

from app.config import settings  # noqa: E402
from app.generate import MAX_CARDS, CardDraft, DeckCall, clean_card, is_grounded, request_deck  # noqa: E402

EVAL_DIR = Path(__file__).resolve().parent
LESSONS_DIR = EVAL_DIR / "lessons"
OUT_DIR = EVAL_DIR / "out"


def format_cards(title: str, cards: list[CardDraft]) -> list[str]:
    lines = ["", f"## {title}", ""]
    for i, card in enumerate(cards, 1):
        lines.append(f"{i}. **[{card.type}]** {card.question}")
        if card.choices:
            lines.append("   - Choix : " + " · ".join(card.choices))
        lines.append(f"   - Réponse : {card.answer}")
        lines.append(f"   - Explication : {card.explanation}")
    return lines


def evaluate(lesson_path: Path) -> tuple[DeckCall, int, int]:
    """Écrit eval/out/<leçon>.md. Renvoie l'appel, le nombre de cartes gardées et hors leçon."""
    text = lesson_path.read_text(encoding="utf-8")
    call = request_deck(text)

    kept: list[CardDraft] = []
    invalid: list[CardDraft] = []
    ungrounded: list[CardDraft] = []
    for draft in call.deck.cards:
        card = clean_card(draft)
        if card is None:
            invalid.append(draft)
        elif not is_grounded(card, text):
            ungrounded.append(card)
            print(f"  hors leçon : {card.question} → {card.answer}")
        else:
            kept.append(card)
    kept = kept[:MAX_CARDS]

    report = [
        f"# {text.splitlines()[0]}",
        "",
        f"- `{call.model}` — {date.today()} — {call.seconds:.1f} s — {call.cost_usd:.5f} $",
        f"- Cartes gardées : **{len(kept)}** / {len(call.deck.cards)} générées",
        *format_cards("Cartes", kept),
        *format_cards("Écartées : format", invalid),
        *format_cards("Écartées : réponse absente de la leçon", ungrounded),
    ]
    (OUT_DIR / f"{lesson_path.stem}.md").write_text("\n".join(report) + "\n", encoding="utf-8")
    return call, len(kept), len(ungrounded)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--runs", type=int, default=1, help="générations par leçon")
    parser.add_argument("--model", help="modèle à tester à la place de LLM_MODEL")
    args = parser.parse_args()
    if args.model:
        settings.llm_model = args.model

    OUT_DIR.mkdir(exist_ok=True)
    calls: list[DeckCall] = []
    kept_counts: list[int] = []
    ungrounded = 0
    for lesson_path in sorted(LESSONS_DIR.glob("*.txt")):
        for _ in range(args.runs):
            call, kept, rejected = evaluate(lesson_path)
            calls.append(call)
            kept_counts.append(kept)
            ungrounded += rejected
            print(f"{lesson_path.stem:32} {kept:2} cartes · {call.seconds:4.1f} s · {call.model}")

    seconds = [c.seconds for c in calls]
    cost = statistics.mean(c.cost_usd for c in calls)
    generated = sum(len(c.deck.cards) for c in calls)
    fallbacks = sum(not c.model.startswith(settings.llm_model.split("/")[-1]) for c in calls)
    print(f"\n{len(calls)} générations avec {settings.llm_model}")
    print(f"Latence    : médiane {statistics.median(seconds):.1f} s · max {max(seconds):.1f} s")
    print(f"Coût       : {cost:.5f} $ par leçon · {cost * 1000:.2f} $ pour 1 000 leçons")
    print(f"Qualité    : {statistics.mean(kept_counts):.1f} cartes valides sur {MAX_CARDS}")
    print(f"Hors leçon : {ungrounded} cartes écartées sur {generated}")
    print(f"Secours    : {fallbacks} réponse(s)")


if __name__ == "__main__":
    main()
