"""Cherche des secrets dans les fichiers du projet et dans tout l'historique Git. À lancer avant chaque publication.

Usage : .venv\\Scripts\\python scripts\\verifier_secrets.py   (code de sortie 1 si quelque chose est trouvé)
Deux méthodes : les vraies valeurs du fichier .env de ce PC, puis les formes de clés connues.
Aucune valeur n'est affichée, seulement son nom et l'endroit où elle se trouve.
"""
import base64
import re
import subprocess

from commun import RACINE, lire_env

FORMES = {
    "clé Groq": rb"gsk_[A-Za-z0-9]{20,}",
    "clé Google": rb"AIza[\w-]{35}|\bAQ\.[\w-]{30,}",
    "clé OpenAI ou Anthropic": rb"\bsk-(?:ant-|proj-)?[A-Za-z0-9_-]{32,}",
    "jeton GitHub": rb"\bgh[pousr]_[A-Za-z0-9]{36,}|github_pat_\w{40,}",
    "jeton JWT": rb"\beyJ[\w-]{15,}\.eyJ[\w-]{15,}\.[\w-]{20,}",
    "clé privée": rb"-----BEGIN [A-Z ]*PRIVATE KEY",
}
INTERDITS = re.compile(r"(^|/)(\.env(?!\.example$)(\..*)?|\.venv|node_modules|\.n8n-data|\.models|runtime|.*\.(pem|sqlite|log|zip|7z|rar))(/|$)")


def git(*arguments) -> bytes:
    return subprocess.run(["git", "-c", "core.quotepath=off", *arguments], cwd=RACINE, stdout=subprocess.PIPE, check=True).stdout


def valeurs_locales() -> dict:
    """Secrets de ce PC, tels quels et en base64 (trois formes, selon ce qui précède la valeur)."""
    if not (RACINE / ".env").exists():
        return {}
    cherchees = {}
    for nom, valeur in lire_env().items():
        if re.search("KEY|TOKEN|PASSWORD|SECRET", nom) and len(valeur) >= 8:
            cherchees[nom] = valeur.encode()
            for i, debut in enumerate((0, 2, 3)):
                cherchees[f"{nom} (base64, {i})"] = base64.b64encode(bytes(i) + valeur.encode()).rstrip(b"=")[debut:-1]
    return cherchees


def contenus():
    """Fichiers que Git publierait, puis tous les objets de l'historique, même abandonnés."""
    for nom in git("ls-files", "-co", "--exclude-standard", "-z").decode().split("\0"):
        if nom and (RACINE / nom).is_file():
            yield "fichier " + nom, (RACINE / nom).read_bytes()
    chemins = dict(l.split(" ", 1) for l in git("rev-list", "--objects", "--all").decode().splitlines() if " " in l)
    flux = git("cat-file", "--batch", "--batch-all-objects")
    while flux:
        entete, flux = flux.split(b"\n", 1)
        objet, genre, taille = entete.decode().split()
        contenu, flux = flux[:int(taille)], flux[int(taille) + 1:]
        if genre != "tree":
            yield f"historique, {genre} {objet[:10]} {chemins.get(objet, '')}".rstrip(), contenu


def main() -> int:
    valeurs, trouves, lus = valeurs_locales(), [], 0
    for endroit, contenu in contenus():
        lus += 1
        if b"\0" in contenu:  # fichier texte enregistré en UTF-16, par exemple avec « > » dans PowerShell
            contenu += contenu.replace(b"\0", b"")
        trouves += [f"{nom} : {endroit}" for nom, valeur in valeurs.items() if valeur in contenu]
        trouves += [f"{nom} : {endroit}" for nom, forme in FORMES.items() if re.search(forme, contenu)]
    noms = set(git("log", "--all", "--name-only", "--format=").decode().splitlines()) | set(git("ls-files").decode().splitlines())
    trouves += [f"fichier interdit : {nom}" for nom in sorted(noms) if INTERDITS.search(nom)]

    if not valeurs:
        print("Pas de fichier .env ici : seules les formes de clés connues ont été cherchées.")
    print(f"{lus} contenus lus, {len(valeurs) // 4} valeurs locales et {len(FORMES)} formes de clés cherchées.")
    print("\n".join(["SECRETS TROUVÉS, NE PAS PUBLIER :", *trouves]) if trouves else "Aucun secret trouvé.")
    return 1 if trouves else 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (FileNotFoundError, subprocess.CalledProcessError):
        raise SystemExit("Rien n'a été vérifié : il faut Git et un dossier créé par « git clone » ou « git init ».")
