#!/usr/bin/env node
/**
 * bot.js — PSG Ticketplace Bot (JavaScript)
 * =====================================================
 * Endpoints reels confirmes :
 *   GET  /fr/second/match-foot-masculin-{slug}/
 *   POST /fr/second/match-foot-masculin-{slug}/plan/zones/details
 *   POST /fr/cart/add-listing-to-cart
 *
 * Usage :
 *   node bot.js                → menu interactif
 *   node bot.js tasks.csv      → mode CSV multi-taches
 * =====================================================
 */

const fs        = require('fs');
const path      = require('path');
const readline  = require('readline');
const axios     = require('axios');
const { HttpsProxyAgent } = require('https-proxy-agent');

const BASE         = 'https://billetterie.psg.fr';
const SESSION_FILE = 'session.json';
const SESSIONS_DIR = '.sessions';

if (!fs.existsSync(SESSIONS_DIR)) fs.mkdirSync(SESSIONS_DIR);


// ── Logging colore ────────────────────────────────────────────────

const COLORS = {
  reset: '\x1b[0m', cyan: '\x1b[36m', green: '\x1b[32m',
  yellow: '\x1b[33m', red: '\x1b[31m', magenta: '\x1b[35m',
  blue: '\x1b[34m', dim: '\x1b[2m',
};

function log(name, id, level, msg) {
  const now  = new Date().toTimeString().slice(0, 8);
  const cols = { INFO: 'cyan', SUCCESS: 'green', WARNING: 'yellow', ERROR: 'red' };
  const c    = COLORS[cols[level] || 'reset'];
  console.log(
    `${COLORS.dim}[${now}]${COLORS.reset} ` +
    `${COLORS.magenta}[${name.slice(0,12).padEnd(12)}]${COLORS.reset} ` +
    `${COLORS.blue}[${id}]${COLORS.reset} ` +
    `${c}[${level}]${COLORS.reset} ${msg}`
  );
}


// ── Helpers ───────────────────────────────────────────────────────

function cleanSlug(raw) {
  return raw.trim().toLowerCase().replace(/^match-foot-masculin-/, '');
}

function convertProxy(line) {
  // Format: host:port:user:pass
  const p = line.trim().split(':');
  if (p.length < 4) return null;
  return `http://${p[2]}:${p[3]}@${p[0]}:${p[1]}`;
}

function loadCookies(sessionPath) {
  try {
    const data = JSON.parse(fs.readFileSync(sessionPath, 'utf8'));
    return data.cookies || [];
  } catch { return []; }
}

function cookiesToHeader(cookies) {
  // Prioriser billetterie.psg.fr puis .psg.fr
  const bill = cookies.filter(c => c.domain && c.domain.includes('billetterie.psg.fr'));
  const other = cookies.filter(c => c.domain && c.domain.includes('psg.fr') && !c.domain.includes('billetterie'));
  return [...bill, ...other].map(c => `${c.name}=${c.value}`).join('; ');
}

function makeAgent(proxyUrl) {
  if (!proxyUrl) return undefined;
  return new HttpsProxyAgent(proxyUrl, { rejectUnauthorized: false });
}

function sleep(ms) {
  return new Promise(resolve => setTimeout(resolve, ms));
}

// Extraire le token CSRF depuis le HTML
function extractToken(html) {
  const patterns = [
    /name="_token"[^>]+value="([^"]+)"/,
    /value="([^"]+)"[^>]+name="_token"/,
    /"_token"\s*:\s*"([^"]+)"/,
  ];
  for (const p of patterns) {
    const m = html.match(p);
    if (m) return m[1];
  }
  return '';
}

// Extraire show_id depuis le HTML
function extractShowId(html) {
  const m = html.match(/data-show="([a-z0-9]+)"/);
  return m ? m[1] : '';
}

// Extraire zones depuis le HTML
function extractZones(html) {
  const zones = [];
  const seen  = new Set();
  const re    = /data-zone(?:-id)?="([a-z0-9]+)"[^>]*data-category(?:-id)?="([a-z0-9]+)"/g;
  const re2   = /data-category(?:-id)?="([a-z0-9]+)"[^>]*data-zone(?:-id)?="([a-z0-9]+)"/g;
  let m;
  while ((m = re.exec(html)) !== null) {
    const key = `${m[1]}-${m[2]}`;
    if (!seen.has(key)) { seen.add(key); zones.push({ zoneId: m[1], categoryId: m[2] }); }
  }
  while ((m = re2.exec(html)) !== null) {
    const key = `${m[2]}-${m[1]}`;
    if (!seen.has(key)) { seen.add(key); zones.push({ zoneId: m[2], categoryId: m[1] }); }
  }
  // Fallback: categories seules
  if (zones.length === 0) {
    const re3 = /data-category(?:-id)?="([a-z0-9]{8,})"/g;
    while ((m = re3.exec(html)) !== null) {
      if (!seen.has(m[1])) { seen.add(m[1]); zones.push({ zoneId: '', categoryId: m[1] }); }
    }
  }
  return zones;
}

