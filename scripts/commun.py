"""Fonctions partagées par les scripts : configuration et lancement de n8n."""
import json
import os
import re
import secrets
import shutil
import subprocess
import time
import urllib.request
from pathlib import Path

RACINE = Path(__file__).parent.parent
N8N = RACINE / "node_modules" / "n8n" / "bin" / "n8n"
URL_N8N = "http://127.0.0.1:5678"


def lire_env() -> dict:
    lignes = (RACINE / ".env").read_text(encoding="utf-8-sig").splitlines()
    paires = (l.split("=", 1) for l in lignes if "=" in l and not l.startswith("#"))
    return {nom.strip(): valeur.strip().strip("\"'") for nom, valeur in paires}  # saisie à la main : espaces, guillemets


def ecrire_env(nom: str, valeur: str):
    chemin = RACINE / ".env"
    texte, trouve = re.subn(rf"^{nom}\s*=.*$", lambda _: f"{nom}={valeur}", chemin.read_text(encoding="utf-8-sig"), flags=re.M)
    chemin.write_text(texte if trouve else f"{texte.rstrip()}\n{nom}={valeur}\n", encoding="utf-8")


def preparer_env():
    """Crée .env au premier lancement et remplit ce qui est vide : secrets tirés au hasard, clés déjà connues de Windows."""
    if not (RACINE / ".env").exists():
        shutil.copy(RACINE / ".env.example", RACINE / ".env")
    defauts = {"N8N_ENCRYPTION_KEY": secrets.token_hex(24), "INTERNAL_TOKEN": secrets.token_hex(24),
               "N8N_OWNER_PASSWORD": "Zafir-" + secrets.token_urlsafe(9) + "7A",
               "GROQ_API_KEY": os.getenv("GROQ_API_KEY", ""), "GEMINI_API_KEY": os.getenv("GEMINI_API_KEY", "")}
    config = RACINE / ".n8n-data" / ".n8n" / "config"
    if config.exists():  # .env remplacé ou effacé : n8n ne démarre qu'avec la clé de ses données
        ecrire_env("N8N_ENCRYPTION_KEY", json.loads(config.read_text(encoding="utf-8"))["encryptionKey"])
    actuel = lire_env()
    for nom, valeur in defauts.items():
        if valeur and not actuel.get(nom):
            ecrire_env(nom, valeur)


def version_node() -> int:
    """Version majeure de Node.js, 0 s'il est absent. Il vient peut-être d'être ajouté sans que cette fenêtre le sache."""
    if not shutil.which("node"):
        os.environ["PATH"] += os.pathsep + str(Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "nodejs")
    if not shutil.which("node"):
        return 0
    trouve = re.match(r"v(\d+)", subprocess.run(["node", "--version"], capture_output=True, text=True).stdout)
    return int(trouve.group(1)) if trouve else 0


def env_n8n() -> dict:
    """n8n garde ses données dans le projet, n'écoute que sur ce PC et n'envoie pas de télémétrie."""
    return {**os.environ, "N8N_USER_FOLDER": str(RACINE / ".n8n-data"), "N8N_LISTEN_ADDRESS": "127.0.0.1",
            "N8N_ENCRYPTION_KEY": lire_env()["N8N_ENCRYPTION_KEY"], "N8N_DIAGNOSTICS_ENABLED": "false",
            "N8N_PERSONALIZATION_ENABLED": "false", "N8N_VERSION_NOTIFICATIONS_ENABLED": "false",
            "GENERIC_TIMEZONE": "Africa/Casablanca"}


def n8n_pret() -> bool:
    try:
        return urllib.request.urlopen(URL_N8N + "/healthz/readiness", timeout=2).status == 200
    except OSError:
        return False


def lancer_n8n(journal) -> subprocess.Popen:
    if not version_node():
        raise SystemExit("Node.js est introuvable. Lancez installer.bat.")
    processus = subprocess.Popen(["node", str(N8N), "start"], cwd=RACINE, env=env_n8n(), stdout=journal, stderr=subprocess.STDOUT)
    for _ in range(180):
        if processus.poll() is not None:
            raise SystemExit("n8n s'est arrêté au démarrage : voir runtime/n8n.log")
        if n8n_pret():
            return processus
        time.sleep(1)
    processus.terminate()
    raise SystemExit("n8n n'a pas démarré en 3 minutes : voir runtime/n8n.log")
