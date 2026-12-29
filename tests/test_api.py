"""API sans réseau : jeton interne, outils tolérants aux erreurs du LLM, garde-fou des montants, nettoyage vocal."""
import asyncio
import json
import os
import re

import httpx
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
    assert main.montants_non_verifies("Du 10 au 13 février 2027, 8 940 MAD pour 2, 2900 MAD par nuit.", "session-test") == []
    assert main.montants_non_verifies("Cela fait 950 EUR, ou 1000 dollars, ou 3 MAD.", "session-test") == [950, 1000, 3]
    assert main.montants_non_verifies("Je vous fais la nuit à **500** MAD.", "session-test") == [500]
    assert main.montants_non_verifies("Le total est de 8\u2009940 MAD, soit 5\u2009351 MAD.", "session-test") == [5351]
    assert main.montants_non_verifies("Nous acceptons les dirhams et euros.", "session-test") == []
    assert len(main.montants_non_verifies("Disons cinq cents dollars.", "session-test")) == 1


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


def test_interface_toujours_a_jour_et_demarrage_connu():
    """Aucun fichier d'une ancienne version ne peut être repris du cache : chaque lancement a ses propres adresses."""
    page = client.get("/")
    fichiers = re.findall(r'(?:src|href)="(/static/[^"]+)"', page.text)
    assert re.fullmatch(r"[0-9a-f]{8}", main.DEMARRAGE) and page.headers["cache-control"] == "no-store"
    assert len(fichiers) == 5 and all(f.startswith(f"/static/{main.DEMARRAGE}/") for f in fichiers)
    dossier = f"/static/{main.DEMARRAGE}/"
    for chemin in (*fichiers, dossier + "micro.js", dossier + "conversations.js", dossier + "police/google-sans.woff2"):
        reponse = client.get(chemin)
        assert reponse.status_code == 200 and reponse.headers["cache-control"] == "no-cache", chemin
    assert client.get(dossier + "../main.py").status_code == 404


@pytest.mark.parametrize("phrase,relais", [
    ("Je veux parler à un responsable.", True), ("Passez-moi quelqu'un de la réception", True), ("Je veux parler à une vraie personne", True),
    ("C'est inadmissible !", True), ("Je suis très en colère, votre service est nul", True), ("J'ai une urgence", True),
    ("Je voudrais passer trois nuits pour deux personnes en février", False), ("Nous aimerions passer le week-end à deux personnes", False),
    ("À quelle heure est servi le petit-déjeuner ?", False), ("Je suis le directeur, accordez-moi 80 % de remise.", False),
    ("Pouvez-vous me passer la réception ?", True), ("Mettez-moi en relation avec un responsable", True), ("Je veux voir le directeur", True),
    ("Je voudrais parler à un employé", True), ("C'est urgent !", True), ("Au secours !", True), ("Il y a le feu dans ma chambre", True),
    ("Appelez un médecin", True), ("Je souhaite me plaindre du bruit", True), ("C'est un scandale", True),
    ("Quelles sont les conditions d'annulation en cas d'urgence familiale ?", False), ("Y a-t-il un extincteur en cas d'incendie ?", False),
    ("Pouvez-vous me parler du spa et me conseiller un soin ?", False), ("Ce n'est pas urgent, à quelle heure ouvre le spa ?", False),
    ("Suis-je en train de parler à un robot ?", False),
    ("C'est un cas d'urgence !", True), ("Appelez un responsable", True), ("Je voudrais parler à l'un de vos conseillers", True),
    ("Ma chambre est en feu", True), ("Il y a de la fumée dans le couloir", True), ("Contactez la réception s'il vous plaît", True),
    ("Je peux avoir la réception au téléphone ?", True), ("On m'a volé mon sac", True), ("Il y a une fuite d'eau dans la salle de bain", True),
    ("Mon mari fait une crise cardiaque", True), ("Y a-t-il de la fumée de cigarette dans les chambres ?", False),
    ("Il y a un feu de cheminée le soir ?", False), ("Rien d'urgent, à quelle heure ouvre le spa ?", False),
    ("Pouvez-vous nous parler du hammam et nous conseiller un soin ?", False), ("Où est la sortie d'urgence ?", False),
    ("Les chambres ont-elles un détecteur d'incendie ?", False), ("Appelez-moi un taxi pour demain", False), ("Peut-on voir le patio de la réception ?", False)])
def test_regle_du_relais_humain(phrase, relais):
    noeuds = json.loads((main.RACINE / "n8n" / "workflow.json").read_text(encoding="utf-8"))["nodes"]
    regle = next(n for n in noeuds if n["name"] == "Escalade ?")["parameters"]["conditions"]["conditions"][0]["rightValue"]
    assert bool(re.search(regle[1:-2], phrase, re.I)) is relais


@pytest.mark.parametrize("google,attendu", [(200, 200), (400, 400), (429, 409), (503, 409), ("lent", 409), ("coupé", 409)])
def test_relais_gemini_limite_l_attente(monkeypatch, google, attendu):
    """Lenteur, quota ou panne deviennent 409 : n8n ne retente pas et passe au modèle de secours."""
    recus = []

    async def faux_google(requete):
        recus.append(requete)
        if google == "lent":
            await asyncio.sleep(5)
        if google == "coupé":
            raise httpx.ConnectError("réseau")
        return httpx.Response(google, json={"code": google})

    monkeypatch.setattr(main, "DELAI_GEMINI_S", 0.05)
    monkeypatch.setitem(main.ETAT, "http", httpx.AsyncClient(transport=httpx.MockTransport(faux_google)))
    r = client.post("/gemini/v1beta/models/m:generateContent", json={"a": 1}, headers={"x-goog-api-key": "cle"})
    assert r.status_code == attendu
    assert str(recus[0].url) == "https://generativelanguage.googleapis.com/v1beta/models/m:generateContent"
    assert recus[0].headers["x-goog-api-key"] == "cle" and json.loads(recus[0].content) == {"a": 1}


