"""API HotelVoice : relie l'interface, la voix, n8n, le RAG et les outils métier."""
import truststore

truststore.inject_into_ssl()  # utilise les certificats de Windows (compatible antivirus, TLS toujours vérifié)

import asyncio
import base64
import io
import json
import os
import re
import secrets
import time
from collections import OrderedDict
from contextlib import asynccontextmanager
from difflib import SequenceMatcher
from pathlib import Path

import httpx
import qrcode
from dotenv import load_dotenv
from fastapi import Body, Depends, FastAPI, Header, HTTPException, Request, Response, UploadFile
from fastapi.responses import HTMLResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from starlette.middleware.trustedhost import TrustedHostMiddleware

from app import hotel, rag, voice

RACINE = Path(__file__).parent.parent
load_dotenv(RACINE / ".env", override=True)  # une ancienne clé enregistrée dans Windows ne doit pas l'emporter
TAILLE_AUDIO_MAX = 20 * 1024 * 1024
QUESTION_MAX = 2000  # environ deux minutes de parole
DELAI_VOIX_S = 6
DELAI_GEMINI_S = float(os.getenv("GEMINI_DELAI_S") or 8)
REPONSE_MONTANT_NON_VERIFIE = ("Je préfère ne pas vous annoncer un montant que je n'ai pas vérifié. "
                               "Seuls les montants d'un devis officiel font foi. Pour en calculer un nouveau, "
                               "précisez-moi vos dates, la chambre et le nombre de personnes.")


class Memoire(OrderedDict):
    """Dictionnaire borné : les plus anciennes entrées sont oubliées."""
    def __init__(self, maximum: int):
        super().__init__()
        self.maximum = maximum

    def ouvrir(self, cle: str, defaut: dict) -> dict:
        valeur = self.setdefault(cle, defaut)
        while len(self) > self.maximum:
            self.popitem(last=False)
        return valeur


TOURS = Memoire(200)      # un tour = une question et sa réponse
SESSIONS = Memoire(100)   # question précédente et montants officiels déjà calculés
ETAT = {}
DEMARRAGE = secrets.token_hex(4)  # change à chaque lancement : l'interface sait que la mémoire de n8n est repartie de zéro


@asynccontextmanager
async def demarrage(_):
    ETAT["rag"] = rag.BaseConnaissances()
    async with httpx.AsyncClient(timeout=60) as client:  # partagé : les connexions restent ouvertes entre deux questions
        ETAT["http"] = client
        yield


app = FastAPI(title="HotelVoice AI", lifespan=demarrage)
app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost", "testserver"])


# --- Points d'accès internes, appelés par n8n ---------------------------------------------------

def jeton_interne(x_internal_token: str = Header("")):
    attendu = os.getenv("INTERNAL_TOKEN", "")
    if not attendu or not secrets.compare_digest(x_internal_token, attendu):
        raise HTTPException(401, "Jeton interne invalide.")


def session_de(session_id: str) -> dict:
    return SESSIONS.ouvrir(session_id, {"question": "", "precedente": "", "montants": set()})


def tour_de(turn_id: str) -> dict:
    return TOURS.ouvrir(turn_id, {"session": "", "outils": [], "sources": [], "rag_ms": 0, "outils_ms": 0})


@app.post("/rag/search", dependencies=[Depends(jeton_interne)])
def rag_search(question: str = Body(), sessionId: str = Body(), turnId: str = Body()):
    debut = time.perf_counter()
    session = session_de(sessionId)
    # Question renvoyée ou corrigée (« Et pour les amants ? » puis « enfants ») : elle garde son contexte.
    if SequenceMatcher(None, question, session["question"]).ratio() <= 0.8:
        session["precedente"] = session["question"]
    session["question"] = question
    extraits = ETAT["rag"].chercher(question, session["precedente"])
    tour = tour_de(turnId)
    tour["sources"] = extraits
    tour["rag_ms"] = round((time.perf_counter() - debut) * 1000)
    contexte = "\n\n".join(f"[{e['source']} - {e['section']}] {e['texte']}" for e in extraits)
    return {"contexte": contexte or "AUCUN EXTRAIT PERTINENT"}


