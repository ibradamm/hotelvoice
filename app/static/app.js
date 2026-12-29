const $ = (id) => document.getElementById(id);
const lecteur = $("lecteur");
const TEXTES = { repos: "Appuyez pour parler", ecoute: "Je vous écoute… appuyez pour envoyer",
  reflexion: "Un instant, je me renseigne…", parole: "Appuyez pour interrompre" };
const BOUTON = { repos: ["Parler", "micro"], ecoute: ["Envoyer", "envoi"], reflexion: ["Patientez", "attente"], parole: ["Interrompre", "stop"] };
const DUREE_MAX_MS = 60000;

let session = crypto.randomUUID();
let etat = "repos";
let enregistreur = null, contexteAudio = null, minuterie = 0, finLecture = null;

function changerEtat(nouveau) {
  etat = nouveau;
  document.body.dataset.etat = nouveau;
  $("etat").textContent = TEXTES[nouveau];
  $("micro").disabled = nouveau === "reflexion";
  $("micro-texte").textContent = BOUTON[nouveau][0];
  $("micro-icone").setAttribute("href", "#i-" + BOUTON[nouveau][1]);
}
function erreur(message) { $("erreur").textContent = message || ""; $("erreur").hidden = !message; }

/** Crée un élément ; le texte passe toujours par textContent (aucune injection HTML possible). */
function el(balise, texte = "", classe = "") {
  const e = document.createElement(balise);
  e.textContent = texte;
  if (classe) e.className = classe;
  return e;
}

async function appeler(url, options) {
  let r;
  try { r = await fetch(url, options); }
  catch { throw new Error("Le serveur local ne répond pas. Vérifiez qu'il est démarré."); }
  const corps = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(typeof corps.detail === "string" ? corps.detail : "Demande invalide.");
  return corps;
}

// --- Micro ---
async function ecouter() {
  erreur();
  let flux;
  try { flux = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true } }); }
  catch { return erreur("Micro inaccessible. Autorisez-le dans le navigateur, ou écrivez votre question."); }
  const morceaux = [];
  enregistreur = new MediaRecorder(flux);
  enregistreur.ondataavailable = (e) => morceaux.push(e.data);
  enregistreur.onstop = () => {
    clearTimeout(minuterie);
    flux.getTracks().forEach((p) => p.stop());
    contexteAudio.close();
    document.body.style.removeProperty("--volume");
    traiterAudio(new File(morceaux, "question.webm", { type: enregistreur.mimeType }));
  };
  enregistreur.start();
  minuterie = setTimeout(arreterEcoute, DUREE_MAX_MS);
  changerEtat("ecoute");
  dessinerOnde(flux);
}
function arreterEcoute() { if (enregistreur?.state === "recording") enregistreur.stop(); }

function dessinerOnde(flux) {
  contexteAudio = new AudioContext();
  const analyse = contexteAudio.createAnalyser();
  contexteAudio.createMediaStreamSource(flux).connect(analyse);
  const donnees = new Uint8Array(analyse.fftSize), toile = $("onde"), c = toile.getContext("2d");
  const couleur = getComputedStyle(document.documentElement).getPropertyValue("--accent");
  (function image() {
    if (etat !== "ecoute") return;
    analyse.getByteTimeDomainData(donnees);
    c.clearRect(0, 0, toile.width, toile.height);
    c.strokeStyle = couleur; c.lineWidth = 3; c.beginPath();
    let crete = 0;
    donnees.forEach((v, i) => {
      const x = (i / donnees.length) * toile.width, ecart = (v - 128) / 128;
      crete = Math.max(crete, Math.abs(ecart));
      c.lineTo(x, toile.height / 2 + ecart * toile.height * 0.9);
    });
    c.stroke();
    document.body.style.setProperty("--volume", Math.min(crete, 0.5).toFixed(2));  // l'aurore et le bouton suivent la voix
    requestAnimationFrame(image);
  })();
}

// --- Pipeline : audio -> texte -> n8n -> voix ---
async function traiterAudio(fichier) {
  if (etat === "reflexion") return;
  arreterLecture();
  erreur();
  changerEtat("reflexion");
  const debut = performance.now();
  try {
    const formulaire = new FormData();
    formulaire.append("audio", fichier);
    const { texte, stt_ms } = await appeler("/api/transcribe", { method: "POST", body: formulaire });
    await repondre(texte, debut, stt_ms);
  } catch (e) { erreur(e.message); changerEtat("repos"); }
}

