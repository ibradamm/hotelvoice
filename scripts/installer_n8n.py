"""Prépare n8n une seule fois : .env, compte local, identifiants chiffrés, import et publication du workflow.

Usage : .venv\\Scripts\\python scripts\\installer_n8n.py   (à relancer après un changement de clé ou de workflow)
"""
import json
import os
import re
import secrets
import shutil
import subprocess
import tempfile
import urllib.error
import urllib.request

from commun import N8N, RACINE, URL_N8N, env_n8n, lancer_n8n, lire_env, n8n_pret


def preparer_env():
    chemin = RACINE / ".env"
    if not chemin.exists():
        shutil.copy(RACINE / ".env.example", chemin)
    texte, valeurs = chemin.read_text(encoding="utf-8"), lire_env()
    defauts = {"N8N_ENCRYPTION_KEY": secrets.token_hex(24), "INTERNAL_TOKEN": secrets.token_hex(24),
               "N8N_OWNER_PASSWORD": "Zafir-" + secrets.token_urlsafe(9) + "7A",
               "GROQ_API_KEY": os.getenv("GROQ_API_KEY", ""), "GEMINI_API_KEY": os.getenv("GEMINI_API_KEY", "")}
    for nom, valeur in defauts.items():
        if not valeurs.get(nom) and valeur:
            texte = re.sub(rf"^{nom}=.*$", lambda _: f"{nom}={valeur}", texte, flags=re.M)
    chemin.write_text(texte, encoding="utf-8")


def creer_compte(env: dict):
    corps = {"email": env["N8N_OWNER_EMAIL"], "firstName": "Hotel", "lastName": "Voice", "password": env["N8N_OWNER_PASSWORD"]}
    requete = urllib.request.Request(URL_N8N + "/rest/owner/setup", json.dumps(corps).encode(), {"Content-Type": "application/json"})
    try:
        urllib.request.urlopen(requete, timeout=20)
        print("Compte n8n local créé (identifiants dans .env).")
    except urllib.error.HTTPError as e:
        if e.code != 400:
            raise
        print("Compte n8n déjà présent.")


def cli(*arguments):
    r = subprocess.run(["node", str(N8N), *arguments], cwd=RACINE, env=env_n8n(), capture_output=True, text=True, encoding="utf-8", errors="replace")
    if r.returncode:
        raise SystemExit(f"Échec de n8n {arguments[0]} :\n{r.stdout[-800:]}\n{r.stderr[-800:]}")
    print(f"n8n {arguments[0]} : OK")


def importer(env: dict):
    identifiants = [
        {"id": "hotelvoiceInterne", "name": "HotelVoice interne", "type": "httpHeaderAuth",
         "data": {"name": "X-Internal-Token", "value": env["INTERNAL_TOKEN"]}},
        {"id": "hotelvoiceGroq", "name": "HotelVoice Groq", "type": "groqApi", "data": {"apiKey": env["GROQ_API_KEY"]}},
        {"id": "hotelvoiceGemini", "name": "HotelVoice Gemini", "type": "googlePalmApi",
         # via FastAPI, qui limite l'attente : au-delà, Groq répond
         "data": {"host": "http://127.0.0.1:8000/gemini", "apiKey": env["GEMINI_API_KEY"] or "non-configuree"}}]
    workflow = json.loads((RACINE / "n8n" / "workflow.json").read_text(encoding="utf-8"))
    modeles = {n["name"]: n for n in workflow["nodes"]}
    modeles["Gemini"]["parameters"]["modelName"] = env["GEMINI_MODEL"]
    modeles["Groq (secours)"]["parameters"]["model"] = env["GROQ_MODEL"]
    if env.get("LLM_PRINCIPAL") == "groq" or not env["GEMINI_API_KEY"]:
        print("Modèle principal : Groq (Gemini en secours).")
        liens = workflow["connections"]
        liens["Gemini"]["ai_languageModel"][0][0]["index"] = 1
        liens["Groq (secours)"]["ai_languageModel"][0][0]["index"] = 0
    # Les clés ne passent sur le disque que dans un dossier temporaire, supprimé aussitôt.
    with tempfile.TemporaryDirectory() as dossier:
        for nom, contenu in (("credentials", identifiants), ("workflow", workflow)):
            chemin = os.path.join(dossier, nom + ".json")
            with open(chemin, "w", encoding="utf-8") as f:
                json.dump(contenu, f, ensure_ascii=False)
            cli(f"import:{nom}", f"--input={chemin}")
    cli("publish:workflow", f"--id={workflow['id']}")


if __name__ == "__main__":
    if n8n_pret():
        raise SystemExit("n8n est déjà démarré : fermez la fenêtre de démarrage puis relancez ce script.")
    preparer_env()
    (RACINE / "runtime").mkdir(exist_ok=True)
    with open(RACINE / "runtime" / "n8n.log", "w", encoding="utf-8") as journal:
        n8n = lancer_n8n(journal)
        try:
            creer_compte(lire_env())
        finally:
            n8n.terminate()
            n8n.wait(30)
    importer(lire_env())
    print("Installation terminée. Lancez demarrer.bat")
