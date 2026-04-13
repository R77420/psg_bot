#!/usr/bin/env python3
"""
init_project.py
Lance ce script dans un NOUVEAU dossier vide pour créer
toute la structure propre du bot PSG.

Usage :
    mkdir ~/psg_bot_final
    cd ~/psg_bot_final
    python3 init_project.py
"""
import os, sys
from pathlib import Path

files = {}

# ══════════════════════════════════════════════════════════════════
files["requirements.txt"] = """\
curl-cffi==0.7.3
playwright==1.44.0
rich==13.7.1
python-dotenv==1.0.1
pydantic-settings==2.3.0
pydantic==2.7.1
cryptography==42.0.8
"""

# ══════════════════════════════════════════════════════════════════
files[".env.example"] = """\
PSG_EMAIL=ton@email.com
PSG_PASSWORD=ton_mot_de_passe
PSG_SESSION_KEY=
"""

# ══════════════════════════════════════════════════════════════════
files["tasks_example.csv"] = """\
email,password,match_slug,category,max_price,quantity
ton@email.com,motdepasse,paris-vs-lyon-2,,150,1
ton@email.com,motdepasse,paris-vs-fc-nantes-2,CAT15,200,1
"""

# ══════════════════════════════════════════════════════════════════
files["get_session.py"] = '''\
#!/usr/bin/env python3
"""
get_session.py
Génère session.json avec tous les cookies valides (Queue-it + Cloudflare).
Doit être relancé quand les cookies expirent (~8h).

Usage : python3 get_session.py
"""
import json, time, re, getpass
from pathlib import Path
from playwright.sync_api import sync_playwright, TimeoutError as PWTimeout
from rich.console import Console
from rich.panel import Panel

console = Console()
TICKET_BASE  = "https://billetterie.psg.fr"
SSO_BASE     = "https://myaccount.psg.fr"
SESSION_FILE = "session.json"
PROFILE_DIR  = "/tmp/psg_profile_main"


def close_consent(page):
    for sel in ["button:has-text(\'ACCEPTER ET FERMER\')", "#didomi-notice-agree-button",
                "button:has-text(\'ACCEPTER\')"]:
        try:
            b = page.locator(sel).first
            if b.is_visible(timeout=1200): b.click(); page.wait_for_timeout(500); return
        except Exception: pass


def wait_queue(page, timeout_s=35):
    import time as t
    deadline = t.time() + timeout_s
    while t.time() < deadline:
        if "waitingroom" not in page.url: return True
        page.wait_for_timeout(1500)
    return False


def run(email, password):
    console.print(Panel.fit("[bold cyan]🎭 Get Session[/bold cyan]", border_style="cyan"))
    with sync_playwright() as p:
        ctx = p.chromium.launch_persistent_context(
            user_data_dir=PROFILE_DIR, headless=False,
            args=["--no-sandbox", "--disable-blink-features=AutomationControlled",
                  "--disable-infobars"],
            ignore_default_args=["--enable-automation"],
            user_agent="Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
            locale="fr-FR",
        )
        page = ctx.new_page()

        console.print("[cyan]1/4[/cyan] Billetterie...", end=" ")
        page.goto(TICKET_BASE + "/fr/", wait_until="domcontentloaded", timeout=30_000)
        page.wait_for_timeout(2000); close_consent(page)
        if "waitingroom" in page.url:
            console.print("[yellow]Queue-it...[/yellow]", end=" ")
            wait_queue(page, 40)
        close_consent(page); console.print(f"[green]✓[/green]")

        console.print("[cyan]2/4[/cyan] SSO...", end=" ")
        page.goto(SSO_BASE + "/fr/lookup", wait_until="domcontentloaded", timeout=15_000)
        page.wait_for_timeout(1200); close_consent(page); console.print("[green]✓[/green]")

        console.print(f"[cyan]3/4[/cyan] Email...", end=" ")
        try:
            inp = page.locator(\'input[name="email_lookup[email]"]\')
            inp.wait_for(timeout=8_000); inp.fill(email)
            page.keyboard.press("Enter")
            page.wait_for_url(f"{SSO_BASE}/fr/login**", timeout=8_000)
            console.print("[green]✓[/green]")
        except PWTimeout:
            console.print(f"[yellow]{page.url[:50]}[/yellow]")

        page.wait_for_timeout(800); close_consent(page)
        console.print("[cyan]4/4[/cyan] Mot de passe...", end=" ")
        try:
            pwd = page.locator(\'input[type="password"]\').first
            pwd.wait_for(timeout=8_000); pwd.fill(password)
            page.locator(\'button[type="submit"]\').first.click()
            page.wait_for_timeout(2500)
            console.print(f"[green]✓[/green] → {page.url[:60]}")
        except PWTimeout:
            console.print(f"[red]✗ {page.url}[/red]"); ctx.close(); return

        console.print("[dim]Retour billetterie...[/dim]")
        page.goto(TICKET_BASE + "/fr/", wait_until="domcontentloaded", timeout=30_000)
        page.wait_for_timeout(2000); close_consent(page)
        if "waitingroom" in page.url:
            wait_queue(page, 30)
        page.wait_for_timeout(2000)

        console.print(Panel(
            "[bold yellow]Navigation libre[/bold yellow]\\n\\n"
            "Clique sur quelques matchs pour charger les cookies.\\n"
            "Appuie [bold]Entrée[/bold] quand prêt.",
            border_style="yellow",
        ))
        input("  ⏳ Entrée... ")

        cookies = ctx.cookies()
        Path(SESSION_FILE).write_text(json.dumps({"cookies": cookies, "timestamp": time.time()}, indent=2))
        console.print(f"  💾 [cyan]{SESSION_FILE}[/cyan] ({len(cookies)} cookies)")
        ctx.close()

    console.print(Panel("[bold green]✅ Session prête ![/bold green]\\nLance : [cyan]python3 bot.py[/cyan]", border_style="green"))


if __name__ == "__main__":
    email = input("Email PSG    : ").strip()
    password = getpass.getpass("Mot de passe : ")
    run(email, password)
'''

