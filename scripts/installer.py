"""Installation complète sur Windows, lancée par installer.bat. Peut être relancée : ce qui est déjà fait est conservé.

Options : --auto   ne pose aucune question (accepte les installations, laisse les clés absentes vides)
"""
import getpass
import json
import os
import platform
import shutil
import socket
import subprocess
import sys
import urllib.error
import urllib.request
from pathlib import Path

from commun import N8N, RACINE, ecrire_env, lire_env, preparer_env, version_node

AUTO = "--auto" in sys.argv
PYTHON = RACINE / ".venv" / "Scripts" / "python.exe"
NODE = 24  # la seule version pour laquelle toutes les dépendances de n8n 2.49.9 sont fournies compilées
PAGE_NODE = "https://nodejs.org/dist/latest-v24.x/ (fichier node-v24…-x64.msi)"
CLES = {
    "GROQ_API_KEY": ("Groq (obligatoire : transcription et modèle de secours)", "https://console.groq.com/keys",
                     "https://api.groq.com/openai/v1/models", lambda cle: {"Authorization": f"Bearer {cle}"}),
    "GEMINI_API_KEY": ("Gemini (conseillée : modèle principal)", "https://aistudio.google.com/apikey",
                       "https://generativelanguage.googleapis.com/v1beta/models", lambda cle: {"x-goog-api-key": cle}),
}


def titre(numero: int, texte: str):
    print(f"\n[{numero}/7] {texte}", flush=True)


def oui(question: str) -> bool:
    return AUTO or input(f"{question} (O/N) ").strip().lower() in ("o", "oui", "y", "yes")


def lancer(*commande, essais: int = 1, echec: str = "") -> None:
    for essai in range(1, essais + 1):
        if subprocess.run([str(c) for c in commande], cwd=RACINE).returncode == 0:
            return
        if essai < essais:
            print(f"Échec, nouvel essai ({essai + 1}/{essais}). Les téléchargements terminés sont conservés.", flush=True)
    raise SystemExit(f"\n{echec or 'Échec de la commande : ' + ' '.join(map(str, commande))}\nCorrigez puis relancez installer.bat : il reprendra où il en était.")


def winget(paquet: str, nom: str, page: str):
    """Installe un logiciel par le gestionnaire officiel de Windows, après accord."""
    if not shutil.which("winget"):
        raise SystemExit(f"{nom} manque et winget est absent de ce PC. Installez {nom} depuis {page}, puis relancez installer.bat.")
    if not oui(f"Installer {nom} avec winget, le gestionnaire de Windows ?"):
        raise SystemExit(f"{nom} est nécessaire. Vous pouvez aussi l'installer depuis {page}, puis relancer installer.bat.")
    lancer("winget", "install", "--id", paquet, "--exact", "--source", "winget", "--accept-package-agreements",
           "--accept-source-agreements", echec=f"{nom} n'a pas pu être installé. Installez-le depuis {page}.")


def verifier_pc():
    titre(1, "Vérification du PC")
    if sys.platform != "win32" or sys.version_info[:2] != (3, 12) or sys.maxsize < 2**32:
        raise SystemExit("Il faut Windows et Python 3.12 en 64 bits. Lancez installer.bat plutôt que ce fichier.")
    if platform.machine() == "ARM64":
        raise SystemExit("Ce PC a un processeur ARM (Snapdragon, par exemple) : n8n demande un processeur Intel ou AMD.")
    for port, usage in ((8000, "l'application"), (5678, "n8n")):
        with socket.socket() as s:
            if s.connect_ex(("127.0.0.1", port)) == 0:
                raise SystemExit(f"Le port {port}, utilisé par {usage}, est déjà occupé. Fermez la fenêtre de HotelVoice (ou l'autre programme), puis relancez.")
    libre = shutil.disk_usage(RACINE).free / 1e9
    if libre < 4 and not N8N.exists():
        raise SystemExit(f"Il reste {libre:.1f} Go sur ce disque ; il en faut au moins 4.")
    if "onedrive" in str(RACINE).lower() or len(str(RACINE)) > 60:
        print(f"Attention : {RACINE}\nUn dossier OneDrive ou un chemin long peut bloquer n8n. Préférez C:\\dev\\hotelvoice-ai.")
        if not oui("Continuer quand même ?"):
            raise SystemExit("Déplacez le dossier, puis relancez installer.bat.")
    print(f"Python {sys.version.split()[0]}, {libre:.0f} Go libres : OK")


def installer_node():
    titre(2, "Node.js, nécessaire à n8n")
    if version_node() > NODE:
        raise SystemExit(f"Node.js {version_node()} est trop récent pour cette version de n8n, qui demande la version {NODE}.\n"
                         "Désinstallez-le (Paramètres de Windows > Applications > Node.js), puis relancez installer.bat : il proposera la bonne version.")
    if version_node():
        print(f"Node.js {version_node()} est installé ({shutil.which('node')}).")
    if version_node() < NODE:
        print(f"n8n demande la version {NODE} de Node.js. Elle vaut pour tout le PC.")
        winget("OpenJS.NodeJS.24", "Node.js 24", PAGE_NODE)
    if version_node() != NODE:
        raise SystemExit("Node.js 24 n'est pas encore visible. Fermez cette fenêtre, puis relancez installer.bat.\n"
                         "Si ce message revient, désinstallez l'ancienne version de Node.js.")
    print("Version de Node.js : OK")


