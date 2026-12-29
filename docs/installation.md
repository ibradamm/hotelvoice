# Installer HotelVoice AI sur un nouveau PC Windows

Prévoir de 15 à 45 minutes selon la connexion. L'essentiel est du téléchargement, sans intervention.

## Ce qu'il faut

- Windows 10 ou 11 sur un PC Intel ou AMD en 64 bits, avec environ 4 Go libres. Les PC à processeur ARM (Snapdragon) ne conviennent pas : n8n ne s'y installe pas.
- Google Chrome, un micro et une connexion internet.
- Deux clés gratuites, à créer avant de commencer :
  - **Groq** (obligatoire : transcription et modèle de secours) : <https://console.groq.com/keys>
  - **Gemini** (conseillée : modèle principal) : <https://aistudio.google.com/apikey>

Python 3.12 et Node.js 24 sont aussi nécessaires, dans ces versions précises. S'ils manquent, l'installateur propose de les ajouter avec `winget`, le gestionnaire de logiciels de Windows. L'ajout de Node.js demande une autorisation d'administrateur.

## 1. Récupérer le projet

Choisir un dossier court, hors de OneDrive, par exemple `C:\dev\hotelvoice-ai`. Un chemin long peut faire échouer l'installation de n8n.

- **Avec Git :** `git clone https://github.com/ibradamm/hotelvoice.git C:\dev\hotelvoice-ai`
- **Sans Git :** sur la page GitHub, bouton « Code », puis « Download ZIP ». Vérifier que le ZIP vient bien de ce dépôt, puis clic droit dessus, « Propriétés », cocher « Débloquer », « OK » : Windows ne bloquera pas les fichiers `.bat`. Extraire le contenu dans `C:\dev\hotelvoice-ai`, de sorte que `installer.bat` soit directement dans ce dossier.

## 2. Installer

Double-cliquer sur `installer.bat`. Si Windows affiche « Windows a protégé votre ordinateur », c'est parce que le fichier vient d'internet et n'est pas signé : cliquer sur « Informations complémentaires », puis « Exécuter quand même ». Ne pas désactiver l'antivirus.

| Étape | Ce qui se passe |
|---|---|
| 1. PC | Contrôle de Windows, de la place, des ports 8000 et 5678 et de l'emplacement du dossier |
| 2. Node.js | Installation proposée si la version 24 manque. Une version plus récente doit d'abord être désinstallée |
| 3. Python | Création de `.venv` et installation de `requirements.txt`. Visual C++ Redistributable, de Microsoft, est proposé s'il manque |
| 4. n8n | Téléchargement de n8n dans le projet. C'est l'étape la plus longue |
| 5. Clés | Les deux clés sont demandées, puis vérifiées auprès de Groq et de Google |
| 6. Application | Téléchargement du modèle de recherche, puis création du compte n8n et import du workflow |
| 7. Contrôle | Les tests automatiques doivent tous passer |

Pour coller une clé, faire un clic droit dans la fenêtre, puis Entrée. Rien ne s'affiche, c'est voulu. Les clés sont écrites dans `.env`, un fichier qui reste sur le PC et que Git ignore.

Si l'installation s'interrompt, relancer `installer.bat` : ce qui est déjà fait est conservé.

## 3. Lancer

1. Double-cliquer sur `demarrer.bat` et attendre la ligne « Application startup complete » (10 à 60 secondes).
2. Ouvrir <http://127.0.0.1:8000> dans Chrome. La pastille doit indiquer « Concierge disponible ».
3. Ouvrir les réglages, choisir le micro et cliquer sur « Tester le micro ». Autoriser le micro quand Chrome le demande.
4. Cliquer sur « Parler » et demander : « À quelle heure est servi le petit-déjeuner ? »

Garder la fenêtre noire ouverte pendant l'utilisation. La fermer arrête l'application et n8n. L'éditeur n8n est sur <http://127.0.0.1:5678> ; ses identifiants, créés à l'installation, sont dans `.env`.

