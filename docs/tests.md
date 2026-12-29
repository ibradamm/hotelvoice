# Tests et mesures

```powershell
.venv\Scripts\python -m pytest                      # règles métier et API, sans réseau
.venv\Scripts\python scripts\evaluer_rag.py         # qualité de la recherche dans les documents
.venv\Scripts\python tests\e2e_direct.py            # chaîne vocale complète, application lancée, consomme du quota gratuit
.venv\Scripts\python scripts\verifier_secrets.py    # clés oubliées dans les fichiers ou l'historique Git
```

Mesures des 28 et 29 décembre 2026, sur une connexion domestique lente :

| Contrôle | Résultat |
|---|---|
| Tests unitaires et API | 102 sur 102 |
| Recherche | 21 sections attendues sur 21 dans les 4 premiers extraits, 8 questions hors sujet sur 8 écartées, 4 questions de suite sur 4 |
| Chaîne vocale, voix de synthèse | 9 échanges sur 9 avec Gemini, 4 sur 4 avec Groq en modèle principal |
| Fin de l'enregistrement au premier son, sans navigateur | 1,2 à 5,9 s |
| Question au premier son, dans Chrome | Réponses du LLM : 3,5 à 13,0 s pour 13 sur 14, 21 s une fois. Relais humain, sans LLM : 1,2 s |
| Installation complète dans un dossier neuf, sans cache | 12 minutes |
| Relance de `installer.bat` sur une installation abîmée | Tout est réparé, en 9 à 10 minutes si n8n est à retélécharger |

n8n et la recherche ajoutent environ 0,1 s. L'essentiel de l'attente vient des services gratuits Gemini et edge-tts :

- **Gemini :** n8n l'appelle à travers FastAPI, qui abandonne au bout de 8 s par appel (`GEMINI_DELAI_S`) ou en cas de quota dépassé. Groq répond alors à sa place. Sans cette limite, l'échange le plus lent avait duré 43 s.
- **edge-tts :** les connexions IPv6 au service vocal se perdaient environ une fois sur deux sur ce réseau. L'application passe d'abord par IPv4 et relance une connexion après 3 s sans son. Au bout de 6 s, la voix du navigateur prend le relais.
