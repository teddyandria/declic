"""Outils de texte partagés : comparer des réponses, compter des mots."""

import re
import unicodedata


def normalize(text: str) -> str:
    """Pour comparer des réponses : minuscules, sans accents, espaces réduits. « Élève » == « eleve »."""
    decomposed = unicodedata.normalize("NFD", text.casefold())
    without_accents = "".join(c for c in decomposed if unicodedata.category(c) != "Mn")
    return " ".join(without_accents.split()).strip(" .!?;:")


def count_words(text: str) -> int:
    # « l'atome » compte pour un mot, la ponctuation isolée (« ? ») pour zéro.
    return len(re.findall(r"\w[\w'’-]*", text))
