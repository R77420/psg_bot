#!/usr/bin/env python3
"""
bot.py — PSG Ticket Bot (HTTP pur, curl_cffi)
================================================================
Endpoints reels decouverts via capture reseau :

  1. GET  /fr/second/match-foot-masculin-{slug}/
         -> recupere zone_id, category_id, _token depuis le HTML

  2. POST /fr/second/match-foot-masculin-{slug}/plan/zones/details
         form-data: zone, category, filters[price][min/max], sorts[price]
         -> retourne le HTML du plan SVG avec data-seat-id disponibles

  3. POST /fr/cart/add-listing-to-cart
         form-data: listing={seat_id}, _token={token}, show={show_id}
         -> retourne JSON {"dialog": "<html confirme...>"}
         -> "Place(s) ajoutee(s) au panier" = succes

Tout en curl_cffi (impersonation Chrome) — pas de Playwright.
================================================================
"""
import re
import sys
import csv
import json
import time
import getpass
import threading
from datetime import datetime
from pathlib import Path
from dataclasses import dataclass, field
from typing import List, Optional

from curl_cffi.requests import Session as CurlSession
from rich.console import Console
from rich.panel import Panel
from rich.table import Table

console = Console()

BASE         = "https://billetterie.psg.fr"
SESSION_FILE = "session.json"
SESSIONS_DIR = Path(".sessions")
SESSIONS_DIR.mkdir(exist_ok=True)


# ── Logging ───────────────────────────────────────────────────────

def log(name: str, tid: int, level: str, msg: str):
    now = datetime.now().strftime("%H:%M:%S")
    colors = {"INFO": "cyan", "SUCCESS": "green", "WARNING": "yellow", "ERROR": "red"}
    c = colors.get(level, "white")
    console.print(
        f"[dim][{now}][/dim] "
        f"[bold magenta][{name[:12]}][/bold magenta] "
        f"[bold blue][{tid}][/bold blue] "
        f"[bold {c}][{level}][/bold {c}] {msg}"
    )


# ── Modeles ───────────────────────────────────────────────────────

@dataclass
class Task:
    id:         int
    email:      str
    password:   str
    match_slug: str
    category:   str   = ""   # ex: CAT15, ou vide = pas de filtre
    max_price:  float = 0.0
    min_price:  float = 0.0
    quantity:   int   = 1
    proxy:      str   = ""
    status:     str   = "pending"


@dataclass
class Seat:
    seat_id:     str
    seat_number: str
    seat_row:    int
    category_id: str
    zone_id:     str
    available:   bool = True


@dataclass
class MatchInfo:
    slug:        str
    match_url:   str
    token:       str           # _token CSRF pour les POST
    show_id:     str           # identifiant du show/match
    zones:       List[dict] = field(default_factory=list)    # [{zone_id, category_id}, ...]
    categories:  List[dict] = field(default_factory=list)


# ── Session HTTP ──────────────────────────────────────────────────

def load_session_cookies(path: str) -> list:
    try:
        return json.loads(Path(path).read_text()).get("cookies", [])
    except Exception:
        return []


def make_session(cookies: list, proxy: str = "") -> CurlSession:
    s = CurlSession(impersonate="chrome124")
    s.headers.update({
        "User-Agent":         "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
        "Accept-Language":    "fr",
        "Accept":             "text/html,application/xhtml+xml,*/*;q=0.9",
        "sec-ch-ua":          '"Chromium";v="125", "Not.A/Brand";v="24"',
        "sec-ch-ua-mobile":   "?0",
        "sec-ch-ua-platform": '"Linux"',
    })
    if proxy:
        s.proxies = {"http": proxy, "https": proxy}
    # Methode B : Cookie header brut (bypass QueueIT/Cloudflare)
    billeterie_parts = []
    other_parts = []
    for c in cookies:
        name   = c.get("name", "")
        value  = c.get("value", "")
        domain = c.get("domain", "")
        if not name or not value:
            continue
        if "billetterie.psg.fr" in domain:
            billeterie_parts.append(f"{name}={value}")
        elif "psg.fr" in domain:
            other_parts.append(f"{name}={value}")
    all_parts = billeterie_parts + other_parts
    if all_parts:
        s.headers["Cookie"] = "; ".join(all_parts)
    return s