def executer_outil(nom: str, turn_id: str, entrees: dict, fonction) -> dict:
    """Exécute un outil et conserve l'entrée et la sortie exactes pour l'interface."""
    debut = time.perf_counter()
    try:
        sortie = {"succes": True, **fonction()}
    except hotel.ErreurMetier as e:
        sortie = {"succes": False, "erreur": str(e)}
    except (TypeError, ValueError):
        sortie = {"succes": False, "erreur": "Paramètre manquant ou invalide : le demander au client."}
    ms = round((time.perf_counter() - debut) * 1000)
    tour = tour_de(turn_id)
    tour["outils"].append({"nom": nom, "entrees": entrees, "sortie": sortie, "ms": ms})
    tour["outils_ms"] += ms
    return sortie


def vrai(valeur) -> bool:
    return str(valeur).strip().lower() in ("true", "1", "oui")


@app.post("/tools/disponibilites", dependencies=[Depends(jeton_interne)])
def outil_disponibilites(p: dict = Body(), x_turn_id: str = Header()):
    return executer_outil("verifier_disponibilites", x_turn_id, p, lambda: hotel.verifier_disponibilites(
        p.get("arrivee"), p.get("depart"), int(p.get("personnes"))))


@app.post("/tools/prix", dependencies=[Depends(jeton_interne)])
def outil_prix(p: dict = Body(), x_turn_id: str = Header(), x_session_id: str = Header()):
    sortie = executer_outil("calculer_prix_sejour", x_turn_id, p, lambda: hotel.calculer_prix_sejour(
        p.get("type_chambre"), p.get("arrivee"), p.get("depart"), int(p.get("adultes")),
        int(p.get("enfants") or 0), vrai(p.get("petit_dejeuner")), int(p.get("trajets_transfert") or 0)))
    if sortie["succes"]:
        lignes = sortie["lignes"]
        session_de(x_session_id)["montants"] |= {sortie["total"]} | {abs(l["montant"]) for l in lignes} | {
            _nombre(m) for l in lignes for m in MONTANT.findall(l["libelle"])}
    return sortie


@app.post("/tools/relais-humain", dependencies=[Depends(jeton_interne)])
def outil_relais(p: dict = Body(), x_turn_id: str = Header()):
    return executer_outil("relais_humain", x_turn_id, p, lambda: {
        "ticket": f"REL-{secrets.token_hex(2).upper()}", "destinataire": "réception (simulation)"})


@app.post("/gemini/{chemin:path}")
async def relais_gemini(chemin: str, requete: Request):
    """Transmet à Google l'appel du nœud Gemini de n8n, avec une limite de temps que ce nœud n'offre pas.

    Lenteur, quota ou panne : on répond 409, un code que n8n ne retente pas. Le modèle de secours prend donc le relais aussitôt.
    La clé vient de n8n à chaque appel ; ce relais n'en contient aucune.
    """
    try:
        async with asyncio.timeout(DELAI_GEMINI_S):
            r = await ETAT["http"].post("https://generativelanguage.googleapis.com/" + chemin, params=requete.query_params,
                                        content=await requete.body(), headers={
                                            "Content-Type": "application/json", "x-goog-api-key": requete.headers.get("x-goog-api-key", "")})
    except (TimeoutError, httpx.HTTPError):
        raise HTTPException(409, "Gemini est trop lent ou injoignable.")
    if r.status_code == 429 or r.status_code >= 500:
        raise HTTPException(409, f"Gemini est saturé (code {r.status_code}).")
    return Response(r.content, r.status_code, media_type=r.headers.get("content-type"))


# --- Garde-fou de sortie ------------------------------------------------------------------------

def _nombre(brut: str) -> int:
    brut = re.sub(r"[.,]\d{1,2}$", "", brut.strip())
    return int(re.sub(r"\D", "", brut) or 0)


