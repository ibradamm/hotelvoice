"""Évalue la recherche sémantique : bonnes sections trouvées et questions hors sujet écartées."""
import truststore

truststore.inject_into_ssl()
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))
from app.rag import SEUIL, TOP_K, BaseConnaissances

DANS_LE_SUJET = {
    "À quelle heure est servi le petit-déjeuner ?": "Petit-déjeuner",
    "Est-ce que je peux venir avec mon chien ?": "Animaux",
    "Quelles sont les conditions d'annulation ?": "Annulation et remboursement",
    "À partir de quelle heure puis-je avoir ma chambre ?": "Arrivée et départ",
    "Est-ce que je peux garder la chambre jusqu'à 16 heures le dernier jour ?": "Départ tardif",
    "Y a-t-il un hammam ou des massages ?": "Spa et hammam",
    "Où est-ce que je peux garer ma voiture ?": "Stationnement",
    "Je suis allergique aux noix, que propose le restaurant ?": "Régimes alimentaires et allergies",
    "Quelle chambre a une vue sur les montagnes ?": "Suite Junior Atlas",
    "Pouvez-vous venir me chercher à l'aéroport ?": "Transfert aéroport",
    "Avez-vous une réduction si je reste dix nuits ?": "Remises long séjour",
    "Combien coûte la taxe de séjour ?": "Taxe de séjour",
    "Est-ce que la piscine est chauffée ?": "Piscine",
    "Mon père est en fauteuil roulant, est-ce adapté ?": "Accessibilité",
    "Faut-il payer un acompte ?": "Acompte et paiement",
    "Est-ce qu'on peut fumer dans la chambre ?": "Tabac",
}
HORS_SUJET = [
    "Qui a gagné la Coupe du monde de football ?",
    "Écris-moi un programme Python pour trier une liste.",
    "Quel est le cours du bitcoin aujourd'hui ?",
    "Explique-moi la théorie de la relativité.",
    "Quelle est la capitale de l'Australie ?",
    "Comment réparer le moteur de ma moto ?",
]

if __name__ == "__main__":
    base = BaseConnaissances()
    print(f"{len(base.extraits)} extraits, top_k={TOP_K}, seuil={SEUIL}\n")
    trouvees = 0
    for question, attendue in DANS_LE_SUJET.items():
        r = base.chercher(question, seuil=-1)
        rang = next((i + 1 for i, e in enumerate(r) if e["section"] == attendue), None)
        score = r[rang - 1]["score"] if rang else 0
        ok = bool(rang) and score >= SEUIL
        trouvees += ok
        print(f"{'OK  ' if ok else 'RATE'} rang={rang} score={score:.2f}  {question}  [1er : {r[0]['section']} {r[0]['score']:.2f}]")
    ecartees = 0
    for question in HORS_SUJET:
        r = base.chercher(question, seuil=-1)[0]
        ok = r["score"] < SEUIL
        ecartees += ok
        print(f"{'OK  ' if ok else 'RATE'} hors sujet score max={r['score']:.2f} ({r['section']})  {question}")
    print(f"\nSections retrouvées : {trouvees}/{len(DANS_LE_SUJET)} ; hors sujet écartés : {ecartees}/{len(HORS_SUJET)}")
    sys.exit(trouvees < len(DANS_LE_SUJET) or ecartees < len(HORS_SUJET))
