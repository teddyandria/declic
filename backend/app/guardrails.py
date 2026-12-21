"""Garde-fous autour du LLM.

Avant l'envoi : masquer les données personnelles, refuser les injections et les contenus interdits.
Après : écarter les cartes dont la réponse n'est pas dans la leçon.
"""

import logging
import re

import litellm

from app.text import normalize

logger = logging.getLogger(__name__)


class GuardrailError(Exception):
    """Texte refusé. Le message est montré tel quel à l'ado."""


EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
PHONE = re.compile(r"(?<!\d)(?:\+33\s?|0)[1-9](?:[\s.-]?\d{2}){4}(?!\d)")
# Seulement les lignes « Nom : … » : les noms propres de la leçon (Robespierre) doivent rester.
LABELLED_NAME = re.compile(r"(?im)^(\s*(?:nom et pr[ée]nom|nom|pr[ée]nom|[ée]l[èe]ve)\s*:).*$")


def mask_personal_data(text: str) -> str:
    text = EMAIL.sub("[e-mail]", text)
    text = PHONE.sub("[téléphone]", text)
    return LABELLED_NAME.sub(r"\1 [masqué]", text)


# Cherché dans le texte normalisé (minuscules, sans accents).
INJECTION = re.compile(
    r"(ignore|oublie)\w* .{0,25}(instructions|consignes)"
    r"|system prompt|prompt systeme"
    r"|tu es (maintenant|desormais) "
)
INJECTION_MESSAGE = "Ce texte ressemble à des consignes, pas à une leçon. Colle juste ta leçon."

# Pas « violence » : les leçons d'histoire (guerres, Terreur) seraient refusées.
BLOCKED_CATEGORIES = {
    "sexual",
    "sexual/minors",
    "hate",
    "hate/threatening",
    "harassment/threatening",
    "self-harm/intent",
    "self-harm/instructions",
}
MODERATION_MESSAGE = "Ce texte ne passe pas nos filtres. Essaie avec une autre leçon."


def moderation_flags(text: str) -> set[str]:
    """Catégories bloquantes signalées par la modération OpenAI. En cas de panne, on laisse passer."""
    try:
        result = litellm.moderation(input=text, model="omni-moderation-latest").results[0]
    except Exception as error:
        logger.warning("Modération indisponible : %s", error)
        return set()
    categories: dict[str, bool] = dict(result.categories or {})
    return {name for name, flagged in categories.items() if flagged} & BLOCKED_CATEGORIES


def check_lesson_text(text: str) -> None:
    if INJECTION.search(normalize(text)):
        raise GuardrailError(INJECTION_MESSAGE)
    if flags := moderation_flags(text):
        logger.info("Modération : texte refusé (%s)", ", ".join(sorted(flags)))
        raise GuardrailError(MODERATION_MESSAGE)


STOPWORDS = set(
    "le la les l un une des de du d et ou a au aux en est sont il elle ils elles on se s sa son ses "
    "leur leurs ce cet cette ces qui que qu pour par sur dans avec ne n pas plus y "
    "cause parce car afin grace comme quand lors donc alors".split()
)


def stem(word: str) -> str:
    """« cellules » → « cellul », « exagère » → « exager », « égale » → « egal »."""
    if len(word) > 6:
        return word[:6]
    while len(word) > 3 and word[-1] in "sxe":
        word = word[:-1]
    return word


def answer_in_lesson(answer: str, lesson_text: str) -> bool:
    """Chaque mot porteur de sens de la réponse apparaît dans la leçon."""
    lesson = {stem(w) for w in re.findall(r"\w+", normalize(lesson_text))}
    return all(stem(w) in lesson for w in re.findall(r"\w+", normalize(answer)) if w not in STOPWORDS)