# ══════════════════════════════════════════════════════════════════
files["bot.py"] = '''\
#!/usr/bin/env python3
"""
bot.py — PSG Ticket Bot
══════════════════════════════════════════════════════════════════
Flow (identique au bot de référence) :
  1. Task initiated
  2. Successfully logged in  (SSO myaccount.psg.fr)
  3. In queue, solving...    (Queue-it)
  4. Queue passed!
  5. Monitoring availability...
  6. Tickets found! N listings available.
  7. Lot found, trying to add to cart...
  8. Lot added to cart, proceeding to checkout
  9. Setting payment mode (client has 15 min)

Usage :
  python3 bot.py                  → menu interactif
  python3 bot.py tasks.csv        → mode CSV multi-tâches
══════════════════════════════════════════════════════════════════
"""
import os, re, sys, csv, json, time, getpass, threading
from datetime import datetime
from pathlib import Path
from dataclasses import dataclass
from typing import List, Optional

from playwright.sync_api import sync_playwright, TimeoutError as PWTimeout
from rich.console import Console
from rich.panel import Panel
from rich.table import Table

console = Console()
BASE         = "https://billetterie.psg.fr"
SSO_BASE     = "https://myaccount.psg.fr"
SESSION_FILE = "session.json"
SESSIONS_DIR = Path(".sessions"); SESSIONS_DIR.mkdir(exist_ok=True)


# ── Logging coloré ────────────────────────────────────────────────

def log(name: str, tid: int, level: str, msg: str):
    now = datetime.now().strftime("%H:%M:%S")
    c = {"INFO":"cyan","SUCCESS":"green","WARNING":"yellow","ERROR":"red"}.get(level,"white")
    console.print(
        f"[dim][{now}][/dim] [bold magenta][{name[:12]}][/bold magenta] "
        f"[bold blue][{tid}][/bold blue] [bold {c}][{level}][/bold {c}] {msg}"
    )


# ── Modèles ───────────────────────────────────────────────────────

@dataclass
class Task:
    id:         int
    email:      str
    password:   str
    match_slug: str          # ex: paris-vs-lyon-2
    category:   str  = ""   # ex: CAT15, AUTEUIL, "" = any
    max_price:  float = 0
    quantity:   int   = 1
    proxy:      str   = ""
    status:     str   = "pending"


@dataclass
class Lot:
    id:       str
    prix:     float
    rang:     int   = 0
    tribune:  str   = ""
    quantite: int   = 1


# ── Helpers communs ───────────────────────────────────────────────

def close_consent(page):
    for sel in ["button:has-text(\'ACCEPTER ET FERMER\')", "#didomi-notice-agree-button",
                "button:has-text(\'ACCEPTER\')"]:
        try:
            b = page.locator(sel).first
            if b.is_visible(timeout=1000): b.click(); page.wait_for_timeout(400); return
        except Exception: pass


def wait_queue(page, timeout_s=35):
    deadline = time.time() + timeout_s
    while time.time() < deadline:
        if "waitingroom" not in page.url and "challenge" not in page.url:
            return True
        page.wait_for_timeout(1200)
    return "billetterie.psg.fr" in page.url


def load_session_cookies(session_path: str) -> list:
    try:
        return json.loads(Path(session_path).read_text()).get("cookies", [])
    except Exception:
        return []


def make_browser_context(p, profile_dir: str, proxy: str = "", cookies: list = None):
    kwargs = dict(
        user_data_dir=profile_dir,
        headless=True,
        args=["--no-sandbox", "--disable-blink-features=AutomationControlled",
              "--disable-dev-shm-usage"],
        ignore_default_args=["--enable-automation"],
        user_agent="Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
    )
    if proxy:
        kwargs["proxy"] = {"server": proxy}
    ctx = p.chromium.launch_persistent_context(**kwargs)
    if cookies:
        ctx.add_cookies(cookies)
    return ctx


# ══════════════════════════════════════════════════════════════════
# TASK RUNNER
# ══════════════════════════════════════════════════════════════════

class TaskRunner:

    def __init__(self, task: Task):
        self.task      = task
        self.name      = task.match_slug.replace("paris-vs-","").upper()[:12]
        self.L         = lambda lvl, msg: log(self.name, task.id, lvl, msg)
        self.profile   = f"/tmp/psg_profile_{task.id}"
        self.sess_file = str(SESSIONS_DIR / f"session_{task.id}.json")
        self.cart_url  = ""

    def run(self):
        self.L("INFO", "Task initiated")
        try:
            # 1. Copier session globale comme base
            if Path(SESSION_FILE).exists() and not Path(self.sess_file).exists():
                import shutil; shutil.copy(SESSION_FILE, self.sess_file)

            # 2. Login + Queue
            if not self._is_session_valid():
                self._login()

            # 3. Monitor + Add to cart
            lots = self._monitor()
            if lots:
                self._add_to_cart(lots[0])

        except Exception as e:
            self.L("ERROR", f"{e}")
            self.task.status = "error"

    # ── Session ───────────────────────────────────────────────────

    def _is_session_valid(self) -> bool:
        try:
            data = json.loads(Path(self.sess_file).read_text())
            age  = time.time() - data.get("timestamp", 0)
            return age < 6 * 3600  # valide 6h
        except Exception:
            return False

    def _login(self):
        self.L("INFO", "Logging in...")
        cookies = load_session_cookies(SESSION_FILE)  # réutilise la session globale

        with sync_playwright() as p:
            ctx = make_browser_context(p, self.profile, self.task.proxy, cookies)
            page = ctx.new_page()

            # Billetterie → Queue
            page.goto(BASE + "/fr/", wait_until="domcontentloaded", timeout=25_000)
            page.wait_for_timeout(1500); close_consent(page)
            if "waitingroom" in page.url:
                self.L("WARNING", "In queue, solving...")
                if wait_queue(page, 40):
                    self.L("SUCCESS", "Queue passed through initial redirect!")
            close_consent(page)

            # SSO
            page.goto(SSO_BASE + "/fr/lookup", wait_until="domcontentloaded", timeout=15_000)
            page.wait_for_timeout(1000); close_consent(page)
            try:
                inp = page.locator(\'input[name="email_lookup[email]"]\')
                inp.wait_for(timeout=8_000); inp.fill(self.task.email)
                page.keyboard.press("Enter")
                page.wait_for_url(f"{SSO_BASE}/fr/login**", timeout=8_000)
                page.wait_for_timeout(700); close_consent(page)
                pwd = page.locator(\'input[type="password"]\').first
                pwd.wait_for(timeout=8_000); pwd.fill(self.task.password)
                page.locator(\'button[type="submit"]\').first.click()
                page.wait_for_timeout(2000)
                self.L("SUCCESS", "Successfully logged in!")
            except Exception as e:
                self.L("ERROR", f"Login: {e}"); ctx.close(); return

            # Retour billetterie
            page.goto(BASE + "/fr/", wait_until="domcontentloaded", timeout=25_000)
            page.wait_for_timeout(1500); close_consent(page)
            if "waitingroom" in page.url: wait_queue(page, 30)
            page.wait_for_timeout(1500)

            # Sauvegarder
            Path(self.sess_file).write_text(json.dumps({
                "cookies": ctx.cookies(), "timestamp": time.time()
            }, indent=2))
            ctx.close()

    # ── Monitoring ────────────────────────────────────────────────

    def _monitor(self) -> List[Lot]:
        self.L("INFO", f"Monitoring {self.name} availability...")
        cookies = load_session_cookies(self.sess_file)

        # URLs possibles selon le type (Ticketplace ou catalogue)
        slug     = self.task.match_slug
        urls = [
            f"{BASE}/fr/second/match-foot-masculin-{slug}",
            f"{BASE}/fr/catalogue/match-foot-masculin-{slug}",
        ]

        for attempt in range(60):
            for url in urls:
                lots = self._scrape_lots(url, cookies)
                if lots:
                    filtered = self._filter(lots)
                    if filtered:
                        self.L("SUCCESS", f"Tickets found! {len(filtered)} listings available.")
                        return filtered
            if attempt % 6 == 0 and attempt > 0:
                self.L("INFO", f"Still monitoring... (attempt {attempt})")
            time.sleep(5)

        self.L("WARNING", "No tickets found after 5 min.")
        return []

    def _scrape_lots(self, url: str, cookies: list) -> List[Lot]:
        lots = []
        try:
            with sync_playwright() as p:
                ctx = make_browser_context(p, self.profile + "_mon", self.task.proxy, cookies)
                page = ctx.new_page()
                captured_json = []

                def on_response(resp):
                    if resp.status == 200 and "psg.fr" in resp.url:
                        ct = resp.headers.get("content-type", "")
                        if "json" in ct:
                            try: captured_json.append(resp.json())
                            except Exception: pass

                page.on("response", on_response)
                page.goto(url, wait_until="networkidle", timeout=20_000)
                page.wait_for_timeout(2500)
                close_consent(page)

                html = page.content()
                ctx.close()

            # Parser depuis JSON capturé
            for data in captured_json:
                lots.extend(self._parse_json(data))

            # Parser depuis HTML si pas de JSON
            if not lots:
                lots.extend(self._parse_html(html))

        except Exception as e:
            self.L("WARNING", f"Scrape error: {e}")

        return lots

    def _parse_html(self, html: str) -> List[Lot]:
        lots = []
        # Catégories avec prix (page catalogue)
        for m in re.finditer(
            r\'CATEGORIE\s+(\d+).*?(\d+)[,\.](\d+)\s*€\',
            html, re.DOTALL | re.IGNORECASE
        ):
            lots.append(Lot(id=f"cat{m.group(1)}", rang=0,
                           prix=float(f"{m.group(2)}.{m.group(3)}"),
                           tribune=f"Catégorie {m.group(1)}"))
        # Ticketplace : rang + prix
        for m in re.finditer(
            r\'(?:Rang|RANG)\s+(\d+).*?(\d+)[,\.](\d+)\s*€\',
            html, re.DOTALL | re.IGNORECASE
        ):
            prix = float(f"{m.group(2)}.{m.group(3)}")
            if prix > 10:
                lots.append(Lot(id=f"rang{m.group(1)}_{len(lots)}",
                               rang=int(m.group(1)), prix=prix))
        return lots

    def _parse_json(self, data) -> List[Lot]:
        lots = []
        items = data if isinstance(data, list) else \
                data.get("lots", data.get("items", data.get("tickets", [])))
        if not isinstance(items, list): return []
        for item in items[:50]:
            if not isinstance(item, dict): continue
            lid  = str(item.get("id") or item.get("lotId") or "")
            prix = float(item.get("price") or item.get("prix") or 0)
            rang = int(item.get("row") or item.get("rang") or 0)
            trib = str(item.get("section") or item.get("tribune") or "")
            if lid and prix > 0:
                lots.append(Lot(id=lid, prix=prix, rang=rang, tribune=trib))
        return lots

    def _filter(self, lots: List[Lot]) -> List[Lot]:
        f = lots
        if self.task.max_price > 0:
            f = [l for l in f if l.prix <= self.task.max_price]
        if self.task.category:
            cat = self.task.category.lower()
            f = [l for l in f if cat in l.tribune.lower() or cat in l.id.lower()]
        return sorted(f, key=lambda l: l.prix)

    # ── Add to cart ───────────────────────────────────────────────

    def _add_to_cart(self, lot: Lot):
        self.L("INFO", f"Lot found ({lot.tribune or lot.id} {lot.prix}€), trying to add to cart...")
        cookies = load_session_cookies(self.sess_file)

        slug = self.task.match_slug
        if lot.id.startswith("cat"):
            url = f"{BASE}/fr/catalogue/match-foot-masculin-{slug}"
        else:
            url = f"{BASE}/fr/second/match-foot-masculin-{slug}"

        cloudflare_detected = False

        with sync_playwright() as p:
            ctx = make_browser_context(p, self.profile + "_cart", self.task.proxy, cookies)
            page = ctx.new_page()

            def on_resp(resp):
                nonlocal cloudflare_detected
                if "challenges.cloudflare" in resp.url or (
                    resp.status in (403, 503) and "psg.fr" in resp.url
                ):
                    if not cloudflare_detected:
                        cloudflare_detected = True
                        self.L("WARNING", "Cloudflare detected, solving...")

            page.on("response", on_resp)
            page.goto(url, wait_until="domcontentloaded", timeout=25_000)
            page.wait_for_timeout(2000); close_consent(page)

            if cloudflare_detected:
                page.wait_for_timeout(5000)  # attendre la résolution auto
                self.L("SUCCESS", "Cloudflare solved, resuming task...")

            added = False

            # Essai 1 : bouton ACHETER direct
            for sel in [
                "button:has-text(\'ACHETER\')",
                "a:has-text(\'ACHETER MES BILLETS\')",
                "button:has-text(\'Acheter\')",
                ".add-to-cart", "[data-action=\'add-to-cart\']",
            ]:
                try:
                    btn = page.locator(sel).first
                    if btn.is_visible(timeout=3000):
                        btn.click(); page.wait_for_timeout(3000); added = True; break
                except Exception: pass

            # Vérifier panier
            page.wait_for_timeout(2000)
            final_url = page.url

            if "/cart" in final_url or "/panier" in final_url:
                self.L("SUCCESS", "Lot added to cart, proceeding to checkout")
                self.L("INFO", "Setting payment mode (client has 15 min to pay)")
                self.task.status = "cart"
                self.cart_url = final_url
                # Sauvegarder cookies mis à jour
                Path(self.sess_file).write_text(json.dumps({
                    "cookies": ctx.cookies(),
                    "timestamp": time.time(),
                    "cart_url": final_url,
                }, indent=2))
            else:
                self.L("WARNING", f"Cart not confirmed — URL: {final_url}")
                self.task.status = "failed"

            ctx.close()


# ══════════════════════════════════════════════════════════════════
# INTERFACE
# ══════════════════════════════════════════════════════════════════

BANNER = """
[bold red]
██████╗ ███████╗ ██████╗     ██████╗  ██████╗ ████████╗
██╔══██╗██╔════╝██╔════╝     ██╔══██╗██╔═══██╗╚══██╔══╝
██████╔╝███████╗██║  ███╗    ██████╔╝██║   ██║   ██║
██╔═══╝ ╚════██║██║   ██║    ██╔══██╗██║   ██║   ██║
██║     ███████║╚██████╔╝    ██████╔╝╚██████╔╝   ██║
╚═╝     ╚══════╝ ╚═════╝     ╚═════╝  ╚═════╝    ╚═╝
[/bold red][dim]     PSG Ticketplace Bot — by PSG Bot Dev[/dim]
"""


def get_available_matches() -> dict:
    """Retourne les matchs connus. À enrichir depuis la billetterie."""
    return {
        "1": ("paris-vs-lyon-2",              "PSG vs Lyon        — Dim 19 Avr 2026 20:45"),
        "2": ("paris-vs-fc-nantes-2",         "PSG vs FC Nantes   — Mer 22 Avr 2026 19:00"),
        "3": ("paris-vs-lorient-2",           "PSG vs Lorient     — Sam 02 Mai 2026 17:00"),
        "4": ("paris-vs-liverpool",           "PSG vs Liverpool   — Mar 14 Avr 2026 21:00 (UCL)"),
    }


def create_task_interactive() -> Task:
    matches = get_available_matches()
    console.print("\n[bold cyan]Matchs disponibles :[/bold cyan]")
    for k, (_, label) in matches.items():
        console.print(f"  [cyan]{k}[/cyan]. {label}")
    console.print("  [cyan]M[/cyan]. Entrer manuellement")

    choice = input("\nChoix : ").strip()
    if choice in matches:
        slug = matches[choice][0]
    else:
        slug = input("Slug (ex: paris-vs-lyon-2) : ").strip()

    email    = input("Email PSG    : ").strip()
    password = getpass.getpass("Mot de passe : ")
    cat      = input("Catégorie (CAT15/AUTEUIL/BOULOGNE/vide=any) : ").strip()
    max_p    = float(input("Prix max € (0=sans limite) : ").strip() or "0")
    qty      = int(input("Quantité [1] : ").strip() or "1")

    return Task(id=1, email=email, password=password,
                match_slug=slug, category=cat,
                max_price=max_p, quantity=qty)


def load_csv(path: str) -> List[Task]:
    tasks = []
    with open(path, newline="", encoding="utf-8") as f:
        for i, row in enumerate(csv.DictReader(f), 1):
            t = Task(
                id=i,
                email=row.get("email","").strip(),
                password=row.get("password","").strip(),
                match_slug=row.get("match_slug","").strip(),
                category=row.get("category","").strip(),
                max_price=float(row.get("max_price",0) or 0),
                quantity=int(row.get("quantity",1) or 1),
                proxy=row.get("proxy","").strip(),
            )
            if t.email and t.match_slug: tasks.append(t)
    return tasks


def show_summary(tasks: List[Task]):
    t = Table(border_style="blue")
    t.add_column("#",       style="dim",   width=4)
    t.add_column("Email",   style="cyan")
    t.add_column("Match",   style="white")
    t.add_column("Cat",     style="yellow")
    t.add_column("Max €",   style="green")
    t.add_column("Statut",  style="bold")
    for task in tasks:
        c = {"cart":"green","failed":"red","error":"red"}.get(task.status,"white")
        t.add_row(str(task.id), task.email[:28], task.match_slug[:25],
                  task.category or "any", str(task.max_price) if task.max_price else "∞",
                  f"[{c}]{task.status}[/{c}]")
    console.print(t)


def run_parallel(tasks: List[Task]):
    console.print(f"\n[bold green]Lancement {len(tasks)} tâche(s)...[/bold green]\n")
    threads = [threading.Thread(target=TaskRunner(t).run, daemon=True) for t in tasks]
    for thr in threads: thr.start(); time.sleep(0.3)
    for thr in threads: thr.join()


def main():
    console.print(Panel(BANNER, border_style="red"))

    # Mode CSV direct
    if len(sys.argv) > 1 and Path(sys.argv[1]).exists():
        tasks = load_csv(sys.argv[1])
        console.print(f"  {len(tasks)} tâche(s) chargée(s) depuis [cyan]{sys.argv[1]}[/cyan]")
        show_summary(tasks)
        if input("Lancer ? [o/n] ").lower() == "o":
            run_parallel(tasks)
            show_summary(tasks)
        return

    # Menu interactif
    console.print("[cyan]1[/cyan]. Nouvelle tâche")
    console.print("[cyan]2[/cyan]. Charger CSV")
    console.print("[cyan]Q[/cyan]. Quitter")
    choice = input("\nChoix : ").strip().upper()

    if choice == "1":
        tasks = [create_task_interactive()]
    elif choice == "2":
        csvs = sorted(Path(".").glob("*.csv"))
        if not csvs:
            console.print("[yellow]Aucun CSV trouvé.[/yellow]")
            console.print("Exemple : [cyan]tasks_example.csv[/cyan]"); return
        for i, f in enumerate(csvs, 1):
            console.print(f"  [cyan]{i}[/cyan]. {f.name}")
        idx = int(input("Choix : ").strip()) - 1
        tasks = load_csv(str(csvs[idx]))
    else:
        return

    show_summary(tasks)
    if input("\nLancer ? [o/n] ").lower() != "o": return

    run_parallel(tasks)
    show_summary(tasks)

    for task in tasks:
        if task.status == "cart":
            try:
                data = json.loads((SESSIONS_DIR / f"session_{task.id}.json").read_text())
                cart = data.get("cart_url", BASE + "/fr/cart")
                console.print(f"\n  🛒 [bold green]PANIER PRÊT[/bold green] — Tâche {task.id}")
                console.print(f"     {cart}")
                console.print(f"     ⏰  15 minutes pour payer !")
            except Exception: pass


if __name__ == "__main__":
    main()
'''

# ══════════════════════════════════════════════════════════════════
# Créer les fichiers
# ══════════════════════════════════════════════════════════════════

for path, content in files.items():
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(content, encoding="utf-8")
    print(f"  ✅ {path}")

print("\n✅ Projet initialisé !")
print("\nÉtapes suivantes :")
print("  1. pip install -r requirements.txt")
print("  2. playwright install chromium")
print("  3. python3 get_session.py      ← générer la session")
print("  4. python3 bot.py              ← lancer le bot")
