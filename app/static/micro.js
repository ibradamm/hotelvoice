/** Oreilles de l'interface : ouvrir le bon micro, mesurer le niveau, savoir quand la personne a fini de parler. */

export const AUCUN_MICRO = "Windows ne détecte aucun micro. Connectez un casque ou des écouteurs, puis réessayez. Vous pouvez aussi écrire votre question.";

function expliquer(e) {
  if (e.name === "NotFoundError") return AUCUN_MICRO;
  if (e.name === "NotAllowedError" && /system/i.test(e.message)) return "Windows bloque le micro. Ouvrez Paramètres, Confidentialité, Microphone, puis autorisez les applications de bureau.";
  if (e.name === "NotAllowedError") return "Chrome bloque le micro pour ce site. Cliquez sur l'icône à gauche de l'adresse, autorisez le micro, puis réessayez.";
  if (e.name === "NotReadableError") return "Le micro est occupé ou en panne. Fermez Teams, Zoom ou l'application qui l'utilise, puis réessayez.";
  return "Le micro n'a pas pu s'ouvrir. Réessayez, ou écrivez votre question.";
}

/** Ouvre le micro choisi ; s'il a disparu (écouteurs éteints), prend celui par défaut. */
export async function ouvrirMicro(id) {
  if (!navigator.mediaDevices?.getUserMedia) throw new Error("Ouvrez http://127.0.0.1:8000 dans Chrome pour utiliser le micro.");
  const audio = { echoCancellation: true, noiseSuppression: true, autoGainControl: true };
  if (id) audio.deviceId = { exact: id };
  try { return await navigator.mediaDevices.getUserMedia({ audio }); }
  catch (e) {
    if (id && (e.name === "OverconstrainedError" || e.name === "NotFoundError")) return ouvrirMicro("");
    throw new Error(expliquer(e));
  }
}

export async function listerMicros() {
  const tous = await navigator.mediaDevices?.enumerateDevices().catch(() => []) || [];
  return tous.filter((d) => d.kind === "audioinput");
}

/** Nom lisible d'un micro ou d'une piste : Chrome ajoute « Par défaut - » devant celui de Windows. */
export const nomMicro = (m) => m.label.replace(/^(default|par défaut|communications) - /i, "") || "choisi";

/** Appelle surNiveau(volume, onde) toutes les 50 ms. Renvoie la fonction qui arrête la mesure. */
export function mesurer(flux, surNiveau) {
  const contexte = new AudioContext(), analyse = contexte.createAnalyser(), onde = new Float32Array(2048);
  analyse.fftSize = onde.length;
  contexte.createMediaStreamSource(flux).connect(analyse);
  const minuterie = setInterval(() => {
    analyse.getFloatTimeDomainData(onde);
    surNiveau(Math.sqrt(onde.reduce((s, v) => s + v * v, 0) / onde.length), onde);
  }, 50);
  return () => { clearInterval(minuterie); contexte.close(); };
}

/**
 * Détection de fin de parole. On parle quand le volume dépasse nettement le bruit de fond.
 * Le bruit de fond est appris en direct : il descend tout de suite et remonte lentement.
 */
export class DetecteurParole {
  static VOLUME_MIN = 0.012;
  static SILENCE_FIN_MS = 1700;   // assez long pour une hésitation au milieu d'une phrase
  static ATTENTE_MAX_MS = 9000;
  static ATTENTE_MUET_MS = 5000;  // laisse le temps à des écouteurs Bluetooth de se réveiller
  static SIGNAL_MIN = 1e-5;       // un vrai micro capte toujours un souffle ; en dessous, il est coupé ou virtuel
  static MESURE_MAX_MS = 200;     // PC figé un instant : une mesure en retard ne vaut pas un long silence
  bruit = Infinity; parole = 0; silence = 0; muet = true;

  /** Renvoie "fin" (la personne s'est tue), "rien" (personne n'a parlé), "muet" (aucun signal) ou "" (on continue). */
  ajouter(volume, ecart) {
    const ms = Math.min(ecart, DetecteurParole.MESURE_MAX_MS);
    if (volume > DetecteurParole.SIGNAL_MIN) this.muet = false;
    this.bruit = Math.min(volume, this.bruit * 1.01 + 1e-5);
    if (volume > Math.max(DetecteurParole.VOLUME_MIN, this.bruit * 3)) { this.parole += ms; this.silence = 0; }
    else this.silence += ms;
    if (this.parole >= 300) return this.silence >= DetecteurParole.SILENCE_FIN_MS ? "fin" : "";
    if (this.muet && this.silence >= DetecteurParole.ATTENTE_MUET_MS) return "muet";
    return this.silence >= DetecteurParole.ATTENTE_MAX_MS ? "rien" : "";
  }
}