def clean_slug(raw: str) -> str:
    s = raw.strip().lower()
    s = re.sub(r'^match-foot-masculin-', '', s)
    return s


# ══════════════════════════════════════════════════════════════════
# TASK RUNNER — HTTP pur
# ══════════════════════════════════════════════════════════════════

class TaskRunner:

    def __init__(self, task: Task):
        self.task  = task
        self.slug  = clean_slug(task.match_slug)
        self.name  = self.slug.replace("paris-vs-", "").upper()[:12]
        self.L     = lambda lvl, msg: log(self.name, task.id, lvl, msg)
        self.sess_path = str(SESSIONS_DIR / f"session_{task.id}.json")
        self.s: Optional[CurlSession] = None

    def run(self):
        self.L("INFO", "Task initiated")
        try:
            self._init_session()
            match_info = self._fetch_match_page()
            if not match_info:
                return
            seats = self._monitor_seats(match_info)
            if seats:
                self._add_to_cart(seats[0], match_info)
        except Exception as e:
            self.L("ERROR", str(e))
            self.task.status = "error"

    # ── Init session ──────────────────────────────────────────────

    def _init_session(self):
        import shutil
        if not Path(self.sess_path).exists() and Path(SESSION_FILE).exists():
            shutil.copy(SESSION_FILE, self.sess_path)
        try:
            data = json.loads(Path(self.sess_path).read_text())
            age_h = (time.time() - data.get("timestamp", 0)) / 3600
            if age_h > 6:
                self.L("WARNING", f"Session is {age_h:.1f}h old — run get_session.py to refresh")
        except Exception:
            pass
        cookies = load_session_cookies(self.sess_path)
        self.s = make_session(cookies, self.task.proxy)
        proxy_info = self.task.proxy.split("@")[-1] if self.task.proxy else "none"
        self.L("INFO", f"Session loaded — proxy: {proxy_info}")

    # ── Etape 1 : charger la page du match ───────────────────────

    def _fetch_match_page(self) -> Optional[MatchInfo]:
        """
        GET /fr/second/match-foot-masculin-{slug}/
        Extrait : _token, show_id, zones disponibles, categories
        """
        url = f"{BASE}/fr/second/match-foot-masculin-{self.slug}/"
        self.s.headers["Referer"] = BASE + "/fr/"
        self.s.headers["Accept"]  = "text/html,application/xhtml+xml,*/*;q=0.9"

        self.L("INFO", f"Loading match page: {url}")
        try:
            r = self.s.get(url, timeout=15)
        except Exception as e:
            self.L("ERROR", f"Cannot load match page: {e}")
            return None

        if r.status_code == 403:
            self.L("ERROR",
                "Match page returned 403 — session expired or IP blocked.\n"
                "         Fix 1 : Run  python3 get_session.py  to refresh cookies\n"
                "         Fix 2 : Add a proxy in your CSV column 'proxy'\n"
                "                 Format: http://user:pass@host:port"
            )
            return None
        if r.status_code != 200:
            self.L("ERROR", f"Match page returned {r.status_code}")
            return None

        html = r.text

        # Extraire le _token CSRF
        token = self._extract_token(html)
        if not token:
            self.L("WARNING", "CSRF token not found — page may need fresh session")
            return None

        # Extraire le show_id depuis l'URL ou le HTML
        # Pattern observe: data-show="pmakvxbzkl" ou similaire
        show_id = ""
        m = re.search(r'data-show=["\']([a-z0-9]+)["\']', html)
        if m:
            show_id = m.group(1)
        else:
            # Chercher dans les URLs de la page
            m2 = re.search(r'/second/[^/]+/([a-z0-9]{10})(?:/|")', html)
            if m2:
                show_id = m2.group(1)

        # Extraire les zones disponibles depuis le SVG
        zones = self._extract_zones(html)

        self.L("INFO", f"Match page loaded — token={token[:15]}... zones={len(zones)} show={show_id[:8] if show_id else 'unknown'}")

        return MatchInfo(
            slug=self.slug,
            match_url=url,
            token=token,
            show_id=show_id,
            zones=zones,
        )

    def _extract_token(self, html: str) -> str:
        """Extrait le _token CSRF depuis le HTML."""
        patterns = [
            r'name=["\']_token["\'][^>]+value=["\']([^"\']+)["\']',
            r'value=["\']([^"\']+)["\']\s+[^>]*name=["\']_token["\']',
            r'"_token"\s*:\s*"([^"]+)"',
            r'data-token=["\']([^"\']+)["\']',
        ]
        for p in patterns:
            m = re.search(p, html, re.IGNORECASE)
            if m:
                return m.group(1)
        return ""

    def _extract_zones(self, html: str) -> List[dict]:
        """Extrait les zones et categories depuis le SVG du plan."""
        zones = []
        seen = set()
        # Pattern: data-zone-id="xxx" data-category-id="yyy"
        for m in re.finditer(
            r'data-(?:zone-id|zone)=["\']([a-z0-9]+)["\'][^>]*data-category(?:-id)?=["\']([a-z0-9]+)["\']',
            html
        ):
            key = (m.group(1), m.group(2))
            if key not in seen:
                seen.add(key)
                zones.append({"zone_id": m.group(1), "category_id": m.group(2)})

        # Pattern inverse
        for m in re.finditer(
            r'data-category(?:-id)?=["\']([a-z0-9]+)["\'][^>]*data-(?:zone-id|zone)=["\']([a-z0-9]+)["\']',
            html
        ):
            key = (m.group(2), m.group(1))
            if key not in seen:
                seen.add(key)
                zones.append({"zone_id": m.group(2), "category_id": m.group(1)})

        # Fallback: chercher uniquement les category_id
        if not zones:
            for m in re.finditer(r'data-category(?:-id)?=["\']([a-z0-9]{10})["\']', html):
                cid = m.group(1)
                key = ("", cid)
                if key not in seen:
                    seen.add(key)
                    zones.append({"zone_id": "", "category_id": cid})

        return zones

    # ── Etape 2 : recuperer les sieges disponibles ────────────────

    def _monitor_seats(self, match_info: MatchInfo) -> List[Seat]:
        """
        Monitore les disponibilites en appelant l'endpoint zones/details.
        Retourne des sieges des qu'ils sont disponibles.
        """
        self.L("INFO", f"Monitoring {self.name} availability...")

        url = f"{BASE}/fr/second/match-foot-masculin-{self.slug}/plan/zones/details"
        self.s.headers["Referer"]          = match_info.match_url
        self.s.headers["X-Requested-With"] = "XMLHttpRequest"
        self.s.headers["Accept"]           = "application/json, text/html, */*"

        max_attempts = 120  # 10 minutes max (5s entre chaque)

        for attempt in range(max_attempts):
            seats = self._fetch_seats_for_all_zones(url, match_info)

            if seats:
                filtered = self._filter_seats(seats)
                if filtered:
                    self.L("SUCCESS", f"Tickets found! {len(filtered)} listings available.")
                    return filtered
                else:
                    if attempt == 0:
                        self.L("INFO", f"Tickets found but filtered out (price/category criteria)")

            if attempt > 0 and attempt % 12 == 0:
                self.L("INFO", f"Still monitoring... (attempt {attempt})")
                # Recharger la page pour un nouveau token
                match_info = self._fetch_match_page() or match_info

            time.sleep(5)

        self.L("WARNING", "No tickets found after timeout.")
        return []

    def _fetch_seats_for_all_zones(self, url: str, match_info: MatchInfo) -> List[Seat]:
        """
        Appelle zones/details pour chaque zone disponible.
        Retourne tous les sieges disponibles.
        """
        all_seats = []

        # Si pas de zones connues, essayer sans zone specifique
        zones_to_try = match_info.zones if match_info.zones else [{"zone_id": "", "category_id": ""}]

        # Deduplication par category_id pour eviter les doublons
        seen_categories = set()
        unique_zones = []
        for z in zones_to_try:
            cat = z.get("category_id", "")
            if cat and cat not in seen_categories:
                seen_categories.add(cat)
                unique_zones.append(z)
            elif not cat:
                unique_zones.append(z)

        for zone in unique_zones[:10]:  # max 10 zones par cycle
            seats = self._fetch_zone_seats(url, match_info, zone)
            all_seats.extend(seats)
            if all_seats:
                break  # Assez de sieges trouves

        return all_seats

    def _fetch_zone_seats(self, url: str, match_info: MatchInfo, zone: dict) -> List[Seat]:
        """
        POST /fr/second/.../plan/zones/details
        Retourne les sieges disponibles pour une zone.
        """
        # Construire le form-data (multipart)
        min_p = str(self.task.min_price).replace(".", ",") if self.task.min_price else "0,00"
        max_p = str(self.task.max_price).replace(".", ",") if self.task.max_price else "9999,00"

        data = {
            "sorts[price]":         "",
            "filters[price][min]":  min_p,
            "filters[price][max]":  max_p,
        }
        if zone.get("zone_id"):
            data["zone"] = zone["zone_id"]
        if zone.get("category_id"):
            data["category"] = zone["category_id"]

        try:
            r = self.s.post(url, data=data, timeout=10)
            if r.status_code != 200:
                return []

            # Parser le HTML retourne pour extraire data-seat-id
            html_response = r.text
            if "json" in r.headers.get("content-type", ""):
                try:
                    body = r.json()
                    html_response = body.get("bookingSeatsMap", "") or body.get("html", "") or r.text
                except Exception:
                    pass

            return self._parse_seats_from_svg(html_response, zone.get("category_id", ""), zone.get("zone_id", ""))

        except Exception as e:
            return []

    def _parse_seats_from_svg(self, html: str, category_id: str, zone_id: str) -> List[Seat]:
        """
        Parse le SVG retourne par zones/details.
        Cherche les elements avec data-available="1" et data-seat-id.

        Format observe:
          data-seat-id="zobexblllk"
          data-seat-number="59,60"
          data-seat-row="25"
          data-available="1"
          data-category-id="lwybozdogp"
        """
        seats = []
        for m in re.finditer(
            r'data-seat-id=["\']([^"\']+)["\']'
            r'[^>]*data-seat-number=["\']([^"\']*)["\']'
            r'[^>]*data-seat-row=["\'](\d+)["\']'
            r'[^>]*data-(?:access|available)=["\']([^"\']*)["\']'
            r'(?:[^>]*data-available=["\'](\d)["\'])?',
            html
        ):
            seat_id     = m.group(1)
            seat_number = m.group(2)
            seat_row    = int(m.group(3))
            available   = m.group(5) == "1" if m.group(5) else m.group(4) == "1"

            if available:
                seats.append(Seat(
                    seat_id=seat_id,
                    seat_number=seat_number,
                    seat_row=seat_row,
                    category_id=category_id,
                    zone_id=zone_id,
                    available=True,
                ))

        # Pattern simplifie si le precedent ne marche pas
        if not seats:
            for m in re.finditer(r'data-seat-id=["\']([a-z0-9]+)["\'][^>]*data-available=["\']1["\']', html):
                seats.append(Seat(
                    seat_id=m.group(1),
                    seat_number="",
                    seat_row=0,
                    category_id=category_id,
                    zone_id=zone_id,
                ))

        return seats

    def _filter_seats(self, seats: List[Seat]) -> List[Seat]:
        result = seats[:]
        if self.task.category:
            cat = self.task.category.lower()
            result = [s for s in result if cat in s.category_id.lower() or cat in s.zone_id.lower()]
        return result

    # ── Etape 3 : ajouter au panier ───────────────────────────────

    def _add_to_cart(self, seat: Seat, match_info: MatchInfo):
        """
        POST /fr/cart/add-listing-to-cart
        form-data:
          listing = seat_id
          _token  = CSRF token
          show    = show_id
        """
        self.L("INFO", f"Lot found (seat {seat.seat_number} row {seat.seat_row}), trying to add to cart...")

        url = f"{BASE}/fr/cart/add-listing-to-cart"
        self.s.headers["Referer"]          = match_info.match_url
        self.s.headers["X-Requested-With"] = "XMLHttpRequest"
        self.s.headers["Accept"]           = "application/json, text/html, */*"

        data = {
            "listing": seat.seat_id,
            "_token":  match_info.token,
            "show":    match_info.show_id,
        }

        self.L("INFO", f"POST add-listing-to-cart — seat_id={seat.seat_id}")

        try:
            r = self.s.post(url, data=data, timeout=15)
        except Exception as e:
            self.L("ERROR", f"Cart request failed: {e}")
            self.task.status = "error"
            return

        if r.status_code != 200:
            self.L("ERROR", f"Cart returned HTTP {r.status_code}")
            self.task.status = "failed"
            return

        # Verifier la reponse JSON
        try:
            body = r.json()
            dialog_html = body.get("dialog", "")

            if "ajoutée" in dialog_html or "ajoutee" in dialog_html.lower() or "panier" in dialog_html.lower():
                self.L("SUCCESS", "Lot added to cart, proceeding to checkout")
                self.L("INFO", "Setting payment mode (client has 15 min to pay)")
                self.task.status = "cart"

                # Sauvegarder les cookies mis a jour
                current_cookies = [
                    {"name": k, "value": v, "domain": ".psg.fr"}
                    for k, v in self.s.cookies.items()
                ]
                Path(self.sess_path).write_text(json.dumps({
                    "cookies": current_cookies,
                    "timestamp": time.time(),
                    "cart_url": BASE + "/fr/cart/",
                    "seat_id": seat.seat_id,
                }, indent=2))

            elif "erreur" in dialog_html.lower() or "error" in dialog_html.lower():
                self.L("WARNING", f"Cart error in response")
                self.task.status = "failed"
            else:
                # Reponse inattendue — logger pour debug
                self.L("WARNING", f"Unexpected response: {dialog_html[:100]}")
                self.task.status = "failed"

        except Exception as e:
            self.L("ERROR", f"Response parse error: {e} — raw: {r.text[:200]}")
            self.task.status = "error"


