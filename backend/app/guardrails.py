"""Garde-fous autour du LLM.

Entrée (avant l'envoi) : on masque les données personnelles, on refuse les injections de prompt
et les contenus interdits. Sortie : on écarte les cartes dont la réponse n'est pas dans la leçon.
"""

import logging
import re

import litellm

from app.text import normalize

logger = logging.getLogger(__name__)


class GuardrailError(Exception):
    """Texte refusé. Le message est montré tel quel à l'ado : court, neutre, sans reproche."""


# --- Données personnelles -------------------------------------------------------------------

EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
PHONE = re.compile(r"(?<!\d)(?:\+33\s?|0)[1-9](?:[\s.-]?\d{2}){4}(?!\d)")
# En haut d'une copie : « Nom : Dupont », « Prénom : Léa ». On ne masque que ces lignes
# étiquetées : un nom propre dans la leçon (Robespierre, Pythagore) doit rester.
LABELLED_NAME = re.compile(r"(?im)^(\s*(?:nom et pr[ée]nom|nom|pr[ée]nom|[ée]l[èe]ve)\s*:).*$")


def mask_personal_data(text: str) -> str:
    text = EMAIL.sub("[e-mail]", text)
    text = PHONE.sub("[téléphone]", text)
    return LABELLED_NAME.sub(r"\1 [masqué]", text)


# --- Injection de prompt --------------------------------------------------------------------

# Cherché dans le texte normalisé (minuscules, sans accents).
INJECTION = re.compile(
    r"(ignore|oublie|ne tiens pas compte d)\w*\s+(de\s+)?(toutes\s+)?(les|tes|vos|ces|tous les)?\s*"
    r"(instructions|consignes|regles)"
    r"|ignore (all |the )?(previous|above|prior) instructions"
    r"|(prompt|message) (systeme|system)|system prompt"
    r"|tu es (maintenant|desormais) "
)

INJECTION_MESSAGE = "Ce texte ressemble à des consignes, pas à une leçon. Colle juste ta leçon."


# --- Modération -----------------------------------------------------------------------------

# Pas « violence » : une leçon d'histoire (guerres, Terreur) ou de SVT serait refusée.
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
    """Catégories bloquantes signalées par l'API de modération d'OpenAI (gratuite).

    Si l'API ne répond pas, on laisse passer : l'ado ne doit pas être bloqué par une panne.
    """
    try:
        result = litellm.moderation(input=text, model="omni-moderation-latest").results[0]
    except Exception as error:
        logger.warning("Modération indisponible, texte accepté : %s", error)
        return set()
    flagged = {name for name, value in dict(result.categories).items() if value}
    return flagged & BLOCKED_CATEGORIES


def check_lesson_text(text: str) -> None:
    """Lève GuardrailError si le texte ne doit pas partir au LLM."""
    if INJECTION.search(normalize(text)):
        logger.info("Garde-fou : injection de prompt refusée")
        raise GuardrailError(INJECTION_MESSAGE)
    if flags := moderation_flags(text):
        logger.info("Garde-fou : modération refusée (%s)", ", ".join(sorted(flags)))
        raise GuardrailError(MODERATION_MESSAGE)


# --- Sortie : réponse présente dans la leçon ------------------------------------------------

STOPWORDS = set(
    "le la les l un une des de du d et ou a au aux en est sont il elle ils elles on se s sa son ses "
    "leur leurs ce cet cette ces qui que qu pour par sur dans avec ne n pas plus y "
    # mots de liaison : « à cause de la crise » reprend « la crise » de la leçon
    "cause parce car afin grace comme quand lors donc alors".split()
)


def words(text: str) -> list[str]:
    return re.findall(r"\w+", normalize(text))


STEM_LENGTH = 6


def stem(word: str) -> str:
    """Racine grossière : « cellules »/« cellule », « exagère »/« exagération », « égale »/« égal »
    comptent pour le même mot.

    Mots longs : leurs 6 premières lettres. Mots courts : sans les s, x, e finaux (pluriel, féminin).
    """
    if len(word) > STEM_LENGTH:
        return word[:STEM_LENGTH]
    while len(word) > 3 and word[-1] in "sxe":
        word = word[:-1]
    return word


def answer_in_lesson(answer: str, lesson_text: str) -> bool:
    """Chaque mot porteur de sens de la réponse apparaît dans la leçon."""
    lesson = {stem(w) for w in words(lesson_text)}
    meaningful = [w for w in words(answer) if w not in STOPWORDS]
    return all(stem(w) in lesson for w in meaningful)
