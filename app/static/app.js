/** Interface de HotelVoice : une question (voix ou texte) -> /api/chat -> réponse affichée puis lue. */
import { AUCUN_MICRO, DetecteurParole, listerMicros, mesurer, nomMicro, ouvrirMicro } from "./micro.js";
import * as C from "./conversations.js";

const $ = (id) => document.getElementById(id);
const { reglages, regler } = C;
const lecteur = $("lecteur");
const etroit = matchMedia("(max-width: 1240px)"), empile = matchMedia("(max-width: 900px)");
const DUREE_MAX_MS = 60000;
const AUDIO_MAX_OCTETS = 20 * 1024 * 1024;

let etat = "repos";              // repos, demande (autorisation du micro), ecoute, reflexion, parole
let conversation = C.nouvelle();
let depuis = -500;               // moment du dernier changement d'état
let demarrage = import.meta.url.split("/").at(-2);  // démarrage du serveur, lu dans l'adresse de ce fichier : la mémoire de n8n ne lui survit pas
let nombreMicros = null;          // inconnu tant que Chrome n'a pas répondu
let ecoute = null;               // enregistrement en cours
let requete = null;              // question en cours, annulable
let finLecture = null;           // termine la lecture en cours
const enCours = new Map();       // questions qui attendent leur réponse, par conversation
const puces = new WeakMap();     // bouton « détails » de chaque réponse