def installer_python():
    titre(3, "Bibliothèques Python (environ 200 Mo)")
    if not PYTHON.exists() or subprocess.run([str(PYTHON), "-m", "pip", "--version"], capture_output=True).returncode:  # absent ou interrompu
        lancer(sys.executable, "-m", "venv", "--clear", ".venv")
    lancer(PYTHON, "-m", "pip", "install", "--disable-pip-version-check", "--quiet", "-r", "requirements.txt", essais=3,
           echec="Les bibliothèques Python n'ont pas pu être téléchargées. Vérifiez la connexion.")
    charger = [str(PYTHON), "-c", "import onnxruntime"]
    if subprocess.run(charger, capture_output=True).returncode:
        print("Il manque une bibliothèque de Microsoft, utilisée par la recherche dans les documents.")
        winget("Microsoft.VCRedist.2015+.x64", "Visual C++ Redistributable", "https://aka.ms/vs/17/release/vc_redist.x64.exe")
        lancer(*charger, echec="La recherche locale ne se charge pas. Redémarrez le PC.")
    print("Bibliothèques Python : OK")


def installer_n8n():
    titre(4, "n8n (environ 2 Go, de 5 à 35 minutes selon la connexion)")
    temoin = RACINE / "node_modules" / ".package-lock.json"  # npm ne l'écrit qu'à la fin : absent, il faut tout reprendre
    complet = temoin.read_bytes() if temoin.exists() else None
    temoin.unlink(missing_ok=True)
    try:  # --no-save : package-lock.json reste celui du dépôt
        lancer(shutil.which("npm.cmd") or "npm.cmd", *(("install", "--no-save") if complet else ("ci",)), essais=3,
               echec="n8n n'a pas pu être téléchargé. Vérifiez la connexion.")
    except SystemExit:
        if complet:  # npm a annulé lui-même ses changements : l'installation précédente reste valable
            temoin.write_bytes(complet)
        raise
    if not N8N.exists():
        raise SystemExit("n8n est absent après l'installation. Relancez installer.bat.")
    print("n8n : OK")


def verifier_cle(nom: str, cle: str) -> str:
    """« valide », « refusée » ou « non vérifiée » (réseau). La clé n'est envoyée qu'au service qui l'a créée."""
    if not cle.isascii():
        return "refusée"
    _, _, url, entetes = CLES[nom]
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers={**entetes(cle), "User-Agent": "HotelVoice"}), timeout=20) as r:
            json.load(r)
        return "valide"
    except urllib.error.HTTPError as e:
        return "refusée" if e.code in (400, 401) else "non vérifiée"
    except (OSError, ValueError):
        return "non vérifiée"


def demander_cles():
    titre(5, "Clés d'accès aux services gratuits")
    preparer_env()
    for nom, (usage, page, *_) in CLES.items():
        cle = lire_env().get(nom, "")
        while True:
            etat = verifier_cle(nom, cle) if cle else "absente"
            print(f"Clé {usage} : {etat}")
            if etat in ("valide", "non vérifiée") or AUTO:
                break
            print(f"  Créez-la sur {page}\n  Collez-la ici (clic droit), puis Entrée. Elle reste invisible. Entrée seule pour passer.")
            cle = "".join(c for c in getpass.getpass("  Clé : ") if c.isprintable()).strip()
            if not cle:
                break
            if verifier_cle(nom, cle) != "refusée":
                ecrire_env(nom, cle)
    if not lire_env().get("GROQ_API_KEY"):
        print("Sans clé Groq, l'application démarre mais ne peut pas transcrire la voix. Relancez installer.bat pour l'ajouter.")


def preparer_application():
    titre(6, "Modèle de recherche (240 Mo) et workflow n8n")
    lancer(PYTHON, "-c", "from app.rag import BaseConnaissances; print(len(BaseConnaissances().extraits), 'extraits indexés')", essais=3,
           echec="Le modèle de recherche n'a pas pu être téléchargé. Vérifiez la connexion.")
    lancer(PYTHON, "scripts/installer_n8n.py")


def controler():
    titre(7, "Contrôle")
    lancer(PYTHON, "-m", "pytest", "-q", echec="Des tests ont échoué : l'installation est incomplète.")
    print("\nInstallation terminée. Pour lancer l'application : double-clic sur demarrer.bat, attendre la ligne\n« Application startup complete », puis ouvrir http://127.0.0.1:8000 dans Chrome.")
    if not AUTO and oui("La lancer maintenant ?"):
        os.startfile(RACINE / "demarrer.bat")


if __name__ == "__main__":
    print("Installation de HotelVoice AI")
    os.environ.update(HF_HUB_DISABLE_SYMLINKS_WARNING="1", HF_HUB_VERBOSITY="error")  # avertissements sans effet ici
    try:
        for etape in (verifier_pc, installer_node, installer_python, installer_n8n, demander_cles, preparer_application, controler):
            etape()
    except (KeyboardInterrupt, EOFError):
        raise SystemExit("\nInstallation interrompue. Relancez installer.bat pour reprendre.")
