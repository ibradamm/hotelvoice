"""Outils métier : disponibilités et devis. Tous les montants sont calculés ici, jamais par le LLM."""
import json
import secrets
import unicodedata
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

DATA = Path(__file__).parent.parent / "data"
HOTEL = json.loads((DATA / "hotel.json").read_text(encoding="utf-8"))
RESERVATIONS = json.loads((DATA / "reservations.json").read_text(encoding="utf-8"))
MAX_NUITS = 30


class ErreurMetier(ValueError):
    """Demande refusée par une règle de l'hôtel ; le message est destiné au client."""


def aujourd_hui() -> date:
    return datetime.now(ZoneInfo("Africa/Casablanca")).date()


def _date(valeur: str) -> date:
    try:
        return date.fromisoformat(str(valeur).strip())
    except ValueError:
        raise ErreurMetier("Date invalide ou manquante : demander les dates d'arrivée et de départ au client.")


def valider_dates(arrivee: str, depart: str) -> list[date]:
    """Contrôle les dates et renvoie la liste des nuits du séjour."""
    debut, fin = _date(arrivee), _date(depart)
    if debut < aujourd_hui():
        raise ErreurMetier("La date d'arrivée est déjà passée.")
    if fin <= debut:
        raise ErreurMetier("La date de départ doit être après la date d'arrivée.")
    if fin > date.fromisoformat(HOTEL["calendrier_ouvert_jusqu_au"]):
        raise ErreurMetier("Le calendrier de réservation n'est pas encore ouvert à ces dates.")
    if (fin - debut).days > MAX_NUITS:
        raise ErreurMetier(f"Séjour du {debut} au {fin} : {(fin - debut).days} nuits. Si le client a demandé d'autres dates, "
                           f"rappeler l'outil avec les bonnes. Sinon, au-delà de {MAX_NUITS} nuits, l'orienter vers la réception.")
    return [debut + timedelta(days=i) for i in range((fin - debut).days)]


def identifier_chambre(valeur: str) -> str:
    """Accepte « Suite Royale », « suite_royale », « royale »..."""
    texte = unicodedata.normalize("NFKD", str(valeur)).encode("ascii", "ignore").decode().lower()
    for cle in HOTEL["chambres"]:
        if cle.split("_")[-1] in texte:
            return cle
    raise ErreurMetier("Type de chambre inconnu. Choix possibles : "
                       + ", ".join(c["nom"] for c in HOTEL["chambres"].values()) + ".")


def unites_libres(chambre: str, nuits: list[date]) -> int:
    """Nombre d'unités libres sur TOUTES les nuits du séjour."""
    total = HOTEL["chambres"][chambre]["unites"]
    def occupees(nuit):
        return sum(r["unites"] for r in RESERVATIONS if r["chambre"] == chambre
                   and date.fromisoformat(r["arrivee"]) <= nuit < date.fromisoformat(r["depart"]))
    return max(0, min(total - occupees(n) for n in nuits))


def verifier_disponibilites(arrivee: str, depart: str, personnes: int) -> dict:
    nuits = valider_dates(arrivee, depart)
    if personnes < 1:
        raise ErreurMetier("Indiquer au moins une personne.")
    capacite_max = max(c["capacite"] for c in HOTEL["chambres"].values())
    if personnes > capacite_max:
        raise ErreurMetier(f"Une chambre accueille au maximum {capacite_max} personnes. "
                           "Pour un groupe, orienter le client vers la réception.")
    chambres = []
    for cle, c in HOTEL["chambres"].items():
        libres = unites_libres(cle, nuits)
        chambres.append({"type_chambre": cle, "nom": c["nom"], "capacite": c["capacite"],
                         "unites_libres": libres,
                         "disponible": libres > 0 and c["capacite"] >= personnes})
    return {"arrivee": arrivee, "depart": depart, "nuits": len(nuits), "personnes": personnes,
            "chambres": chambres}


