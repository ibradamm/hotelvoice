"""Démarre n8n puis HotelVoice AI. Ctrl+C arrête les deux."""
import subprocess
import sys

from commun import RACINE, lancer_n8n, n8n_pret

(RACINE / "runtime").mkdir(exist_ok=True)
with open(RACINE / "runtime" / "n8n.log", "w", encoding="utf-8") as journal:
    print("Démarrage de n8n...", flush=True)
    n8n = None if n8n_pret() else lancer_n8n(journal)
    print("n8n         : http://127.0.0.1:5678\nHotelVoice  : http://127.0.0.1:8000\nCtrl+C pour tout arrêter.", flush=True)
    try:
        subprocess.run([sys.executable, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", "8000"], cwd=RACINE)
    except KeyboardInterrupt:
        pass
    finally:
        if n8n:
            n8n.terminate()
