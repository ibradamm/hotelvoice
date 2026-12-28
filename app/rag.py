"""RAG : découpage des documents, embeddings locaux et recherche sémantique par similarité cosinus."""
import os
import re
from pathlib import Path

# Le transport « xet » de Hugging Face ignore les certificats de Windows et se bloque derrière un antivirus.
os.environ.setdefault("HF_HUB_DISABLE_XET", "1")

import numpy as np
from fastembed import TextEmbedding

RACINE = Path(__file__).parent.parent
MODELE = "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"
TAILLE_MAX = 450   # caractères : le modèle lit au plus 128 tokens
TOP_K = 4
SEUIL = 0.30       # entre le pire bon extrait et le meilleur hors sujet, voir scripts/evaluer_rag.py


def decouper(dossier: Path = RACINE / "data" / "documents") -> list[dict]:
    """Une section Markdown = un extrait ; une section trop longue est coupée entre deux phrases."""
    extraits = []
    for fichier in sorted(dossier.glob("*.md")):
        for bloc in re.split(r"^## ", fichier.read_text(encoding="utf-8"), flags=re.M)[1:]:
            titre, texte = bloc.split("\n", 1)
            morceau = ""
            for phrase in re.split(r"(?<=[.!?])\s+", " ".join(texte.split())):
                if morceau and len(morceau) + len(phrase) > TAILLE_MAX:
                    extraits.append({"source": fichier.name, "section": titre.strip(), "texte": morceau})
                    morceau = ""
                morceau = f"{morceau} {phrase}".strip()
            if morceau:
                extraits.append({"source": fichier.name, "section": titre.strip(), "texte": morceau})
    return extraits


class BaseConnaissances:
    def __init__(self):
        self.modele = TextEmbedding(MODELE, cache_dir=str(RACINE / ".models"))
        self.extraits = decouper()
        self.vecteurs = self._encoder([f"{e['section']} : {e['texte']}" for e in self.extraits])

    def _encoder(self, textes: list[str]) -> np.ndarray:
        v = np.array(list(self.modele.embed(textes)))
        return v / np.linalg.norm(v, axis=1, keepdims=True)

    def chercher(self, question: str, precedente: str = "", top_k: int = TOP_K, seuil: float = SEUIL) -> list[dict]:
        """Vecteurs normalisés : le produit scalaire est la similarité cosinus.

        « Et pour les enfants ? » n'a de sens qu'avec la question précédente : on cherche alors avec
        la question seule ET avec les deux réunies, et chaque extrait garde son meilleur score."""
        requetes = [question]
        if precedente and len(question.split()) <= 6:
            requetes.append(f"{precedente} {question}")
        scores = (self.vecteurs @ self._encoder(requetes).T).max(axis=1)
        meilleurs = np.argsort(scores)[::-1][:top_k]
        return [{**self.extraits[i], "score": round(float(scores[i]), 3)} for i in meilleurs if scores[i] >= seuil]
