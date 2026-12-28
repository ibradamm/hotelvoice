import re

import pytest

from app import hotel


def libres(arrivee, depart, chambre):
    d = hotel.verifier_disponibilites(arrivee, depart, 2)
    return next(c for c in d["chambres"] if c["type_chambre"] == chambre)


def test_disponibilite_partielle_et_complete():
    assert libres("2027-01-15", "2027-01-17", "classique")["unites_libres"] == 2
    assert libres("2027-02-13", "2027-02-14", "suite_royale")["disponible"] is False


def test_jour_de_depart_libere_la_chambre():
    assert libres("2027-02-16", "2027-02-18", "suite_royale")["unites_libres"] == 2
    assert libres("2027-02-10", "2027-02-12", "suite_royale")["unites_libres"] == 2
    assert libres("2027-02-15", "2027-02-17", "suite_royale")["unites_libres"] == 0


def test_capacite_filtre_les_chambres():
    d = hotel.verifier_disponibilites("2027-06-01", "2027-06-03", 4)
    assert [c["type_chambre"] for c in d["chambres"] if c["disponible"]] == ["suite_royale"]


@pytest.mark.parametrize("arrivee,depart", [
    ("2027-01-03", "2027-01-05"), ("2027-02-10", "2027-02-10"), ("2027-02-10", "2027-02-08"),
    ("2028-01-10", "2028-01-12"), ("2027-02-01", "2027-03-20"), ("demain", "2027-02-10"), ("2027-02-30", "2027-03-02")])
def test_dates_refusees(arrivee, depart):
    with pytest.raises(hotel.ErreurMetier):
        hotel.verifier_disponibilites(arrivee, depart, 2)


def test_prix_moyenne_saison_calcule_a_la_main():
    # 3 x 2900 + 3 x 2 x 180 + 2 x 350 + 2 x 3 x 40 = 8700 + 1080 + 700 + 240
    d = hotel.calculer_prix_sejour("deluxe", "2027-02-10", "2027-02-13", 2, 0, True, 2)
    assert d["total"] == 10720


def test_prix_a_cheval_sur_deux_saisons():
    # 13 et 14 mars : 2200 ; 15 et 16 mars : 2750 -> 9900 - 5 % (495) + taxe 320
    d = hotel.calculer_prix_sejour("classique", "2027-03-13", "2027-03-17", 2)
    assert d["total"] == 9900 - 495 + 320


@pytest.mark.parametrize("depart,remise", [("2027-06-04", 0), ("2027-06-05", 5), ("2027-06-08", 10), ("2027-06-15", 15)])
def test_paliers_de_remise(depart, remise):
    d = hotel.calculer_prix_sejour("classique", "2027-06-01", depart, 1)
    montant = sum(-l["montant"] for l in d["lignes"] if l["montant"] < 0)
    assert montant == d["nuits"] * 2200 * remise / 100


def test_basse_saison_et_enfants():
    # 2 x 2465 + 2 x (360 + 90) + 2 x 2 x 40
    assert hotel.calculer_prix_sejour("deluxe", "2027-07-01", "2027-07-03", 2, 1, True)["total"] == 4930 + 900 + 160


def test_devis_refuse_si_complet_ou_trop_de_monde():
    with pytest.raises(hotel.ErreurMetier, match="complète"):
        hotel.calculer_prix_sejour("Suite Royale", "2027-02-12", "2027-02-14", 2)
    with pytest.raises(hotel.ErreurMetier, match="maximum 2"):
        hotel.calculer_prix_sejour("classique", "2027-03-01", "2027-03-03", 3)
    with pytest.raises(hotel.ErreurMetier, match="inconnu"):
        hotel.calculer_prix_sejour("villa", "2027-03-01", "2027-03-03", 2)


def test_documents_coherents_avec_les_donnees():
    texte = (hotel.DATA / "documents" / "02-tarifs.md").read_text(encoding="utf-8")
    montants = {int(m) for m in re.findall(r"(\d+) MAD", texte)}
    h = hotel.HOTEL
    assert montants == ({c["tarif_base"] for c in h["chambres"].values()} | set(h["options"].values())
                        | {h["taxe_sejour_adulte_nuit"]})
    chambres = (hotel.DATA / "documents" / "01-chambres.md").read_text(encoding="utf-8")
    for c in h["chambres"].values():
        section = chambres.split(f"## {c['nom']}\n")[1].split("\n## ")[0]
        assert f"en compte {c['unites']}." in section and f"{c['capacite']} personnes" in section


def test_reservations_ne_depassent_pas_le_nombre_de_chambres():
    for r in hotel.RESERVATIONS:
        assert r["unites"] <= hotel.HOTEL["chambres"][r["chambre"]]["unites"]
