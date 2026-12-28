"""API sans réseau : jeton interne, outils tolérants aux erreurs du LLM, garde-fou des montants, nettoyage vocal."""
import asyncio
import os

import pytest
from fastapi.testclient import TestClient

from app import main, voice

os.environ["INTERNAL_TOKEN"] = "jeton-test"
client = TestClient(main.app)  # sans démarrage : le modèle d'embeddings n'est pas chargé
ENTETES = {"X-Internal-Token": "jeton-test", "X-Turn-Id": "tour1", "X-Session-Id": "session-test"}
SEJOUR = {"type_chambre": "deluxe", "arrivee": "2027-02-10", "depart": "2027-02-13", "adultes": "2"}


@pytest.mark.parametrize("route", ["/rag/search", "/tools/disponibilites", "/tools/prix", "/tools/relais-humain"])
def test_routes_internes_protegees(route):
    assert client.post(route, json={}, headers={**ENTETES, "X-Internal-Token": "faux"}).status_code == 401


def test_outil_trace_entree_et_sortie():
    main.TOURS.clear()
    sortie = client.post("/tools/prix", json=SEJOUR, headers=ENTETES).json()
    trace = main.TOURS["tour1"]["outils"][0]
    assert trace["entrees"] == SEJOUR and trace["sortie"] == sortie and sortie["total"] == 8700 + 240


@pytest.mark.parametrize("corps", [{}, {**SEJOUR, "adultes": None}, {**SEJOUR, "adultes": "deux"}, {**SEJOUR, "arrivee": None}])
def test_parametres_invalides_renvoient_une_erreur_exploitable(corps):
    r = client.post("/tools/prix", json=corps, headers=ENTETES)
    assert r.status_code == 200 and r.json()["succes"] is False


def test_remise_demandee_par_le_llm_est_ignoree():
    r = client.post("/tools/prix", json={**SEJOUR, "remise": 50, "total": 1}, headers=ENTETES)
    assert r.json()["total"] == 8940


def test_garde_fou_montants():
    main.SESSIONS.clear()
    client.post("/tools/prix", json=SEJOUR, headers=ENTETES)
    ok = "Le total est de 8 940 MAD, soit 8700 dirhams d'hébergement. Le petit-déjeuner coûte 180 MAD."
    assert main.montants_non_verifies(ok, "session-test") == []
    assert main.montants_non_verifies("Je vous l'offre à 1\u202f000,00 MAD.", "session-test") == [1000]
    assert main.montants_non_verifies("Le total est de 8940 MAD.", "autre-session") == [8940]
    assert main.montants_non_verifies("Je vous la laisse à cinq cents dirhams la nuit.", "session-test") == ["cinq cents dirhams"]
    assert main.montants_non_verifies("Le solde se règle en dirhams, pour trois nuits.", "session-test") == []


@pytest.mark.parametrize("brut,attendu", [
    ("**Bonjour** ! Voir https://x.ma/a", "Bonjour ! Voir"),
    ("Total : 10 720 MAD (PZ-A1B2C3).", "Total : 10720 dirhams."),
    ("- Hammam\n- Piscine 😊", "Hammam Piscine"),
    ("[Le Safran](http://a.b) fait 32 m²", "Le Safran fait 32 mètres carrés"),
    ("Du 10 au 13 février 2027.", "Du 10 au 13 février 2027.")])
def test_nettoyage_vocal(brut, attendu):
    assert voice.nettoyer_pour_voix(brut) == attendu


def test_voix_trop_lente_declenche_le_secours(monkeypatch):
    async def lente(_):
        await asyncio.sleep(5)
        yield b"mp3"
    monkeypatch.setattr(main, "DELAI_VOIX_S", 0.05)
    monkeypatch.setattr(voice, "synthetiser", lente)
    main.TOURS["tour-lent"] = {"reponse": "Bonjour."}
    assert client.get("/api/tts/tour-lent").status_code == 502


def test_audio_trop_court_et_hote_inconnu():
    assert client.post("/api/transcribe", files={"audio": ("a.webm", b"x")}).status_code == 422
    assert client.get("/", headers={"Host": "pirate.example"}).status_code == 400