// --- Outils d'affichage ---
/** Crée un élément ; le texte passe toujours par textContent (aucune injection HTML possible). */
function el(balise, texte = "", classe = "") {
  const e = document.createElement(balise);
  e.textContent = texte;
  if (classe) e.className = classe;
  return e;
}
function icone(nom) {
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg"), use = document.createElementNS("http://www.w3.org/2000/svg", "use");
  use.setAttribute("href", "#i-" + nom);
  svg.setAttribute("aria-hidden", "true");
  svg.append(use);
  return svg;
}
function bouton(libelle, action, classe = "", nomIcone = "") {
  const b = el("button", nomIcone ? "" : libelle, classe);
  b.type = "button";
  if (nomIcone) { b.append(icone(nomIcone)); b.title = libelle; b.setAttribute("aria-label", libelle); }
  b.onclick = action;
  return b;
}
/** Action irréversible : le premier clic demande confirmation, le second agit. */
function confirmer(b, question, action) {
  const initial = [...b.childNodes], nom = b.getAttribute("aria-label");
  const montrer = (arme) => { b.classList.toggle("arme", arme); b.replaceChildren(...(arme ? [question] : initial)); if (nom) b.setAttribute("aria-label", arme ? question : nom); };
  const desarmer = () => montrer(false);
  b.onblur = b.onmouseleave = desarmer;
  b.onclick = (e) => {
    e.stopPropagation();
    if (e.detail > 1) return;  // un double clic ne vaut pas une confirmation
    if (b.classList.contains("arme")) { desarmer(); return action(); }
    montrer(true);
  };
}
/** Message au-dessus de la saisie, avec une action possible. Sans argument : l'efface. */
function signaler(message = "", libelle = "", action = null) {
  const zone = $("erreur");
  zone.hidden = !message;
  zone.dataset.message = message;
  zone.replaceChildren(el("span", message));
  if (action) zone.append(bouton(libelle, () => { signaler(); action(); }, "action"));
  zone.append(bouton("Fermer le message", () => signaler(), "rond", "fermer"));
}
const defiler = () => $("fin").scrollIntoView({ block: "end" });
const secondes = (ms) => (ms / 1000).toFixed(1).replace(".", ",") + " s";
const compter = (n, mot) => `${n} ${mot}${n > 1 ? "s" : ""}`;
const mad = (n) => n.toLocaleString("fr-FR") + "\u00a0MAD";
const jour = (s) => s.split("-").reverse().join("/");
/** « 10020 MAD » devient « 10 020 MAD », insécable ; un éventuel reste de Markdown est retiré. */
const embellir = (texte) => texte.replace(/\*\*|__|`/g, "").replace(/\b(\d{4,}) ?(?=MAD|dirhams)/g, (_, n) => Number(n).toLocaleString("fr-FR") + "\u00a0")
  .replace(/(\d) (?=\d{3}\b|MAD|h\b)/g, "$1\u00a0");

// --- États et bouton principal ---
const BOUTONS = {
  parler: ["Parler", "micro", () => ecouter()],
  annuler: ["Annuler", "fermer", () => annulerEcoute()],
  envoyer: ["Envoyer", "envoi", () => ecoute?.finir(true)],
  ecrire: ["Envoyer", "envoi", () => envoyerTexte()],
  arreter: ["Arrêter", "stop", () => requete?.abort()],
  interrompre: ["Interrompre", "stop", () => arreterLecture()],
};
function actionPrincipale() {
  if (etat === "demande") return "annuler";
  if (etat === "ecoute") return "envoyer";
  if (etat === "reflexion") return "arreter";
  if ($("texte").value.trim()) return "ecrire";
  return etat === "parole" ? "interrompre" : "parler";
}
function majBouton() {
  const [libelle, nomIcone] = BOUTONS[actionPrincipale()];
  $("micro-texte").textContent = libelle;
  $("micro-icone").setAttribute("href", "#i-" + nomIcone);
  if (etat === "repos") $("etat").textContent = $("texte").value.trim() ? "Entrée pour envoyer" : nombreMicros === 0 ? "Aucun micro détecté" : "Appuyez sur Parler";
}
function changerEtat(nouveau, texte = "") {
  if (nouveau !== etat) depuis = performance.now();
  etat = nouveau;
  $("fichier").disabled = !["repos", "parole"].includes(nouveau);
  document.body.dataset.etat = nouveau;
  $("etat").textContent = texte;
  majBouton();
}
/** Le bouton change de rôle sous le curseur (envoi automatique, double clic) : juste après, un clic visait souvent l'ancien rôle. */
function cliquerPrincipal(e) {
  const action = actionPrincipale(), sansRisque = ["parler", "ecrire", "interrompre"].includes(action) || !e.detail;  // detail vaut 0 au clavier
  if (performance.now() - depuis < 500 && (e.detail > 1 || action === "arreter" || !sansRisque)) return;
  BOUTONS[action][2]();
}
/** Échap ou bouton : arrête ce qui est en cours, quel que soit l'état. */
function toutArreter() {
  annulerEcoute();
  requete?.abort();
  arreterLecture();
}

// --- Serveur ---
async function appeler(url, options) {
  let r;
  try { r = await fetch(url, options); }
  catch (e) {
    if (e.name === "AbortError") throw e;
    throw new Error("Le serveur ne répond pas. Relancez demarrer.bat, puis réessayez.");
  }
  const corps = await r.json().catch(() => ({}));
  if (!r.ok) throw Object.assign(new Error(typeof corps.detail === "string" ? corps.detail : "Demande refusée par le serveur."), { code: r.status });
  return corps;
}
async function verifierService() {
  const s = $("service");
  try {
    const e = await appeler("/api/etat");
    const pret = e.n8n && e.stt;
    demarrage = e.demarrage;
    s.className = "service " + (pret ? "ok" : "ko");
    s.textContent = pret ? "Concierge disponible" : !e.n8n ? "n8n est arrêté" : "Clé Groq manquante";
  } catch { s.className = "service ko"; s.textContent = "Serveur arrêté"; }
}

// --- Micro ---
async function majMicros() {
  const micros = await listerMicros();
  nombreMicros = micros.length;
  const defaut = micros.find((m) => m.deviceId === "default" && m.label);
  const options = micros.length ? [new Option(defaut ? `Par défaut : ${nomMicro(defaut)}` : "Micro par défaut de Windows", ""), ...micros.filter((m) => !["default", "communications", ""].includes(m.deviceId))
    .map((m, i) => new Option(m.label || `Micro ${i + 1}`, m.deviceId))] : [new Option("Aucun micro détecté", "")];
  $("choix-micro").replaceChildren(...options);
  $("choix-micro").disabled = !micros.length;
  $("choix-micro").value = options.some((o) => o.value === reglages.micro) ? reglages.micro : "";
  if (nombreMicros && $("erreur").dataset.message === AUCUN_MICRO) signaler();  // le micro vient d'être branché
  majBouton();
}

const microMuet = (nom) => `Le micro « ${nom} » n'envoie aucun son. Vérifiez qu'il n'est pas coupé, ou choisissez-en un autre.`;

async function ecouter() {
  toutArreter();
  signaler();
  const moi = ecoute = {};
  changerEtat("demande", "Autorisez le micro si Chrome le demande");
  let flux;
  try { flux = await ouvrirMicro(reglages.micro); }
  catch (e) {
    if (ecoute !== moi) return;
    ecoute = null;
    changerEtat("repos");
    return signaler(e.message, "Réessayer", ecouter);
  }
  if (ecoute !== moi) return flux.getTracks().forEach((p) => p.stop());  // annulé pendant la demande

  const enregistreur = new MediaRecorder(flux), morceaux = [], detecteur = new DetecteurParole(), micro = nomMicro(flux.getAudioTracks()[0]);
  const invite = reglages.envoiAuto ? "Je vous écoute. J'envoie dès que vous vous taisez" : "Je vous écoute. Appuyez sur Envoyer";
  let avant = performance.now(), envoyer = false, sansSignal = false;
  moi.finir = (envoi) => {
    if (ecoute !== moi) return;
    ecoute = null;
    envoyer = envoi;
    clearTimeout(limite);
    arreterMesure();
    document.body.style.removeProperty("--volume");
    enregistreur.stop();
    changerEtat("repos");
  };
  enregistreur.ondataavailable = (e) => morceaux.push(e.data);
  enregistreur.onstop = () => {
    flux.getTracks().forEach((p) => p.stop());
    if (envoyer && detecteur.muet && detecteur.silence > 1000) return signaler(microMuet(micro), "Choisir un micro", ouvrirReglages);
    if (envoyer) traiterAudio(new File(morceaux, "question.webm", { type: enregistreur.mimeType }), true);
  };
  flux.getAudioTracks()[0].onended = () => moi.finir(true);  // micro débranché : on garde ce qui a été dit
  const limite = setTimeout(() => moi.finir(true), DUREE_MAX_MS);
  const arreterMesure = mesurer(flux, (volume, onde) => {
    const maintenant = performance.now(), avis = detecteur.ajouter(volume, maintenant - avant);
    avant = maintenant;
    dessinerOnde(onde);
    document.body.style.setProperty("--volume", Math.min(volume * 4, 0.5).toFixed(2));  // l'aurore et le bouton suivent la voix
    if (sansSignal !== detecteur.sansSignal) {  // prévenir sans couper : des écouteurs peuvent se réveiller tard
      sansSignal = detecteur.sansSignal;
      $("etat").textContent = sansSignal ? `Aucun son ne vient du micro « ${micro} »` : invite;
    }
    if (!reglages.envoiAuto) return;
    if (avis === "fin") moi.finir(true);
    if (avis !== "rien") return;
    moi.finir(false);
    if (detecteur.muet) signaler(microMuet(micro), "Choisir un micro", ouvrirReglages);
    else signaler(`Je n'ai rien entendu avec le micro « ${micro} ». Parlez plus près, ou choisissez-en un autre dans les réglages.`, "Réessayer", ecouter);
  });
  enregistreur.start();
  changerEtat("ecoute", invite);
  majMicros();  // les noms des micros sont lisibles une fois l'autorisation donnée
}
function annulerEcoute() {
  if (ecoute?.finir) return ecoute.finir(false);
  if (ecoute) { ecoute = null; changerEtat("repos"); }
}
function dessinerOnde(onde) {
  const toile = $("onde"), c = toile.getContext("2d");
  c.clearRect(0, 0, toile.width, toile.height);
  c.strokeStyle = getComputedStyle(document.documentElement).getPropertyValue("--accent");
  c.lineWidth = 3;
  c.beginPath();
  onde.forEach((v, i) => c.lineTo((i / onde.length) * toile.width, toile.height * (0.5 + Math.max(-0.48, Math.min(0.48, v * 1.5)))));
  c.stroke();
}

// --- Une question, une réponse ---
/** Enveloppe commune : une seule requête à la fois, annulable, avec un message d'attente dans le fil. */
async function patienter(texte, travail, envoi = {}) {
  const controle = requete = envoi.controle = new AbortController();
  const attente = envoi.attente = el("div", "", "bulle attente"), message = el("em", texte);
  attente.append(el("small", "Yasmine, concierge"), message, el("i"), el("i"), el("i"));
  $("tours").append(attente);
  defiler();
  const lenteur = setTimeout(() => { message.textContent = "Le service gratuit est lent, encore un instant"; }, 8000);
  changerEtat("reflexion", "Échap pour arrêter");
  const resultat = { valeur: null, erreur: null, actuelle: true };
  try { resultat.valeur = await travail(controle.signal); }
  catch (e) { resultat.erreur = controle.signal.aborted ? new Error("Réponse arrêtée.") : e; }
  clearTimeout(lenteur);
  attente.remove();
  resultat.actuelle = requete === controle;  // faux si une autre conversation a été ouverte entre-temps
  if (resultat.actuelle) { requete = null; changerEtat("repos"); }
  return resultat;
}

async function traiterAudio(fichier, duMicro = false) {
  signaler();
  if (fichier.size > AUDIO_MAX_OCTETS) return signaler("Ce fichier dépasse 20 Mo. Choisissez un enregistrement plus court.");
  arreterLecture();
  const debut = performance.now(), corps = new FormData();
  corps.append("audio", fichier);
  let arretVisible = 0;
  const { valeur, erreur, actuelle } = await patienter("Transcription de votre voix", (signal) => {
    arretVisible = depuis;
    return appeler("/api/transcribe", { method: "POST", body: corps, signal });
  });
  if (!actuelle) return valeur && signaler("Votre question dictée n'a pas été envoyée.", "La reprendre", () => reprendre(valeur.texte));
  // Rien d'audible : on réécoute. Panne : on renvoie le même enregistrement.
  if (erreur) return signaler(erreur.message, "Réessayer", duMicro && erreur.code === 422 ? ecouter : () => traiterAudio(fichier, duMicro));
  poser(valeur.texte, debut, valeur.stt_ms);
  depuis = arretVisible;  // pour la personne, « Arrêter » est affiché depuis la transcription
}
/** Remet une question dans la zone de saisie pour la corriger. */
function reprendre(texte) {
  annulerEcoute();
  $("texte").value = texte;
  ajusterSaisie();
  $("texte").focus();
}
function envoyerTexte() {
  const texte = $("texte").value.trim();
  if (texte && etat === "demande") annulerEcoute();
  if (!texte || !["repos", "parole"].includes(etat)) return;
  $("texte").value = "";
  ajusterSaisie();
  poser(texte);
}

async function poser(texte, debut = performance.now(), stt_ms = null) {
  const sienne = conversation;
  arreterLecture();
  signaler();
  $("suites").replaceChildren();
  const tour = { question: texte, oral: stt_ms !== null, reprise: C.estOubliee(sienne, demarrage), demarrage };
  document.querySelector("#tours > .reprise")?.remove();  // la bulle porte déjà l'avertissement
  const envoi = { conversation: sienne, bulle: afficherQuestion(tour) };
  if (!sienne.tours.length) sienne.titre = texte;
  sienne.attente = tour;  // enregistrée dès l'envoi, gardée jusqu'à la question suivante même après une panne ou un rechargement
  C.sauver(sienne);
  enCours.set(sienne.id, envoi);
  afficherListe();
  const { valeur: r, erreur, actuelle } = await patienter("Yasmine cherche la réponse", (signal) => appeler("/api/chat", {
    method: "POST", headers: { "Content-Type": "application/json" }, signal, body: JSON.stringify({ message: texte, sessionId: sienne.id }) }), envoi);
  enCours.delete(sienne.id);
  if (sienne.supprimee || (!actuelle && !C.lister().some((c) => c.id === sienne.id))) return;  // conversation supprimée entre-temps
  if (erreur) {
    if (actuelle) afficherEchec(envoi.bulle, erreur.message, texte);
    return;
  }
  demarrage = tour.demarrage = r.demarrage;
  if (!tour.reprise && C.estOubliee(sienne, demarrage)) {  // le serveur a redémarré pendant que la page restait ouverte
    tour.reprise = true;
    if (actuelle) envoi.bulle.replaceWith(afficherQuestion(tour));
  }
  Object.assign(tour, { r, heure: Date.now(), mesures: { ...r.latences, stt_ms, tts_ms: null, total: performance.now() - debut } });
  delete sienne.attente;
  sienne.tours.push(tour);
  C.sauver(sienne);
  afficherListe();
  if (!actuelle) return;  // rangée dans sa conversation, sans interrompre
  afficherReponse(tour);
  afficherDetails(tour);
  afficherSuites(r);
  defiler();
  if (!reglages.voix) return;
  const avantVoix = performance.now();
  await lire(tour, () => {
    Object.assign(tour.mesures, { tts_ms: performance.now() - avantVoix, total: performance.now() - debut });
    C.sauver(sienne);
    if (conversation !== sienne) return;
    majPuce(tour);
    if (puces.get(tour).getAttribute("aria-pressed") === "true") afficherLatences(tour.mesures);  // sauf si une autre réponse est affichée
  });
}

// --- Voix ---
function lire(tour, auPremierSon = () => {}) {
  arreterLecture();
  changerEtat("parole", "La voix arrive");
  return new Promise((resoudre) => {
    let garde;  // plus aucun son pendant 10 s : la voix du navigateur prend le relais
    const surveiller = () => { clearTimeout(garde); garde = setTimeout(() => lecteur.onerror?.(), 10000); };
    const fin = () => {
      if (finLecture !== fin) return;
      clearTimeout(garde);
      finLecture = null;
      changerEtat("repos");
      resoudre();
    };
    const premierSon = () => { if (finLecture === fin) { $("etat").textContent = "Yasmine vous répond"; auPremierSon(); auPremierSon = () => {}; } };
    finLecture = fin;
    if (tour.demarrage !== demarrage) return voixDuNavigateur(tour.r.reponse, premierSon, fin);  // le serveur a oublié ce tour
    lecteur.onplaying = () => { clearTimeout(garde); premierSon(); };
    lecteur.onwaiting = surveiller;
    lecteur.onended = fin;
    lecteur.onerror = () => {
      if (finLecture !== fin) return;
      clearTimeout(garde);
      lecteur.onerror = lecteur.onwaiting = null;
      lecteur.removeAttribute("src");  // le flux en panne ne doit pas reprendre par-dessus
      lecteur.load();
      signaler("Voix principale indisponible : voix du navigateur utilisée.");
      voixDuNavigateur(tour.r.reponse, premierSon, fin);
    };
    lecteur.src = "/api/tts/" + tour.r.turnId;
    surveiller();
    lecteur.play().catch((e) => { if (e.name === "NotAllowedError" && finLecture === fin) { signaler("Chrome a bloqué le son.", "Écouter", () => lire(tour)); fin(); } });
  });
}
/** Secours : si edge-tts est en panne, la voix du navigateur prend le relais. */
function voixDuNavigateur(texte, premierSon, fin) {
  if (!window.speechSynthesis) { signaler("Voix indisponible : la réponse reste affichée."); return fin(); }
  const parole = new SpeechSynthesisUtterance(texte.replace(/\bMAD\b/g, "dirhams"));
  parole.lang = "fr-FR";
  parole.onstart = premierSon;
  parole.onend = parole.onerror = fin;
  speechSynthesis.speak(parole);
}
function arreterLecture() {
  lecteur.onerror = lecteur.onwaiting = null;
  lecteur.pause();
  window.speechSynthesis?.cancel();
  finLecture?.();
}

// --- Fil de discussion ---
function afficherQuestion(tour) {
  const b = el("div", "", "bulle client"), titre = el("small", tour.oral ? "Vous, transcription de votre voix" : "Vous");
  if (tour.reprise) b.append(el("p", "Reprise : Yasmine ne se souvient plus des échanges ci-dessus.", "reprise"));
  titre.append(bouton("Modifier et renvoyer", () => {
    if (conversation.attente === tour) requete?.abort();  // inutile d'attendre la réponse à une question mal comprise
    reprendre(tour.question);
  }, "discret", "modifier"));
  b.append(titre, el("span", embellir(tour.question)));
  $("tours").append(b);
  return b;
}
function afficherReponse(tour) {
  const { r } = tour, b = el("div", "", "bulle concierge"), pied = el("div", "", "pied");
  b.append(el("small", "Yasmine, concierge"), el("span", embellir(r.reponse)));
  b.append(...(r.tous_devis ?? [r.devis].filter(Boolean)).map(carteDevis));
  const relais = r.outils.find((o) => o.nom === "relais_humain" && o.sortie.succes);
  if (relais) b.append(el("p", `Ticket ${relais.sortie.ticket} transmis à la ${relais.sortie.destinataire}.`, "carte"));
  const puce = bouton("", () => { afficherDetails(tour); montrerVolet(); if (empile.matches) $("outils").parentElement.scrollIntoView(); }, "puce");
  puces.set(tour, puce);
  puce.title = "Voir les outils, les sources et les temps de cette réponse";
  const copier = bouton("Copier", async () => {
    await navigator.clipboard.writeText(r.reponse).then(() => { copier.textContent = "Copié"; }, () => { copier.textContent = "Copie impossible"; });
    setTimeout(() => { copier.textContent = "Copier"; }, 1500);
  }, "lien");
  pied.append(puce, bouton("Réécouter", () => { if (["repos", "parole"].includes(etat)) lire(tour); }, "lien"), copier);
  b.append(pied);
  majPuce(tour);
  $("tours").append(b);
}
function majPuce(tour) {
  const { mesures: m, r } = tour, parties = [m.tts_ms === null ? `Réponse en ${secondes(m.total)}` : `Premier son en ${secondes(m.total)}`];
  if (r.outils.length) parties.push(compter(r.outils.length, "outil"));
  if (r.sources.length) parties.push(compter(r.sources.length, "source"));
  puces.get(tour).textContent = parties.join(", ");
}
function carteDevis(d) {
  const c = el("div", "", "carte"), qui = compter(d.adultes, "adulte") + (d.enfants ? `, ${compter(d.enfants, "enfant")}` : "");
  const options = d.lignes.map((l) => l.libelle).filter((l) => /^(Petit|Transfert)/.test(l)).join(", ");  // distingue deux devis aux mêmes dates
  c.append(el("b", d.chambre), el("p", `Du ${jour(d.arrivee)} au ${jour(d.depart)}, ${compter(d.nuits, "nuit")}, ${qui}`), ...(options ? [el("p", options)] : []), el("strong", mad(d.total)),
    bouton("Détail et QR code", () => { afficherDevis(d); montrerVolet(); $("devis").parentElement.open = true; $("devis").parentElement.scrollIntoView({ block: "start" }); }, "lien"));
  return c;
}
/** La question reste affichée et peut être renvoyée : rien n'est perdu après une panne ou un arrêt. */
function afficherEchec(bulle, message, texte) {
  const note = el("div", "", "echec");
  note.append(el("p", message), bouton("Réessayer", () => { if (!["repos", "parole"].includes(etat)) return; bulle.remove(); note.remove(); poser(texte); }, "lien"));
  $("tours").append(note);
  defiler();
}
function afficherSuites(r) {
  $("suites").replaceChildren(...C.suggestions(r).map((q) => bouton(q, () => proposer(q), "suite")));
}
function proposer(question) {
  if (etat === "reflexion") return;
  toutArreter();
  document.body.classList.remove("menu-ouvert");
  poser(question);
}

// --- Conversations ---
function afficherListe() {
  const lignes = C.lister().map((c) => {
    const ligne = el("div", "", "ligne"), titre = bouton(c.titre, () => { if (c.id !== conversation.id) ouvrir(c.id); document.body.classList.remove("menu-ouvert"); });
    const jeter = bouton("Supprimer cette conversation", null, "discret", "corbeille");
    titre.title = c.titre;
    if (c.id === conversation.id) titre.setAttribute("aria-current", "true");
    confirmer(jeter, "Supprimer ?", () => { C.supprimer(c.id); if (c.id === conversation.id) { conversation.supprimee = true; ouvrir(); } else afficherListe(); });
    ligne.append(titre, jeter);
    return ligne;
  });
  $("historique").replaceChildren(...(lignes.length ? lignes : [el("p", "Vos conversations s'afficheront ici.", "vide")]));
}
/** Ouvre une conversation enregistrée, ou une nouvelle si l'identifiant est absent. */
function ouvrir(id) {
  annulerEcoute();
  arreterLecture();
  signaler();
  const rangee = C.lister().find((c) => c.id === id), envoi = rangee && enCours.get(id);
  conversation = envoi?.conversation || rangee || C.nouvelle();
  requete = envoi?.controle ?? null;  // une réponse attendue ailleurs sera rangée dans sa conversation
  sessionStorage.setItem("ouverte", conversation.id);
  $("tours").replaceChildren();
  $("suites").replaceChildren();
  for (const tour of conversation.tours) { afficherQuestion(tour); afficherReponse(tour); }
  const { attente } = conversation, dernier = conversation.tours.at(-1);
  afficherDetails(dernier);
  if (envoi) {  // retour pendant la réponse : on retrouve la question et l'attente
    envoi.bulle = afficherQuestion(attente);
    $("tours").append(envoi.attente);
  } else if (attente) afficherEchec(afficherQuestion(attente), "Réponse interrompue.", attente.question);
  else if (C.estOubliee(conversation, demarrage)) $("tours").append(el("p", "Yasmine ne se souvient plus de cette conversation : plus d'une heure a passé, ou l'application a redémarré. Rappelez-lui vos dates si vous continuez.", "reprise"));
  else if (dernier) afficherSuites(dernier.r);
  if (dernier || attente) defiler(); else { $("fil").scrollTop = 0; scrollTo(0, 0); }
  afficherListe();
  if (envoi) changerEtat("reflexion", "Échap pour arrêter"); else changerEtat("repos");
}

// --- Panneau de droite ---
function montrerVolet() { document.body.classList.remove("sans-volet"); }

function afficherDetails(tour) {
  document.querySelectorAll(".puce").forEach((p) => p.setAttribute("aria-pressed", !!tour && p === puces.get(tour)));
  if (!tour) {
    $("devis").replaceChildren(el("p", "Le devis et son QR code apparaîtront ici.", "vide"));
    $("outils").replaceChildren(el("p", "Aucun outil appelé pour l'instant.", "vide"));
    $("sources").replaceChildren(el("p", "Les extraits de documents utilisés apparaîtront ici.", "vide"));
    $("latences").replaceChildren(el("p", "Mesuré à chaque question.", "vide"));
    return;
  }
  const { r } = tour;
  const outils = r.outils.map((o) => {
    const d = el("details"), s = el("summary", o.nom);
    s.append(el("span", o.sortie.succes ? `réussi, ${o.ms} ms` : "refusé : " + o.sortie.erreur, o.sortie.succes ? "" : "refus"));
    d.open = true;
    d.append(s, el("h3", "Entrée"), el("pre", JSON.stringify(o.entrees, null, 2)), el("h3", "Sortie"), el("pre", JSON.stringify(o.sortie, null, 2)));
    return d;
  });
  if (r.garde_fou.montants_bloques.length)
    outils.push(el("p", "Garde-fou : montant non vérifié bloqué (" + r.garde_fou.montants_bloques.join(", ") + ")."));
  $("outils").replaceChildren(...(outils.length ? outils : [el("p", "Aucun outil nécessaire pour cette réponse.", "vide")]));

  const sources = r.sources.map((x) => {
    const d = el("details"), s = el("summary", x.section);
    s.append(el("span", `${x.source}, similarité ${x.score.toFixed(2).replace(".", ",")}`));
    d.append(s, el("p", x.texte));
    return d;
  });
  $("sources").replaceChildren(...(sources.length ? sources : [el("p", "Aucun extrait pertinent dans les documents.", "vide")]));

  // Le dernier devis connu à ce moment de la conversation, pas un devis calculé plus tard.
  const passes = conversation.tours.slice(0, conversation.tours.indexOf(tour) + 1);
  const devis = passes.findLast((t) => t.r.devis)?.r.devis;
  if (devis) afficherDevis(devis); else $("devis").replaceChildren(el("p", "Pas encore de devis à ce stade.", "vide"));
  afficherLatences(tour.mesures);
}

function afficherDevis(d) {
  const table = el("table");
  for (const [libelle, montant] of [...d.lignes.map((l) => [l.libelle, l.montant]), ["Total", d.total]]) {
    const ligne = table.insertRow();
    ligne.insertCell().textContent = embellir(libelle);
    ligne.insertCell().textContent = mad(montant);
  }
  const qr = el("img");
  qr.src = d.qr;
  qr.alt = `QR code du devis ${d.devis}, total ${mad(d.total)}`;
  $("devis").replaceChildren(el("p", `${d.chambre}, du ${jour(d.arrivee)} au ${jour(d.depart)}`), table, qr,
    el("p", `Devis ${d.devis}, valable ${d.validite_heures} h. Scannez pour le garder sur votre téléphone.`, "aide"));
}

function afficherLatences(m) {
  const lignes = [["Transcription", m.stt_ms], ["Recherche", m.rag_ms], ["Outils", m.outils_ms], ["n8n et LLM", m.llm_ms], ["Voix", m.tts_ms], [m.tts_ms === null ? "Réponse" : "Premier son", m.total, "total"]];
  $("latences").replaceChildren(...lignes.filter(([, ms]) => ms !== null).map(([nom, ms, classe = ""]) => {
    const ligne = el("div", "", classe), barre = el("i");
    barre.style.width = Math.min(100, (ms / m.total) * 100) + "%";
    ligne.append(el("dt", nom), barre, el("dd", (ms / 1000).toFixed(2).replace(".", ",") + " s"));
    return ligne;
  }));
}

// --- Réglages ---
function appliquerReglages() {
  document.documentElement.dataset.theme = $("theme").value = reglages.theme;
  $("envoi-auto").checked = reglages.envoiAuto;
  $("lecture").checked = reglages.voix;
  $("voix").setAttribute("aria-pressed", reglages.voix);
  $("voix").title = reglages.voix ? "Réponses lues à voix haute" : "Réponses écrites seulement";
  $("voix-icone").setAttribute("href", reglages.voix ? "#i-son" : "#i-muet");
}
function changerVoix(active) {
  regler("voix", active);
  if (!active) arreterLecture();
  appliquerReglages();
}
let finirTest = null;
async function testerMicro() {
  if (finirTest) return finirTest();
  const avis = $("avis-micro"), jauge = $("jauge");
  avis.textContent = "Dites quelques mots.";
  finirTest = () => {};  // un second clic pendant l'ouverture n'ouvre pas un second micro
  let flux, fort = 0, muet = true;
  try { flux = await ouvrirMicro($("choix-micro").value); } catch (e) { finirTest = null; avis.textContent = e.message; return; }
  await majMicros();
  if (!$("reglages").open) { finirTest = null; return flux.getTracks().forEach((p) => p.stop()); }
  const arreterMesure = mesurer(flux, (volume) => { fort += volume > 0.02; muet &&= volume <= DetecteurParole.SIGNAL_MIN; jauge.value = Math.min(1, volume * 8); });
  $("tester-micro").textContent = "Arrêter le test";
  const minuterie = setTimeout(() => finirTest?.(), 5000);
  finirTest = () => {
    finirTest = null;
    clearTimeout(minuterie);
    arreterMesure();
    flux.getTracks().forEach((p) => p.stop());
    jauge.value = 0;
    $("tester-micro").textContent = "Tester le micro";
    const nom = nomMicro(flux.getAudioTracks()[0]);
    avis.textContent = fort >= 5 ? `Le micro « ${nom} » fonctionne.` : muet ? microMuet(nom) : `Presque aucun son avec le micro « ${nom} ». Parlez plus près, ou choisissez-en un autre.`;
  };
}

// --- Commandes ---
function ajusterSaisie() {
  $("texte").style.height = "auto";
  $("texte").style.height = Math.min($("texte").scrollHeight, 160) + "px";
  majBouton();
}
$("texte").oninput = ajusterSaisie;
$("texte").onkeydown = (e) => { if (e.key === "Enter" && !e.shiftKey && !e.isComposing) { e.preventDefault(); envoyerTexte(); } };
$("saisie").onsubmit = (e) => { e.preventDefault(); envoyerTexte(); };
$("micro").onclick = cliquerPrincipal;
$("annuler").onclick = annulerEcoute;
$("fichier").onchange = (e) => { const f = e.target.files[0]; e.target.value = ""; if (f && ["repos", "parole"].includes(etat)) traiterAudio(f); };
document.querySelectorAll("[data-question]").forEach((b) => {
  const question = b.dataset.question.replace("{sejour}", C.datesExemple());
  b.title = question;
  b.onclick = () => proposer(question);
});
$("nouvelle").onclick = () => { ouvrir(); $("texte").focus(); };
$("bas").onclick = defiler;
$("menu").onclick = (e) => { e.stopPropagation(); document.body.classList.toggle(etroit.matches ? "menu-ouvert" : "sans-menu"); };
$("volet").onclick = () => document.body.classList.toggle("sans-volet");
document.addEventListener("click", (e) => { if (!e.target.closest("nav")) document.body.classList.remove("menu-ouvert"); });
$("voix").onclick = () => changerVoix(!reglages.voix);
function ouvrirReglages() { annulerEcoute(); $("avis-micro").textContent = ""; majMicros(); $("reglages").showModal(); }
$("ouvrir-reglages").onclick = ouvrirReglages;
$("reglages").onclose = () => finirTest?.();
$("reglages").onclick = (e) => { if (e.target === $("reglages")) $("reglages").close(); };  // clic à côté de la fenêtre
$("reglages").onkeydown = (e) => { if (e.key === "Enter" && e.target.type === "checkbox") { e.preventDefault(); e.target.click(); } };
$("choix-micro").onchange = (e) => regler("micro", e.target.value);
$("tester-micro").onclick = testerMicro;
$("envoi-auto").onchange = (e) => regler("envoiAuto", e.target.checked);
$("lecture").onchange = (e) => changerVoix(e.target.checked);
$("theme").onchange = (e) => { regler("theme", e.target.value); appliquerReglages(); };
confirmer($("tout-effacer"), "Confirmer l'effacement", () => { conversation.supprimee = true; C.toutSupprimer(); ouvrir(); });
document.addEventListener("keydown", (e) => {
  if (e.key !== "Escape" || $("reglages").open) return;
  if (document.body.classList.contains("menu-ouvert")) document.body.classList.remove("menu-ouvert"); else toutArreter();
});
new IntersectionObserver(([e]) => { $("bas").hidden = e.isIntersecting; }, { rootMargin: "120px" }).observe($("fin"));
navigator.mediaDevices?.addEventListener("devicechange", majMicros);
addEventListener("storage", (e) => {  // conversations modifiées dans un autre onglet
  if (e.key !== "conversations") return;
  afficherListe();
  const rangee = C.lister().find((c) => c.id === conversation.id);
  if (etat === "repos" && conversation.attente && rangee && !rangee.attente) ouvrir(rangee.id);  // la réponse est arrivée là-bas
});
document.addEventListener("visibilitychange", () => { if (!document.hidden) verifierService(); });

// --- Démarrage : on retrouve la conversation ouverte dans cet onglet ---
appliquerReglages();
majMicros();
ouvrir(sessionStorage.getItem("ouverte"));
verifierService();
setInterval(verifierService, 20000);