# ══════════════════════════════════════════════════════════════════
# INTERFACE
# ══════════════════════════════════════════════════════════════════

BANNER = """[bold red]
 ██████╗ ███████╗ ██████╗     ██████╗  ██████╗ ████████╗
 ██╔══██╗██╔════╝██╔════╝     ██╔══██╗██╔═══██╗╚══██╔══╝
 ██████╔╝███████╗██║  ███╗    ██████╔╝██║   ██║   ██║
 ██╔═══╝ ╚════██║██║   ██║    ██╔══██╗██║   ██║   ██║
 ██║     ███████║╚██████╔╝    ██████╔╝╚██████╔╝   ██║
 ╚═╝     ╚══════╝ ╚═════╝     ╚═════╝  ╚═════╝    ╚═╝
[/bold red][dim]       PSG Ticketplace Bot — HTTP Edition[/dim]"""


def load_csv(path: str) -> List[Task]:
    tasks = []
    with open(path, newline="", encoding="utf-8") as f:
        for i, row in enumerate(csv.DictReader(f), 1):
            t = Task(
                id=i,
                email=row.get("email", "").strip(),
                password=row.get("password", "").strip(),
                match_slug=row.get("match_slug", "").strip(),
                category=row.get("category", "").strip(),
                max_price=float(row.get("max_price", 0) or 0),
                min_price=float(row.get("min_price", 0) or 0),
                quantity=int(row.get("quantity", 1) or 1),
                proxy=row.get("proxy", "").strip(),
            )
            if t.email and t.match_slug:
                tasks.append(t)
    return tasks