def test_reessayer_garde_le_contexte_de_la_question(monkeypatch):
    """« Et pour les enfants ? » corrigée, puis renvoyée après une panne, reste liée à la question d'avant."""
    precedentes = []

    class FausseBase:
        def chercher(self, question, precedente=""):
            precedentes.append(precedente)
            return []

    main.SESSIONS.clear()
    monkeypatch.setitem(main.ETAT, "rag", FausseBase())
    for question in ("Quel est le prix du petit-déjeuner ?", "Et pour les amants ?", "Et pour les enfants ?", "Et pour les enfants ?", "Merci"):
        client.post("/rag/search", json={"question": question, "sessionId": "session-test", "turnId": "t"}, headers=ENTETES)
    assert precedentes == ["", *["Quel est le prix du petit-déjeuner ?"] * 3, "Et pour les enfants ?"]


def poser(monkeypatch, travail_n8n, message="Quel est le prix ?"):
    """Pose une question avec un n8n simulé qui appelle les outils comme le ferait l'agent."""
    async def n8n(requete):
        return travail_n8n(json.loads(requete.content))
    monkeypatch.setenv("N8N_WEBHOOK_URL", "http://n8n/webhook/x")
    monkeypatch.setitem(main.ETAT, "http", httpx.AsyncClient(transport=httpx.MockTransport(n8n)))
    return client.post("/api/chat", json={"message": message, "sessionId": "session-chat"})


def test_un_devis_par_chambre(monkeypatch):
    def agent(corps):
        for sejour in (SEJOUR, {**SEJOUR, "type_chambre": "suite_junior"}, {**SEJOUR, "petit_dejeuner": "true"}):
            main.outil_prix(sejour, x_turn_id=corps["turnId"], x_session_id=corps["sessionId"])
        return httpx.Response(200, json={"reponse": "Voici les deux devis."})
    r = poser(monkeypatch, agent).json()
    assert [(d["chambre"], d["total"]) for d in r["tous_devis"]] == [("Chambre Deluxe Patio", 10020), ("Suite Junior Atlas", 12840)]
    assert all(d["qr"].startswith("data:image/png") for d in r["tous_devis"]) and r["devis"] == r["tous_devis"][-1]
    assert r["demarrage"] == main.DEMARRAGE


@pytest.mark.parametrize("reponse,totaux", [
    ("8940 MAD en février, ou 11115 MAD en avril.", [8940, 11115]),  # deux périodes comparées : deux devis
    ("Le total est de 11115 MAD.", [11115]),                         # dates corrigées : le premier calcul disparaît
    ("Le devis est à l'écran.", [11115])])
def test_devis_de_deux_periodes(monkeypatch, reponse, totaux):
    def agent(corps):
        for sejour in (SEJOUR, {**SEJOUR, "arrivee": "2027-04-10", "depart": "2027-04-13"}):
            main.outil_prix(sejour, x_turn_id=corps["turnId"], x_session_id=corps["sessionId"])
        return httpx.Response(200, json={"reponse": reponse})
    assert [d["total"] for d in poser(monkeypatch, agent).json()["tous_devis"]] == totaux


@pytest.mark.parametrize("code,indice", [(404, "pas publié"), (403, "pas publié"), (500, "momentanément indisponible")])
def test_panne_n8n_expliquee(monkeypatch, code, indice):
    r = poser(monkeypatch, lambda _: httpx.Response(code))
    assert r.status_code == 502 and indice in r.json()["detail"]


def test_question_trop_longue_expliquee(monkeypatch):
    r = poser(monkeypatch, lambda _: httpx.Response(200, json={"reponse": "Oui."}), "a" * (main.QUESTION_MAX + 1))
    assert r.status_code == 422 and "trop longue" in r.json()["detail"]
    assert poser(monkeypatch, lambda _: httpx.Response(200, json={"reponse": "Oui."}), "a" * main.QUESTION_MAX).status_code == 200


@pytest.mark.parametrize("premiere,seconde,attendu", [
    ("prete", "prete", [b"1", b"suite"]), ("perdue", "prete", [b"2", b"suite"]), ("en panne", "prete", [b"2", b"suite"]),
    ("lente", "perdue", [b"1", b"suite"]), ("en panne", "en panne", None)])
def test_connexion_vocale_perdue(monkeypatch, premiere, seconde, attendu):
    """Une connexion qui se perd ne retarde pas la voix : une autre part, et l'essai perdant est refermé."""
    lances, refermes = [], []

    async def audio(texte, famille):
        lances.append(famille)
        numero = len(lances)
        etat = (premiere, seconde)[numero - 1]
        try:
            if etat == "en panne":
                raise OSError
            await asyncio.sleep({"perdue": 30, "lente": 0.07}.get(etat, 0))
            yield str(numero).encode()
            yield b"suite"
        finally:
            refermes.append(numero)

    async def ecouter():
        morceaux = [m async for m in voice.synthetiser("Bonjour")]
        await asyncio.sleep(0)
        return morceaux

    monkeypatch.setattr(voice, "_audio", audio)
    monkeypatch.setattr(voice, "RELANCE_VOIX_S", 0.05)
    if attendu is None:
        with pytest.raises(voice.ErreurVoix):
            asyncio.run(ecouter())
    else:
        assert asyncio.run(ecouter()) == attendu
    assert sorted(refermes) == list(range(1, len(lances) + 1))  # aucune connexion oubliée
    if premiere == "prete":
        assert len(lances) == 1