// Extraire les seats disponibles depuis SVG
function extractSeats(html) {
  const seats = [];
  const re = /data-seat-id="([^"]+)"[^>]*data-seat-number="([^"]*)"[^>]*data-seat-row="(\d+)"[^>]*data-available="1"/g;
  let m;
  while ((m = re.exec(html)) !== null) {
    seats.push({ seatId: m[1], seatNumber: m[2], seatRow: parseInt(m[3]) });
  }
  // Fallback simplifie
  if (seats.length === 0) {
    const re2 = /data-seat-id="([a-z0-9]+)"[^>]*data-available="1"/g;
    while ((m = re2.exec(html)) !== null) {
      seats.push({ seatId: m[1], seatNumber: '', seatRow: 0 });
    }
  }
  return seats;
}


// ══════════════════════════════════════════════════════════════════
// TASK RUNNER
// ══════════════════════════════════════════════════════════════════

class TaskRunner {
  constructor(task) {
    this.task     = task;
    this.slug     = cleanSlug(task.matchSlug);
    this.name     = this.slug.replace('paris-vs-', '').toUpperCase().slice(0, 12);
    this.log      = (level, msg) => log(this.name, task.id, level, msg);
    this.sessFile = path.join(SESSIONS_DIR, `session_${task.id}.json`);
    this.agent    = task.proxy ? makeAgent(task.proxy) : undefined;
    this.headers  = {
      'User-Agent':         'Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36',
      'Accept-Language':    'fr',
      'sec-ch-ua':          '"Chromium";v="125", "Not.A/Brand";v="24"',
      'sec-ch-ua-mobile':   '?0',
      'sec-ch-ua-platform': '"Linux"',
    };
  }

  async run() {
    this.log('INFO', 'Task initiated');
    try {
      this._initSession();
      const matchInfo = await this._fetchMatchPage();
      if (!matchInfo) return;
      const seats = await this._monitor(matchInfo);
      if (seats.length > 0) await this._addToCart(seats[0], matchInfo);
    } catch (e) {
      this.log('ERROR', e.message);
      this.task.status = 'error';
    }
  }

  // ── Session ─────────────────────────────────────────────────────

  _initSession() {
    if (!fs.existsSync(this.sessFile) && fs.existsSync(SESSION_FILE)) {
      fs.copyFileSync(SESSION_FILE, this.sessFile);
    }
    const cookies = loadCookies(this.sessFile);
    const cookieStr = cookiesToHeader(cookies);
    this.headers['Cookie'] = cookieStr;
    const proxyInfo = this.task.proxy
      ? this.task.proxy.split('@')[1] || this.task.proxy.split(':')[2]
      : 'none';
    this.log('INFO', `Session loaded — proxy: ${proxyInfo}`);
  }

  _request(method, url, options = {}) {
    const config = {
      method,
      url,
      httpsAgent: this.agent,
      timeout: 15000,
      maxRedirects: 5,
      validateStatus: null,
      headers: { ...this.headers, ...options.headers },
    };
    if (options.data)   config.data = options.data;
    if (options.params) config.params = options.params;
    if (options.maxRedirects !== undefined) config.maxRedirects = options.maxRedirects;
    return axios(config);
  }

  // ── Etape 1 : charger la page du match ──────────────────────────

  async _fetchMatchPage() {
    const url = `${BASE}/fr/second/match-foot-masculin-${this.slug}/`;
    this.log('INFO', `Loading match page: ${url}`);

    let r;
    try {
      r = await this._request('GET', url, { headers: { 'Accept': 'text/html,*/*' } });
    } catch (e) {
      this.log('ERROR', `Cannot load match page: ${e.message}`);
      return null;
    }

    if (r.status === 403) {
      this.log('ERROR', 'Match page returned 403 — refresh session.json (run get_session.py)');
      return null;
    }
    if (r.status !== 200) {
      this.log('ERROR', `Match page returned ${r.status}`);
      return null;
    }

    const html   = r.data;
    const token  = extractToken(html);
    const showId = extractShowId(html);
    const zones  = extractZones(html);

    this.log('INFO',
      `Match page loaded — token=${token ? token.slice(0,15)+'...' : 'ABSENT'} ` +
      `zones=${zones.length} show=${showId ? showId.slice(0,8) : 'unknown'}`
    );

    if (!token) {
      this.log('WARNING', 'CSRF token absent — session may be expired');
    }

    return { url, token, showId, zones, slug: this.slug };
  }

  // ── Etape 2 : monitoring ─────────────────────────────────────────

  async _monitor(matchInfo) {
    this.log('INFO', `Monitoring ${this.name} availability...`);
    const zonesUrl = `${BASE}/fr/second/match-foot-masculin-${this.slug}/plan/zones/details`;

    for (let attempt = 0; attempt < 120; attempt++) {
      const seats = await this._fetchSeats(zonesUrl, matchInfo);
      const filtered = this._filterSeats(seats);

      if (filtered.length > 0) {
        this.log('SUCCESS', `Tickets found! ${filtered.length} listings available.`);
        return filtered;
      }

      if (attempt > 0 && attempt % 12 === 0) {
        this.log('INFO', `Still monitoring... (attempt ${attempt})`);
        // Recharger la page pour un token frais
        const fresh = await this._fetchMatchPage();
        if (fresh && fresh.token) matchInfo.token = fresh.token;
      }

      await sleep(5000);
    }

    this.log('WARNING', 'No tickets found after timeout.');
    return [];
  }

  async _fetchSeats(zonesUrl, matchInfo) {
    const allSeats = [];
    const zones = matchInfo.zones.length > 0
      ? matchInfo.zones.slice(0, 10)
      : [{ zoneId: '', categoryId: '' }];

    // Deduplication par categoryId
    const seen = new Set();
    const uniqueZones = zones.filter(z => {
      if (z.categoryId && seen.has(z.categoryId)) return false;
      if (z.categoryId) seen.add(z.categoryId);
      return true;
    });

    for (const zone of uniqueZones) {
      const seats = await this._fetchZoneSeats(zonesUrl, matchInfo, zone);
      allSeats.push(...seats);
      if (allSeats.length > 0) break;
    }

    return allSeats;
  }

  async _fetchZoneSeats(url, matchInfo, zone) {
    try {
      // Form-data multipart
      const FormData = require('form-data');
      const form = new FormData();
      form.append('sorts[price]', '');
      form.append('filters[price][min]', this.task.minPrice > 0 ? String(this.task.minPrice).replace('.', ',') : '0,00');
      form.append('filters[price][max]', this.task.maxPrice > 0 ? String(this.task.maxPrice).replace('.', ',') : '9999,00');
      if (zone.zoneId)     form.append('zone',     zone.zoneId);
      if (zone.categoryId) form.append('category', zone.categoryId);

      const r = await this._request('POST', url, {
        data: form,
        headers: {
          ...form.getHeaders(),
          'Referer':           `${BASE}/fr/second/match-foot-masculin-${this.slug}/`,
          'X-Requested-With':  'XMLHttpRequest',
          'Accept':            'application/json, text/html, */*',
        },
      });

      if (r.status !== 200) return [];

      // Parser la reponse
      let htmlContent = r.data;
      if (typeof htmlContent === 'object') {
        htmlContent = htmlContent.bookingSeatsMap || htmlContent.html || JSON.stringify(htmlContent);
      }

      return extractSeats(htmlContent);
    } catch (e) {
      return [];
    }
  }

  _filterSeats(seats) {
    let result = [...seats];
    if (this.task.maxPrice > 0) {
      // On ne peut pas filtrer par prix ici car on n'a pas le prix par siege
      // Le filtrage se fait au niveau des zones/categories
    }
    return result;
  }

  // ── Etape 3 : ajouter au panier ──────────────────────────────────

  async _addToCart(seat, matchInfo) {
    this.log('INFO', `Lot found (seat ${seat.seatNumber || seat.seatId} row ${seat.seatRow}), trying to add to cart...`);

    const url = `${BASE}/fr/cart/add-listing-to-cart`;
    const FormData = require('form-data');
    const form = new FormData();
    form.append('listing', seat.seatId);
    form.append('_token',  matchInfo.token);
    form.append('show',    matchInfo.showId);

    let r;
    try {
      r = await this._request('POST', url, {
        data: form,
        headers: {
          ...form.getHeaders(),
          'Referer':           `${BASE}/fr/second/match-foot-masculin-${this.slug}/`,
          'X-Requested-With':  'XMLHttpRequest',
          'Accept':            'application/json, text/html, */*',
        },
      });
    } catch (e) {
      this.log('ERROR', `Cart request failed: ${e.message}`);
      this.task.status = 'error';
      return;
    }

    if (r.status !== 200) {
      this.log('ERROR', `Cart returned HTTP ${r.status}`);
      this.task.status = 'failed';
      return;
    }

    const body = typeof r.data === 'string' ? r.data : JSON.stringify(r.data);
    const dialog = r.data?.dialog || body;

    if (dialog.includes('ajout') || dialog.includes('panier') || dialog.includes('cart')) {
      this.log('SUCCESS', 'Lot added to cart, proceeding to checkout');
      this.log('INFO',    'Setting payment mode (client has 15 min to pay)');
      this.task.status = 'cart';
      this.task.cartUrl = `${BASE}/fr/cart/`;
      // Sauvegarder la session
      const sessData = { timestamp: Date.now() / 1000, cartUrl: `${BASE}/fr/cart/` };
      fs.writeFileSync(this.sessFile, JSON.stringify(sessData, null, 2));
    } else if (dialog.includes('erreur') || dialog.includes('error')) {
      this.log('WARNING', 'Cart error in response');
      this.task.status = 'failed';
    } else {
      this.log('WARNING', `Unexpected response: ${body.slice(0, 100)}`);
      this.task.status = 'failed';
    }
  }
}


// ══════════════════════════════════════════════════════════════════
// INTERFACE
// ══════════════════════════════════════════════════════════════════

const BANNER = `
\x1b[31m ██████╗ ███████╗ ██████╗     ██████╗  ██████╗ ████████╗
 ██╔══██╗██╔════╝██╔════╝     ██╔══██╗██╔═══██╗╚══██╔══╝
 ██████╔╝███████╗██║  ███╗    ██████╔╝██║   ██║   ██║
 ██╔═══╝ ╚════██║██║   ██║    ██╔══██╗██║   ██║   ██║
 ██║     ███████║╚██████╔╝    ██████╔╝╚██████╔╝   ██║
 ╚═╝     ╚══════╝ ╚═════╝     ╚═════╝  ╚═════╝    ╚═╝\x1b[0m
\x1b[2m       PSG Ticketplace Bot — JS Edition\x1b[0m`;

function loadCSV(filePath) {
  const lines  = fs.readFileSync(filePath, 'utf8').trim().split('\n');
  const header = lines[0].split(',').map(h => h.trim());
  return lines.slice(1).map((line, i) => {
    const vals = line.split(',').map(v => v.trim());
    const row  = {};
    header.forEach((h, j) => row[h] = vals[j] || '');
    // Convertir le proxy depuis format host:port:user:pass si besoin
    let proxy = row.proxy || '';
    if (proxy && !proxy.startsWith('http') && proxy.split(':').length === 4) {
      const p = proxy.split(':');
      proxy = `http://${p[2]}:${p[3]}@${p[0]}:${p[1]}`;
    }
    return {
      id:        i + 1,
      email:     row.email,
      password:  row.password,
      matchSlug: row.match_slug,
      category:  row.category || '',
      maxPrice:  parseFloat(row.max_price) || 0,
      minPrice:  parseFloat(row.min_price) || 0,
      quantity:  parseInt(row.quantity)    || 1,
      proxy,
      status:    'pending',
      cartUrl:   '',
    };
  }).filter(t => t.email && t.matchSlug);
}

function showSummary(tasks) {
  console.log('\n' + '─'.repeat(90));
  console.log(` ${'#'.padEnd(4)} ${'Email'.padEnd(28)} ${'Match'.padEnd(22)} ${'Cat'.padEnd(6)} ${'Max'.padEnd(8)} Status`);
  console.log('─'.repeat(90));
  for (const t of tasks) {
    const c = t.status === 'cart' ? COLORS.green : t.status === 'failed' ? COLORS.red : COLORS.reset;
    console.log(
      ` ${String(t.id).padEnd(4)} ${t.email.slice(0,27).padEnd(28)} ` +
      `${cleanSlug(t.matchSlug).slice(0,21).padEnd(22)} ${(t.category||'any').padEnd(6)} ` +
      `${(t.maxPrice||'∞').toString().padEnd(8)} ${c}${t.status}${COLORS.reset}`
    );
  }
  console.log('─'.repeat(90) + '\n');
}

async function runParallel(tasks) {
  console.log(`\n${COLORS.green}Lancement de ${tasks.length} tache(s) (JS HTTP)...${COLORS.reset}\n`);
  await Promise.all(tasks.map(t => new TaskRunner(t).run()));
}

function prompt(question) {
  const rl = readline.createInterface({ input: process.stdin, output: process.stdout });
  return new Promise(resolve => rl.question(question, ans => { rl.close(); resolve(ans.trim()); }));
}

async function loadProxies() {
  const files = fs.readdirSync('.').filter(f => f.startsWith('proxie') || f.startsWith('proxy'));
  if (files.length === 0) return [];
  // Trier par date de modif, plus recent en premier
  files.sort((a, b) => fs.statSync(b).mtimeMs - fs.statSync(a).mtimeMs);
  const lines = fs.readFileSync(files[0], 'utf8').trim().split('\n');
  return lines.map(l => convertProxy(l)).filter(Boolean);
}

async function createTaskInteractive() {
  // Charger les matchs depuis available_matches.txt
  const matches = {};
  if (fs.existsSync('available_matches.txt')) {
    fs.readFileSync('available_matches.txt', 'utf8').split('\n').forEach((line, i) => {
      if (line.includes('|') && !line.startsWith('#')) {
        const [label, slug] = line.split('|').map(s => s.trim());
        if (slug) matches[String(i)] = { slug, label };
      }
    });
  }

  console.log('\nMatchs disponibles :');
  Object.entries(matches).forEach(([k, v]) => {
    console.log(`  ${COLORS.cyan}${k}${COLORS.reset}. ${v.label.padEnd(30)} ${COLORS.yellow}${v.slug}${COLORS.reset}`);
  });
  console.log(`  ${COLORS.cyan}M${COLORS.reset}. Entrer manuellement\n`);

  const choice = await prompt('Choix match : ');
  const slug   = matches[choice]?.slug || await prompt('Slug : ');
  const email  = await prompt('Email PSG    : ');
  const pass   = await prompt('Mot de passe : ');
  const cat    = await prompt('Categorie (CAT15/vide=any) : ');
  const maxP   = parseFloat(await prompt('Prix max euros (0=sans limite) : ') || '0');
  const proxy  = await prompt('Proxy (user:pass@host:port ou vide) : ');

  let proxyUrl = proxy;
  if (proxyUrl && !proxyUrl.startsWith('http') && proxyUrl.split(':').length === 4) {
    const p = proxyUrl.split(':');
    proxyUrl = `http://${p[2]}:${p[3]}@${p[0]}:${p[1]}`;
  } else if (proxyUrl && !proxyUrl.startsWith('http')) {
    proxyUrl = `http://${proxyUrl}`;
  }

  return [{
    id: 1, email, password: pass, matchSlug: slug,
    category: cat, maxPrice: maxP, minPrice: 0,
    quantity: 1, proxy: proxyUrl, status: 'pending', cartUrl: '',
  }];
}

async function main() {
  console.log(BANNER);

  // Mode CSV direct : node bot.js tasks.csv
  if (process.argv[2] && fs.existsSync(process.argv[2])) {
    const tasks = loadCSV(process.argv[2]);
    console.log(`\n  ${tasks.length} tache(s) depuis ${COLORS.cyan}${process.argv[2]}${COLORS.reset}`);
    showSummary(tasks);
    const ok = await prompt('Lancer ? [o/n] ');
    if (ok.toLowerCase() === 'o') {
      await runParallel(tasks);
      showSummary(tasks);
    }
    return;
  }

  console.log(`\n${COLORS.cyan}1${COLORS.reset}. Nouvelle tache`);
  console.log(`${COLORS.cyan}2${COLORS.reset}. Charger CSV`);
  console.log(`${COLORS.cyan}Q${COLORS.reset}. Quitter\n`);

  const choice = await prompt('Choix : ');
  let tasks = [];

  if (choice === '1') {
    tasks = await createTaskInteractive();
  } else if (choice === '2') {
    const csvs = fs.readdirSync('.').filter(f => f.endsWith('.csv'));
    if (csvs.length === 0) { console.log('Aucun CSV.'); return; }
    csvs.forEach((f, i) => console.log(`  ${COLORS.cyan}${i+1}${COLORS.reset}. ${f}`));
    const idx = parseInt(await prompt('Choix : ')) - 1;
    tasks = loadCSV(csvs[idx]);
  } else {
    return;
  }

  showSummary(tasks);
  const go = await prompt('Lancer ? [o/n] ');
  if (go.toLowerCase() !== 'o') return;

  await runParallel(tasks);
  showSummary(tasks);

  for (const t of tasks) {
    if (t.status === 'cart') {
      console.log(`\n  ${COLORS.green}PANIER PRET${COLORS.reset} — Tache ${t.id}`);
      console.log(`     ${BASE}/fr/cart/`);
      console.log('     15 minutes pour payer !');
    }
  }
}

main().catch(console.error);