def create_task_interactive() -> Task:
    # Charger les matchs depuis available_matches.txt
    matches = {}
    if Path("available_matches.txt").exists():
        for i, line in enumerate(Path("available_matches.txt").read_text().splitlines(), 1):
            if "|" in line and not line.startswith("#"):
                parts = line.split("|")
                label = parts[0].strip()
                slug  = parts[1].strip()
                if slug:
                    matches[str(i)] = (slug, label)

    if matches:
        console.print("\n[bold cyan]Matchs disponibles :[/bold cyan]")
        for k, (slug, label) in matches.items():
            console.print(f"  [cyan]{k}[/cyan]. {label:30s} [yellow]{slug}[/yellow]")
        console.print("  [cyan]M[/cyan]. Entrer manuellement\n")
        choice = input("Choix match : ").strip()
        slug = matches[choice][0] if choice in matches else input("Slug : ").strip()
    else:
        console.print("[yellow]Lance list_matches.py pour voir les matchs.[/yellow]")
        slug = input("Slug du match : ").strip()

    email    = input("Email PSG    : ").strip()
    password = getpass.getpass("Mot de passe : ")
    cat      = input("Categorie (ex: CAT15, vide=any) : ").strip()
    max_p    = float(input("Prix max euros (0=sans limite) : ").strip() or "0")
    min_p    = float(input("Prix min euros (0=sans limite) : ").strip() or "0")

    return Task(
        id=1, email=email, password=password,
        match_slug=slug, category=cat,
        max_price=max_p, min_price=min_p,
    )