## Entretien

Fermer d'abord l'application dans tous les cas.

- **Mettre à jour :** `git pull`, ou remplacer les fichiers par ceux du nouveau ZIP en gardant `.env`. Relancer ensuite `installer.bat`.
- **Changer une clé :** la modifier dans `.env`, puis relancer `installer.bat`. Il redemande aussi toute clé refusée.
- **Changer de PC :** refaire une installation complète. Pour garder les mêmes clés, copier `.env` dans le nouveau dossier avant de lancer `installer.bat`. Ne jamais l'envoyer par e-mail ni le publier.
- **Désinstaller :** supprimer le dossier du projet. Il contient tout, sauf Python, Node.js, Visual C++ et les téléchargements gardés en cache par npm et pip.

## En cas de problème

| Symptôme | Solution |
|---|---|
| « Le port 8000 (ou 5678) est déjà occupé » | Une fenêtre `demarrer.bat` est encore ouverte : la fermer. Sinon, redémarrer le PC |
| Python ou Node.js ne s'installe pas | Les installer depuis [la page de Python 3.12.10](https://www.python.org/downloads/release/python-31210/) (fichier « Windows installer (64-bit) ») et [celle de Node.js 24](https://nodejs.org/dist/latest-v24.x/) (fichier `node-v24…-x64.msi`), puis relancer |
| « Node.js 26 est trop récent » | n8n 2.49.9 ne s'installe qu'avec Node.js 24. Désinstaller l'autre version dans Paramètres > Applications, puis relancer |
| « n8n n'a pas pu être téléchargé » | Relancer sur une connexion plus stable. Avec un chemin long ou OneDrive, déplacer le dossier dans `C:\dev` |
| « Clé … : refusée » | En créer une nouvelle et la coller entière, sans espace |
| « Clé … : non vérifiée » | Le service ne répond pas : l'installation continue et la clé est gardée |
| « Clé Groq manquante » dans l'application | Relancer `installer.bat` |
| « n8n est arrêté » | Relancer `demarrer.bat` et lire `runtime\n8n.log` |
| L'éditeur n8n refuse le mot de passe de `.env` | `.env` a été recréé après l'installation. Fermer l'application, supprimer le dossier `.n8n-data`, puis relancer `installer.bat` |
| « Windows ne détecte aucun micro » | Brancher un casque ou connecter des écouteurs, puis « Réessayer ». On peut aussi écrire la question |

## Installation manuelle

Ces commandes font la même chose qu'`installer.bat`, dans PowerShell, à partir du dossier du projet. Il faut Python 3.12 et Node.js 24, pas une version plus récente :

```powershell
py -3.12 -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
npm.cmd ci
copy .env.example .env        # puis y écrire GROQ_API_KEY et GEMINI_API_KEY
.venv\Scripts\python scripts\installer_n8n.py
.\demarrer.bat
```

`scripts\installer_n8n.py` crée le compte n8n local, chiffre les identifiants, puis importe et publie `n8n\workflow.json`. Le relancer, application fermée, après avoir changé une clé, le workflow ou le modèle principal (`LLM_PRINCIPAL=groq` dans `.env` pour que Groq réponde en premier).

## Avant de publier une modification

```powershell
.venv\Scripts\python scripts\verifier_secrets.py
```

Ce script cherche les vraies clés du PC et les formes de clés connues dans les fichiers et dans tout l'historique Git. Ne publier que s'il répond « Aucun secret trouvé ». Si une clé a déjà été publiée, la révoquer d'abord sur le site du service : la retirer du dépôt ne suffit pas.

Si l'alerte cite un « blob » sans nom de fichier, la clé a été retirée mais Git en garde une copie locale. Si rien n'a encore été envoyé, l'effacer avec ces commandes, puis relancer le contrôle :

```powershell
git reflog expire --expire=now --all
git gc --prune=now
```