async function traiterTexte(texte) {
  if (!texte.trim() || etat === "reflexion" || etat === "ecoute") return;
  arreterLecture();
  erreur();
  changerEtat("reflexion");
  try { await repondre(texte.trim(), performance.now(), null); }
  catch (e) { erreur(e.message); changerEtat("repos"); }
}

async function repondre(texte, debut, stt_ms) {
  const sessionDuTour = session;
  const question = ajouterBulle("client", texte, stt_ms === null ? "Vous, par écrit" : "Vous, transcription de votre voix");
  const r = await appeler("/api/chat", { method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ message: texte, sessionId: session }) });
  if (sessionDuTour !== session) return;  // conversation réinitialisée entre-temps
  const bulle = ajouterBulle("concierge", r.reponse, "Yasmine, concierge");
  const bouton = el("button", "Réécouter", "reecouter");
  bouton.type = "button";
  bouton.onclick = () => { if (etat === "repos" || etat === "parole") lire(r); };
  const puce = el("em", resumer(r), "puce"), pied = el("div", "", "pied");
  pied.append(puce, bouton);
  bulle.append(pied);
  bulle.scrollIntoView({ block: "end" });
  ajouterHistorique(texte, question, r);
  afficherDetails(r);
  const avantVoix = performance.now();
  await lire(r, () => {
    r.mesures = { ...r.latences, stt_ms, tts_ms: performance.now() - avantVoix, total: performance.now() - debut };
    puce.textContent = `Premier son en ${secondes(r.mesures.total)}, ${resumer(r)}`;
    afficherLatences(r.mesures);
  });
}

const secondes = (ms) => (ms / 1000).toFixed(1).replace(".", ",") + " s";
const compter = (n, mot) => `${n} ${mot}${n > 1 ? "s" : ""}`;
const resumer = (r) => `${compter(r.outils.length, "outil")}, ${compter(r.sources.length, "source")}`;

/** Une question passée : un clic y revient et réaffiche ses outils, ses sources et ses temps. */
function ajouterHistorique(texte, question, r) {
  const b = el("button", texte);
  b.type = "button";
  b.title = texte;
  const choisir = () => document.querySelectorAll("#historique button").forEach((x) => x.setAttribute("aria-current", x === b));
  b.onclick = () => {
    choisir();
    question.scrollIntoView({ block: "start" });
    afficherDetails(r);
    if (r.mesures) afficherLatences(r.mesures);
  };
  $("historique").querySelector(".vide")?.remove();
  $("historique").prepend(b);
  choisir();
}

function lire(r, auPremierSon = () => {}) {
  arreterLecture();
  changerEtat("parole");
  return new Promise((resoudre) => {
    let termine = false;
    const fin = () => {
      if (termine) return;
      termine = true;
      if (finLecture === fin) { finLecture = null; changerEtat("repos"); }
      resoudre();
    };
    finLecture = fin;
    lecteur.onplaying = () => { auPremierSon(); auPremierSon = () => {}; };
    lecteur.onended = fin;
    lecteur.onerror = () => { if (!termine) voixDeSecours(r.reponse, auPremierSon, fin); };
    lecteur.src = "/api/tts/" + r.turnId;
    lecteur.play().catch((e) => { if (e.name === "NotAllowedError") { erreur("Le navigateur a bloqué le son. Cliquez sur Réécouter."); fin(); } });
  });
}
/** Si edge-tts est indisponible, la voix du navigateur prend le relais. */
function voixDeSecours(texte, auPremierSon, fin) {
  if (!window.speechSynthesis) { erreur("Voix indisponible : la réponse reste affichée."); return fin(); }
  const parole = new SpeechSynthesisUtterance(texte.replace(/\bMAD\b/g, "dirhams"));
  parole.lang = "fr-FR";
  parole.onstart = auPremierSon;
  parole.onend = parole.onerror = fin;
  erreur("Voix principale indisponible : voix du navigateur utilisée.");
  speechSynthesis.speak(parole);
}
function arreterLecture() {
  const fin = finLecture;
  lecteur.onerror = null;
  lecteur.pause();
  window.speechSynthesis?.cancel();
  fin?.();
}

// --- Affichage ---
function ajouterBulle(classe, texte, auteur) {
  $("accueil")?.remove();
  const b = el("div", "", "bulle " + classe);
  // espaces insécables : « 10 020 MAD » reste sur une seule ligne
  b.append(el("small", auteur), el("span", texte.replace(/(\d) (?=\d{3}\b|MAD|h\b)/g, "$1\u00a0")));
  $("fil").append(b);
  b.scrollIntoView({ block: "end" });
  return b;
}