def show_summary(tasks: List[Task]):
    t = Table(border_style="blue")
    t.add_column("#",      style="dim", width=4)
    t.add_column("Email",  style="cyan")
    t.add_column("Match",  style="white")
    t.add_column("Cat",    style="yellow")
    t.add_column("Prix",   style="green")
    t.add_column("Statut", style="bold")
    for task in tasks:
        c = {"cart": "green", "failed": "red", "error": "red"}.get(task.status, "white")
        slug_display = clean_slug(task.match_slug)
        price_range  = f"{task.min_price}-{task.max_price}e" if task.max_price else "any"
        t.add_row(
            str(task.id), task.email[:25], slug_display[:25],
            task.category or "any", price_range,
            f"[{c}]{task.status}[/{c}]",
        )
    console.print(t)


def run_parallel(tasks: List[Task]):
    console.print(f"\n[bold green]Lancement de {len(tasks)} tache(s) (HTTP pur)...[/bold green]\n")
    threads = []
    for task in tasks:
        t = threading.Thread(target=TaskRunner(task).run, daemon=True)
        threads.append(t)
        t.start()
        time.sleep(0.1)  # demarrage quasi-simultane
    for t in threads:
        t.join()


def main():
    console.print(Panel(BANNER, border_style="red"))

    # Mode CSV direct
    if len(sys.argv) > 1 and Path(sys.argv[1]).exists():
        tasks = load_csv(sys.argv[1])
        console.print(f"  {len(tasks)} tache(s) depuis [cyan]{sys.argv[1]}[/cyan]")
        show_summary(tasks)
        if input("Lancer ? [o/n] ").lower() == "o":
            run_parallel(tasks)
            show_summary(tasks)
        return

    console.print("\n[cyan]1[/cyan]. Nouvelle tache")
    console.print("[cyan]2[/cyan]. Charger CSV")
    console.print("[cyan]Q[/cyan]. Quitter\n")
    choice = input("Choix : ").strip().upper()

    if choice == "1":
        tasks = [create_task_interactive()]
    elif choice == "2":
        csvs = sorted(Path(".").glob("*.csv"))
        if not csvs:
            console.print("[yellow]Aucun CSV.[/yellow]")
            return
        for i, f in enumerate(csvs, 1):
            console.print(f"  [cyan]{i}[/cyan]. {f.name}")
        tasks = load_csv(str(csvs[int(input("Choix : ").strip()) - 1]))
    else:
        return

    show_summary(tasks)
    if input("\nLancer ? [o/n] ").lower() != "o":
        return

    run_parallel(tasks)
    show_summary(tasks)

    for task in tasks:
        if task.status == "cart":
            try:
                data = json.loads((SESSIONS_DIR / f"session_{task.id}.json").read_text())
                console.print(f"\n  [bold green]PANIER PRET[/bold green] — Tache {task.id}")
                console.print(f"     {BASE}/fr/cart/")
                console.print("     15 minutes pour payer !")
            except Exception:
                pass


if __name__ == "__main__":
    main()