def saison(nuit: date) -> tuple[str, float]:
    jour = nuit.strftime("%m-%d")
    for s in HOTEL["saisons"]:
        if s["debut"] <= jour <= s["fin"]:
            return s["nom"], s["coefficient"]
    return "moyenne", 1.0


def calculer_prix_sejour(type_chambre: str, arrivee: str, depart: str, adultes: int, enfants: int = 0,
                         petit_dejeuner: bool = False, trajets_transfert: int = 0) -> dict:
    nuits = valider_dates(arrivee, depart)
    cle = identifier_chambre(type_chambre)
    chambre, options = HOTEL["chambres"][cle], HOTEL["options"]
    if adultes < 1 or enfants < 0:
        raise ErreurMetier("Il faut au moins un adulte.")
    if adultes + enfants > chambre["capacite"]:
        raise ErreurMetier(f"{chambre['nom']} accueille au maximum {chambre['capacite']} personnes.")
    if not 0 <= trajets_transfert <= 2:
        raise ErreurMetier("Le transfert aéroport se réserve pour un ou deux trajets.")
    if unites_libres(cle, nuits) == 0:
        raise ErreurMetier(f"{chambre['nom']} est complète à ces dates. Proposer une autre chambre ou d'autres dates.")

    lignes, par_saison = [], {}
    for nuit in nuits:
        nom, coefficient = saison(nuit)
        prix = round(chambre["tarif_base"] * coefficient)
        par_saison.setdefault((nom, prix), 0)
        par_saison[(nom, prix)] += 1
    for (nom, prix), n in par_saison.items():
        lignes.append({"libelle": f"{n} nuit{'s' if n > 1 else ''} x {prix} MAD, {nom} saison", "montant": n * prix})
    hebergement = sum(l["montant"] for l in lignes)

    pourcentage = next((r["pourcentage"] for r in HOTEL["remises_long_sejour"] if len(nuits) >= r["nuits_min"]), 0)
    if pourcentage:
        lignes.append({"libelle": f"Remise long séjour {pourcentage} %", "montant": -round(hebergement * pourcentage / 100)})
    if petit_dejeuner:
        prix_jour = adultes * options["petit_dejeuner_adulte"] + enfants * options["petit_dejeuner_enfant"]
        lignes.append({"libelle": "Petit-déjeuner", "montant": prix_jour * len(nuits)})
    if trajets_transfert:
        lignes.append({"libelle": f"Transfert aéroport x {trajets_transfert}",
                       "montant": trajets_transfert * options["transfert_aeroport_trajet"]})
    lignes.append({"libelle": "Taxe de séjour", "montant": adultes * len(nuits) * HOTEL["taxe_sejour_adulte_nuit"]})

    return {"devis": f"PZ-{secrets.token_hex(3).upper()}", "chambre": chambre["nom"],
            "arrivee": arrivee, "depart": depart, "nuits": len(nuits), "adultes": adultes, "enfants": enfants,
            "lignes": lignes, "total": sum(l["montant"] for l in lignes), "devise": HOTEL["devise"],
            "validite_heures": HOTEL["validite_devis_heures"]}


def texte_devis(d: dict) -> str:
    """Contenu du QR code : lisible hors ligne sur n'importe quel téléphone."""
    fr = lambda s: date.fromisoformat(s).strftime("%d/%m/%Y")
    lignes = [f"PALAIS ZAFIR - Devis {d['devis']}", d["chambre"],
              f"Du {fr(d['arrivee'])} au {fr(d['depart'])} ({d['nuits']} nuits)",
              f"{d['adultes']} adulte(s), {d['enfants']} enfant(s)"]
    lignes += [f"- {l['libelle']} : {l['montant']} MAD" for l in d["lignes"]]
    lignes += [f"TOTAL : {d['total']} MAD", f"Valable {d['validite_heures']} h - hotel fictif, sans valeur contractuelle"]
    return "\n".join(lignes)
