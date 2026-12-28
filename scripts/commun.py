"""Fonctions partagées par les scripts : configuration et lancement de n8n."""
import os
import subprocess
import time
import urllib.request
from pathlib import Path

RACINE = Path(__file__).parent.parent
N8N = RACINE / "node_modules" / "n8n" / "bin" / "n8n"
URL_N8N = "http://127.0.0.1:5678"


def lire_env() -> dict:
    lignes = (RACINE / ".env").read_text(encoding="utf-8").splitlines()
    return dict(l.split("=", 1) for l in lignes if "=" in l and not l.startswith("#"))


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
    processus = subprocess.Popen(["node", str(N8N), "start"], cwd=RACINE, env=env_n8n(), stdout=journal, stderr=subprocess.STDOUT)
    for _ in range(180):
        if processus.poll() is not None:
            raise SystemExit("n8n s'est arrêté au démarrage : voir runtime/n8n.log")
        if n8n_pret():
            return processus
        time.sleep(1)
    processus.terminate()
    raise SystemExit("n8n n'a pas démarré en 3 minutes : voir runtime/n8n.log")
