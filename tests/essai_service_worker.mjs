// Essai du VRAI service worker de BudgetBot, servi par une instance jetable
// (copie hors ligne activee), avec un Cache Storage simule.
// Lance par tests/essai_hors_ligne.py : node essai_service_worker.mjs <origine> <personnalisation.yaml>
import vm from 'node:vm';
import fs from 'node:fs';

const ORIGINE = process.argv[2];
const PERSO = process.argv[3];
let horsLigne = false;
let echecs = 0;
const verifier = (cond, msg) => { console.log((cond ? '  OK     ' : '  ECHEC  ') + msg); if (!cond) echecs++; };

// -- Cache Storage simule --------------------------------------------------------
const cle = (req) => new URL(typeof req === 'string' ? req : req.url, ORIGINE).href;
class FauxCache {
  constructor() { this.m = new Map(); }
  async put(req, rep) { const k = cle(req); this.m.delete(k); this.m.set(k, rep); }
  async match(req) { const r = this.m.get(cle(req)); return r ? r.clone() : undefined; }
  async delete(req) { return this.m.delete(cle(req)); }
  async keys() { return [...this.m.keys()].map((u) => new Request(u)); }
  async addAll(urls) { for (const u of urls) { await this.put(u, await fauxFetch(u)); } }
}
const caches = {
  stores: new Map(),
  async open(nom) { if (!this.stores.has(nom)) this.stores.set(nom, new FauxCache()); return this.stores.get(nom); },
  async delete(nom) { return this.stores.delete(nom); },
  async keys() { return [...this.stores.keys()]; },
  async match(req) { for (const c of this.stores.values()) { const r = await c.match(req); if (r) return r; } return undefined; },
};

// -- reseau : le vrai serveur, ou coupe ------------------------------------------
async function fauxFetch(req) {
  if (horsLigne) throw new TypeError('Failed to fetch');
  const url = cle(req);
  return fetch(url, { redirect: 'manual' });
}

// -- contexte du service worker --------------------------------------------------
const gestionnaires = {};
const self = {
  location: { origin: ORIGINE },
  addEventListener: (type, f) => { gestionnaires[type] = f; },
  skipWaiting: async () => {},
  clients: { claim: async () => {} },
};
const code = await (await fetch(ORIGINE + '/sw.js')).text();
vm.runInNewContext(code, { self, caches, fetch: fauxFetch, Response, Headers, Request, URL,
                           console, Promise, Date, isNaN, Math });

async function evenement(type, extra = {}) {
  const attentes = [];
  let reponse = null;
  const e = { ...extra, waitUntil: (p) => attentes.push(p), respondWith: (p) => { reponse = p; } };
  gestionnaires[type](e);
  const r = reponse ? await reponse : null;
  await Promise.all(attentes);
  return r;
}
const naviguer = (chemin) => evenement('fetch', {
  request: { url: ORIGINE + chemin, method: 'GET', mode: 'navigate' } });
const donnees = async () => (caches.stores.has('budgetbot-donnees')
  ? (await (await caches.open('budgetbot-donnees')).keys()).map((r) => new URL(r.url).pathname + new URL(r.url).search)
  : null);

// 1. Installation : la presentation est en cache
await caches.open('budgetbot-ancienne-version');
await evenement('install');
await evenement('activate');
const nomsCaches = await caches.keys();
verifier(nomsCaches.some((n) => n.startsWith('budgetbot-') && n !== 'budgetbot-donnees'),
         'installation : presentation en cache');
verifier(!nomsCaches.includes('budgetbot-ancienne-version'), 'activation : ancien cache supprime');

// 2. En ligne : pages de consultation gardees, le reste non
for (const p of ['/', '/categorie/alimentation?periode=tout', '/importer', '/valider',
                 '/reglages', '/rapport/tout', '/rapport/tout/contenu', '/comparer']) {
  const r = await naviguer(p);
  if (r.status !== 200) console.log('     (statut ' + r.status + ' pour ' + p + ')');
}
const gardees = await donnees();
verifier(JSON.stringify(gardees) === JSON.stringify(
  ['/', '/categorie/alimentation?periode=tout', '/rapport/tout', '/rapport/tout/contenu',
   '/comparer']),
  'en ligne : seules les pages de consultation sont gardees ' + JSON.stringify(gardees));

// 3. Mise a jour de BudgetBot : la copie survit a l'activation
await evenement('activate');
verifier((await donnees()).length === 5, 'mise a jour du service worker : copie conservee');

// 4. PC eteint
horsLigne = true;
let r = await naviguer('/');
let html = await r.text();
verifier(r.status === 200 && html.includes('Copie hors ligne du') && html.includes('Tableau de bord'),
         'hors ligne : tableau de bord garde, avec le bandeau date');
verifier(html.includes('main form { pointer-events: none'), 'hors ligne : formulaires neutralises');
verifier(!html.includes('<!--hors-ligne-->'), 'hors ligne : marqueur remplace par le bandeau');
r = await naviguer('/rapport/tout/contenu');
html = await r.text();
verifier(r.status === 200 && html.includes('Rapport budg'), 'hors ligne : contenu du bilan garde');
r = await naviguer('/importer');
html = await r.text();
verifier(html.includes('BudgetBot est injoignable') && html.includes('Consultable hors ligne'),
         'hors ligne, page non gardee : page injoignable + liste des copies');
const liens = [...html.matchAll(/<a href="([^"]+)">([^<]+)<\/a>/g)].map((m) => m[1]);
verifier(liens.includes('/') && liens.includes('/rapport/tout') && !liens.some((l) => l.endsWith('/contenu')),
         'liste des copies : pages consultables, sans le contenu brut du bilan ' + JSON.stringify(liens));
verifier(/copie du [a-z]+ \d+ [a-zéû]+/i.test(html), 'liste des copies : chaque copie est datee');
r = await naviguer('/regles');
verifier((await r.text()).includes('BudgetBot est injoignable'), 'hors ligne : page jamais vue -> page injoignable');

// 5. Limite : 30 copies au plus
horsLigne = false;
for (let i = 0; i < 35; i++) { await naviguer('/?essai=' + i); }
verifier((await donnees()).length === 30, 'au plus 30 copies, les plus anciennes partent');

// 6. Desactivation dans les Reglages : la copie est effacee a la visite suivante
fs.writeFileSync(PERSO, 'mobile:\n  copie_hors_ligne: false\n');
await new Promise((ok) => setTimeout(ok, 1100));   // mtime visible par le rechargement
await naviguer('/');
verifier((await donnees()) === null, 'copie desactivee : effacee de l\'appareil a la visite suivante');
r = await naviguer('/categorie/alimentation?periode=tout');
verifier((await donnees()) === null, 'copie desactivee : plus rien n\'est garde');

console.log(echecs ? `\n  ${echecs} ECHEC(S)` : '\n  Service worker : tout passe.');
process.exit(echecs ? 1 : 0);
