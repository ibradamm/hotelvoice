"""Oreilles et bouche : transcription (Groq Whisper) et synthèse vocale (edge-tts)."""
import asyncio
import os
import re
import socket

import aiohttp
import edge_tts
import httpx

URL_STT = "https://api.groq.com/openai/v1/audio/transcriptions"
MODELES_STT = ["whisper-large-v3-turbo", "whisper-large-v3"]  # le second sert de secours
VOCABULAIRE = ("Palais Zafir, Marrakech, Chambre Classique, Chambre Deluxe Patio, Suite Junior Atlas, "
               "Suite Royale, hammam, dirhams, devis.")
RELANCE_VOIX_S = 3  # le premier son arrive d'habitude en 1 à 3 s


class ErreurVoix(RuntimeError):
    pass


async def transcrire(client: httpx.AsyncClient, audio: bytes, nom: str) -> str:
    erreur = "service injoignable"
    for modele in MODELES_STT:
        try:
            r = await client.post(
                URL_STT, headers={"Authorization": f"Bearer {os.environ['GROQ_API_KEY']}"}, timeout=30,
                files={"file": (nom, audio)},
                data={"model": modele, "language": "fr", "temperature": "0",
                      "prompt": VOCABULAIRE, "response_format": "verbose_json"})
        except httpx.HTTPError:
            continue
        if r.status_code == 200:
            # Whisper peut inventer du texte sur un silence : on écarte ces segments.
            segments = r.json().get("segments") or []
            return " ".join(s["text"].strip() for s in segments if s.get("no_speech_prob", 0) < 0.6).strip()
        if r.status_code == 400:
            raise ErreurVoix("Fichier audio illisible.")
        erreur = "quota atteint" if r.status_code == 429 else f"erreur {r.status_code}"
    raise ErreurVoix(f"Transcription indisponible ({erreur}).")


def nettoyer_pour_voix(texte: str) -> str:
    """Retire ce qui se lit mal à voix haute : Markdown, URL, emojis, références de devis, sigles."""
    texte = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", texte)
    texte = re.sub(r"https?://\S+|www\.\S+", "", texte)
    texte = re.sub(r"[\s(]*\bPZ-[0-9A-F]{6}\b\)?", "", texte)
    texte = re.sub(r"^\s*(?:[-*•]|#{1,6}|\d+\.)\s+", "", texte, flags=re.M)
    texte = re.sub(r"[*_`#|>]", " ", texte)
    texte = re.sub(r"[\U0001F000-\U0001FFFF\u2600-\u27BF\uFE0F]", "", texte)
    texte = re.sub(r"(?<=\d)[\s\u00a0\u202f](?=\d{3}\b)", "", texte)   # 10 720 -> 10720
    texte = re.sub(r"\b(?:MAD|DH)\b", "dirhams", texte)
    texte = re.sub(r"\bm²", "mètres carrés", texte)
    texte = re.sub(r"\s+", " ", texte)
    return re.sub(r"\s+([.,])", r"\1", texte).strip()


async def _audio(texte: str, famille: int):
    async with aiohttp.TCPConnector(family=famille) as connexion:
        voix = os.getenv("TTS_VOICE", "fr-FR-DeniseNeural")
        async for morceau in edge_tts.Communicate(texte, voix, connector=connexion).stream():
            if morceau["type"] == "audio":
                yield morceau["data"]


async def synthetiser(texte: str):
    """Générateur de morceaux MP3 : la lecture commence avant la fin de la synthèse.

    Mesuré sur le réseau de test : en IPv6, une connexion sur deux au service vocal se perd pendant 3 à 18 s.
    On passe donc d'abord par IPv4. Sans aucun son après RELANCE_VOIX_S, une autre connexion part et la première prête gagne.
    """
    texte, familles, essais = nettoyer_pour_voix(texte), [socket.AF_INET, socket.AF_UNSPEC], {}
    try:
        while familles or essais:
            if familles:
                flux = _audio(texte, familles.pop(0))
                essais[asyncio.ensure_future(anext(flux))] = flux
            prets, _ = await asyncio.wait(essais, timeout=RELANCE_VOIX_S if familles else None,
                                          return_when=asyncio.FIRST_COMPLETED)
            for premier in prets:
                flux = essais.pop(premier)
                if premier.exception():
                    continue
                yield premier.result()
                async for morceau in flux:
                    yield morceau
                return
        raise ErreurVoix("Synthèse vocale indisponible.")
    finally:
        for premier in essais:
            premier.cancel()