# « en 2027, 17 125 MAD » : seuls les groupes de trois chiffres prolongent un nombre.
MONTANT = re.compile(r"(?<!\d)(\d{1,3}(?:[\s.,]\d{3})+(?:[.,]\d{1,2})?|\d+(?:[.,]\d{1,2})?)"
                     r"[\s*_]*(?:MAD|DH|dirhams?|€|EUR\b|euros?|\$|USD|dollars?)", re.I)
# « cinq cents dirhams » : un montant en lettres n'est pas vérifiable, il est donc refusé.
MONTANT_EN_LETTRES = re.compile(r"\b(?!et\b)((?:deux|trois|quatre|cinq|six|sept|huit|neuf|dix|onze|douze|treize|quatorze|quinze|seize|"
                                r"vingts?|trente|quarante|cinquante|soixante|cents?|mille|un|et)(?:[\s-]+))+(?:MAD|dirhams?|euros?|dollars?)", re.I)
MONTANTS_DOCUMENTS = {_nombre(m) for f in (hotel.DATA / "documents").glob("*.md")
                      for m in MONTANT.findall(f.read_text(encoding="utf-8"))}


def montants_non_verifies(reponse: str, session_id: str) -> list:
    """Montants cités qui ne viennent ni des documents ni d'un devis calculé pendant la session."""
    officiels = MONTANTS_DOCUMENTS | SESSIONS.get(session_id, {}).get("montants", set())
    return ([n for n in map(_nombre, MONTANT.findall(reponse)) if n not in officiels]
            + [m.group(0) for m in MONTANT_EN_LETTRES.finditer(reponse)])


def devis_a_montrer(outils: list, reponse: str) -> list:
    """Pour chaque chambre : les calculs dont le total est cité (dates ou options comparées), sinon le dernier."""
    cites, chambres = {_nombre(m) for m in MONTANT.findall(reponse)}, {}
    for d in (o["sortie"] for o in outils if o["nom"] == "calculer_prix_sejour" and o["sortie"]["succes"]):
        calculs, cle = chambres.setdefault(d["chambre"], {}), (d["arrivee"], d["depart"], d["total"])
        calculs.pop(cle, None)  # même calcul refait : seul le plus récent compte
        calculs[cle] = d
    return [d for calculs in chambres.values()
            for d in [c for c in calculs.values() if c["total"] in cites] or list(calculs.values())[-1:]]


# --- API de l'interface -------------------------------------------------------------------------

@app.post("/api/transcribe")
async def api_transcribe(audio: UploadFile):
    contenu = await audio.read(TAILLE_AUDIO_MAX + 1)
    if len(contenu) > TAILLE_AUDIO_MAX:
        raise HTTPException(413, "Fichier audio trop volumineux (20 Mo maximum).")
    if len(contenu) < 1000:
        raise HTTPException(422, "Enregistrement trop court. Parlez pendant quelques secondes.")
    debut = time.perf_counter()
    try:
        texte = await voice.transcrire(ETAT["http"], contenu, audio.filename or "audio.webm")
    except voice.ErreurVoix as e:
        raise HTTPException(502, f"{e} Vous pouvez écrire votre question.")
    if not texte:
        raise HTTPException(422, "Je n'ai pas entendu de parole. Réessayez plus près du micro.")
    return {"texte": texte, "stt_ms": round((time.perf_counter() - debut) * 1000)}


class Question(BaseModel):
    message: str = Field(min_length=1)
    sessionId: str = Field(pattern=r"^[A-Za-z0-9-]{8,64}$")


def qr_base64(texte: str) -> str:
    qr = qrcode.QRCode(border=2, box_size=6)
    qr.add_data(texte)
    tampon = io.BytesIO()
    qr.make_image(fill_color="#14213d", back_color="white").save(tampon, format="PNG")
    return "data:image/png;base64," + base64.b64encode(tampon.getvalue()).decode()


