/** Conversations et réglages, gardés dans ce navigateur uniquement (localStorage). */
const MAXIMUM = 100;
const UNE_HEURE = 3600 * 1000;

function lire(cle, defaut) {
  try { return JSON.parse(localStorage.getItem(cle)) ?? defaut; } catch { return defaut; }
}

export const reglages = { micro: "", envoiAuto: true, voix: true, theme: "sombre", ...lire("reglages", {}) };
export function regler(nom, valeur) {
  reglages[nom] = valeur;
  localStorage.setItem("reglages", JSON.stringify({ ...lire("reglages", {}), [nom]: valeur }));  // un autre onglet a pu en changer un autre
}

/** Ignore tout élément illisible : d'autres projets locaux peuvent partager cette adresse, donc ce stockage. */
export function lister() {
  const liste = lire("conversations", []);
  return Array.isArray(liste) ? liste.filter((c) => c?.id && Array.isArray(c.tours) && c.tours.every((t) => t?.r && t.mesures)) : [];
}
export const nouvelle = () => ({ id: crypto.randomUUID(), titre: "", tours: [] });

/** Relit la liste avant d'écrire et réunit les échanges : deux onglets ouverts ne s'effacent pas l'un l'autre. */
export function sauver(conversation) {
  const connues = lister(), ici = conversation.tours;
  const ailleurs = connues.find((c) => c.id === conversation.id)?.tours.filter((t) => !ici.some((u) => u.r.turnId === t.r.turnId)) ?? [];
  if (ailleurs.length) { ici.push(...ailleurs); ici.sort((a, b) => a.heure - b.heure); }
  const liste = [conversation, ...connues.filter((c) => c.id !== conversation.id)].slice(0, MAXIMUM);
  for (; liste.length; liste.pop()) {  // stockage plein : on retire les plus anciennes
    try { return localStorage.setItem("conversations", JSON.stringify(liste)); } catch { /* on réessaie */ }
  }
}
export function supprimer(id) { localStorage.setItem("conversations", JSON.stringify(lister().filter((c) => c.id !== id))); }
export function toutSupprimer() { localStorage.removeItem("conversations"); }

/** La mémoire de n8n est en mémoire vive : elle disparaît à son redémarrage ou après une heure sans échange. */
export function estOubliee(conversation, demarrage) {
  const dernier = conversation.tours.at(-1);
  return !!dernier && !!demarrage && (dernier.demarrage !== demarrage || Date.now() - dernier.heure > UNE_HEURE);
}

/** Dates des exemples : celles de la démonstration, puis un séjour dans un mois quand elles sont passées. */
export function datesExemple(maintenant = new Date()) {
  let debut = new Date(2027, 1, 10);
  if (debut <= maintenant) debut = new Date(maintenant.getFullYear(), maintenant.getMonth(), maintenant.getDate() + 30);
  const fin = new Date(debut.getFullYear(), debut.getMonth(), debut.getDate() + 3);
  const mois = (d) => d.toLocaleDateString("fr-FR", { month: "long" });
  const depart = debut.getMonth() === fin.getMonth() ? "" : " " + mois(debut);
  return `du ${debut.getDate()}${depart} au ${fin.getDate()} ${mois(fin)} ${fin.getFullYear()}`;
}

/** Questions utiles après une réponse, déduites des outils appelés (jamais inventées par le LLM). */
export function suggestions(r) {
  if (r.devis) return ["Ajoutez le transfert depuis l'aéroport", "Quelles sont les conditions d'annulation ?", "À quelle heure puis-je arriver ?"];
  const recherche = r.outils.findLast((o) => o.nom === "verifier_disponibilites" && o.sortie.succes);
  return recherche ? recherche.sortie.chambres.filter((c) => c.disponible).slice(0, 3).map((c) => `Quel est le prix de la ${c.nom} ?`) : [];
}