function afficherDetails(r) {
  const outils = r.outils.map((o) => {
    const d = el("details"), s = el("summary", o.nom + " ");
    s.append(el("span", o.sortie.succes ? `réussi, ${o.ms} ms` : "refusé", o.sortie.succes ? "" : "echec"));
    d.open = true;
    d.append(s, el("h3", "Entrée"), el("pre", JSON.stringify(o.entrees, null, 2)), el("h3", "Sortie"), el("pre", JSON.stringify(o.sortie, null, 2)));
    return d;
  });
  if (r.garde_fou.montants_bloques.length)
    outils.push(el("p", "Garde-fou : montant non vérifié bloqué (" + r.garde_fou.montants_bloques.join(", ") + ")."));
  $("outils").replaceChildren(...(outils.length ? outils : [el("p", "Aucun outil nécessaire pour cette réponse.", "vide")]));

  const sources = r.sources.map((x) => {
    const d = el("details"), s = el("summary", x.section + " ");
    s.append(el("span", `${x.source}, similarité ${x.score.toFixed(2)}`));
    d.append(s, el("p", x.texte));
    return d;
  });
  $("sources").replaceChildren(...(sources.length ? sources : [el("p", "Aucun extrait pertinent dans les documents.", "vide")]));
  if (r.devis) afficherDevis(r.devis);
}

function afficherDevis(d) {
  const mad = (n) => n.toLocaleString("fr-FR") + " MAD", table = el("table");
  for (const [libelle, montant] of [...d.lignes.map((l) => [l.libelle, l.montant]), ["Total", d.total]]) {
    const ligne = table.insertRow();
    ligne.insertCell().textContent = libelle;
    ligne.insertCell().textContent = mad(montant);
  }
  const qr = el("img");
  qr.src = d.qr;
  qr.alt = `QR code du devis ${d.devis}, total ${mad(d.total)}`;
  const date = (s) => s.split("-").reverse().join("/");
  $("devis").replaceChildren(el("p", `${d.chambre}, du ${date(d.arrivee)} au ${date(d.depart)}`), table, qr,
    el("p", `Devis ${d.devis}, valable ${d.validite_heures} h. Scannez pour le garder sur votre téléphone.`, "aide"));
}

function afficherLatences(l) {
  const lignes = [["Transcription", l.stt_ms], ["Recherche", l.rag_ms], ["Outils", l.outils_ms], ["n8n et LLM", l.llm_ms], ["Voix", l.tts_ms], ["Premier son", l.total]];
  $("latences").replaceChildren(...lignes.filter(([, ms]) => ms !== null).map(([nom, ms]) => {
    const ligne = el("div", "", nom === "Premier son" ? "total" : ""), barre = el("i");
    barre.style.width = Math.min(100, (ms / l.total) * 100) + "%";
    ligne.append(el("dt", nom), barre, el("dd", (ms / 1000).toFixed(2).replace(".", ",") + " s"));
    return ligne;
  }));
}

async function verifierService() {
  const s = $("service");
  try {
    const e = await appeler("/api/etat");
    const pret = e.n8n && e.stt;
    s.className = "service " + (pret ? "ok" : "ko");
    s.textContent = pret ? "Concierge disponible" : !e.n8n ? "n8n est arrêté" : "Clé Groq manquante";
  } catch { s.className = "service ko"; s.textContent = "Serveur arrêté"; }
}

// --- Commandes ---
$("micro").onclick = () => etat === "repos" ? ecouter() : etat === "ecoute" ? arreterEcoute() : arreterLecture();
$("saisie").onsubmit = (e) => { e.preventDefault(); const t = $("texte").value; if (etat === "repos" || etat === "parole") { $("texte").value = ""; traiterTexte(t); } };
$("fichier").onchange = (e) => { const f = e.target.files[0]; if (f && etat !== "ecoute") traiterAudio(f); e.target.value = ""; };
document.querySelectorAll("[data-question]").forEach((b) => { b.onclick = () => traiterTexte(b.dataset.question); });
$("nouvelle").onclick = () => location.reload();  // nouvel identifiant de session = mémoire vide
$("theme").onclick = () => {
  const sombre = document.documentElement.dataset.theme !== "sombre";
  document.documentElement.dataset.theme = sombre ? "sombre" : "clair";
  localStorage.setItem("apparence", sombre ? "sombre" : "clair");
};
document.documentElement.dataset.theme = localStorage.getItem("apparence") || "sombre";
verifierService();
setInterval(verifierService, 20000);