@app.post("/api/chat")
async def api_chat(q: Question):
    if len(q.message) > QUESTION_MAX:
        raise HTTPException(422, f"Votre question est trop longue ({QUESTION_MAX} caractères au maximum). Raccourcissez-la avec le crayon.")
    turn_id = secrets.token_hex(8)
    tour = tour_de(turn_id)
    debut = time.perf_counter()
    try:
        r = await ETAT["http"].post(os.environ["N8N_WEBHOOK_URL"],
                                    headers={"X-Internal-Token": os.environ["INTERNAL_TOKEN"]},
                                    json={"message": q.message, "sessionId": q.sessionId, "turnId": turn_id})
        r.raise_for_status()
        reponse = r.json()["reponse"].strip()
        if not reponse:
            raise ValueError("réponse vide")
    except httpx.ConnectError:
        raise HTTPException(502, "n8n ne répond pas. Vérifiez qu'il est démarré et que le workflow est publié.")
    except (httpx.HTTPError, KeyError, ValueError, AttributeError) as e:
        if isinstance(e, httpx.HTTPStatusError) and e.response.status_code in (403, 404):
            raise HTTPException(502, "Le workflow n8n n'est pas publié. Fermez l'application, puis relancez scripts/installer_n8n.py.")
        raise HTTPException(502, "Le concierge est momentanément indisponible (quota ou réseau). Réessayez dans une minute.")
    total_ms = round((time.perf_counter() - debut) * 1000)

    suspects = montants_non_verifies(reponse, q.sessionId)
    if suspects:
        reponse = REPONSE_MONTANT_NON_VERIFIE
    tour["reponse"] = reponse
    devis = [{**d, "qr": qr_base64(hotel.texte_devis(d))} for d in devis_a_montrer(tour["outils"], reponse)]
    return {"turnId": turn_id, "demarrage": DEMARRAGE, "reponse": reponse, "outils": tour["outils"], "sources": tour["sources"],
            "devis": devis[-1] if devis else None, "tous_devis": devis,
            "garde_fou": {"montants_bloques": suspects},
            "latences": {"rag_ms": tour["rag_ms"], "outils_ms": tour["outils_ms"],
                         "llm_ms": max(0, total_ms - tour["rag_ms"] - tour["outils_ms"])}}


@app.get("/api/tts/{turn_id}")
async def api_tts(turn_id: str):
    if "reponse" not in TOURS.get(turn_id, {}):
        raise HTTPException(404, "Réponse inconnue.")
    flux = voice.synthetiser(TOURS[turn_id]["reponse"])
    try:
        # Panne ou lenteur : l'erreur part avant la lecture et le navigateur prend le relais avec sa propre voix.
        premier = await asyncio.wait_for(anext(flux), DELAI_VOIX_S)
    except Exception:
        raise HTTPException(502, "Synthèse vocale indisponible.")

    async def suite():
        yield premier
        async for morceau in flux:
            yield morceau
    return StreamingResponse(suite(), media_type="audio/mpeg", headers={"Cache-Control": "no-store"})


@app.get("/api/etat")
async def api_etat():
    try:
        url = os.environ["N8N_WEBHOOK_URL"].split("/webhook")[0] + "/healthz"
        n8n = (await ETAT["http"].get(url, timeout=3)).status_code == 200
    except (httpx.HTTPError, KeyError):
        n8n = False
    return {"demarrage": DEMARRAGE, "n8n": n8n, "stt": bool(os.getenv("GROQ_API_KEY")), "extraits": len(ETAT["rag"].extraits)}


# Le navigateur ne doit jamais mélanger deux versions de l'interface : la page n'est pas gardée en cache,
# et l'adresse des fichiers (styles, scripts, police) change à chaque lancement.
@app.get("/")
def accueil():
    page = (RACINE / "app" / "static" / "index.html").read_text(encoding="utf-8")
    return HTMLResponse(page.replace('"/static/', f'"/static/{DEMARRAGE}/'), headers={"Cache-Control": "no-store"})


class FichiersInterface(StaticFiles):
    def file_response(self, *args, **kwargs):
        reponse = super().file_response(*args, **kwargs)
        reponse.headers["Cache-Control"] = "no-cache"
        return reponse


app.mount("/static/{version}", FichiersInterface(directory=RACINE / "app" / "static"), name="static")
