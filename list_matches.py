#!/usr/bin/env python3
"""
list_matches.py
Recupere tous les matchs disponibles sur billetterie.psg.fr
et affiche les slugs exacts a utiliser dans le CSV.

Usage : python3 list_matches.py
"""
import json
import re
from pathlib import Path
from playwright.sync_api import sync_playwright
from rich.console import Console
from rich.table import Table
from rich.panel import Panel

console = Console()
BASE         = "https://billetterie.psg.fr"
SESSION_FILE = "session.json"


def close_consent(page):
    for sel in ["button:has-text('ACCEPTER ET FERMER')", "#didomi-notice-agree-button"]:
        try:
            b = page.locator(sel).first
            if b.is_visible(timeout=1000):
                b.click()
                page.wait_for_timeout(400)
                return
        except Exception:
            pass


def wait_queue(page, timeout_s=30):
    import time
    deadline = time.time() + timeout_s
    while time.time() < deadline:
        if "waitingroom" not in page.url:
            return True
        page.wait_for_timeout(1200)
    return False


def run():
    cookies = []
    if Path(SESSION_FILE).exists():
        cookies = json.loads(Path(SESSION_FILE).read_text()).get("cookies", [])

    matches = []

    with sync_playwright() as p:
        ctx = p.chromium.launch_persistent_context(
            user_data_dir="/tmp/psg_list_matches",
            headless=True,
            args=["--no-sandbox", "--disable-blink-features=AutomationControlled"],
            ignore_default_args=["--enable-automation"],
            user_agent="Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
        )
        if cookies:
            ctx.add_cookies(cookies)

        page = ctx.new_page()
        console.print("[cyan]Chargement de la billetterie...[/cyan]", end=" ")
        page.goto(BASE + "/fr/", wait_until="domcontentloaded", timeout=30_000)
        page.wait_for_timeout(2000)
        close_consent(page)

        if "waitingroom" in page.url:
            console.print("[yellow]Queue-it...[/yellow]", end=" ")
            wait_queue(page, 30)

        close_consent(page)
        console.print("[green]OK[/green]")

        html = page.content()

        # Extraire les slugs depuis les liens catalogue et second
        found_urls = set()

        # Pattern catalogue : /fr/catalogue/match-foot-masculin-paris-vs-XXX
        for m in re.finditer(
            r'href=["\'](/fr/catalogue/match-foot-masculin-([^"\'?#]+))["\']',
            html
        ):
            found_urls.add(("catalogue", m.group(1), m.group(2)))

        # Pattern second/ticketplace : /fr/second/match-foot-masculin-paris-vs-XXX
        for m in re.finditer(
            r'href=["\'](/fr/second/match-foot-masculin-([^"\'?#]+))["\']',
            html
        ):
            found_urls.add(("ticketplace", m.group(1), m.group(2)))

        # Aussi chercher dans les data-attributes
        for m in re.finditer(
            r'match-foot-masculin-(paris-vs-[a-z0-9\-]+)',
            html
        ):
            slug_full = "paris-vs-" + m.group(1).replace("paris-vs-", "")
            slug_full = m.group(1)
            found_urls.add(("auto", f"/fr/catalogue/match-foot-masculin-{slug_full}", slug_full))

        # Visiter aussi la page calendrier pour plus de matchs
        console.print("[cyan]Chargement du calendrier...[/cyan]", end=" ")
        page.goto(BASE + "/fr/calendrier", wait_until="domcontentloaded", timeout=15_000)
        page.wait_for_timeout(2000)
        close_consent(page)
        html2 = page.content()
        console.print("[green]OK[/green]")

        for m in re.finditer(
            r'href=["\'](/fr/(?:catalogue|second)/match-foot-masculin-([^"\'?#]+))["\']',
            html2
        ):
            type_ = "catalogue" if "catalogue" in m.group(1) else "ticketplace"
            found_urls.add((type_, m.group(1), m.group(2)))

        ctx.close()

        # Parser les informations des matchs depuis les URLs
        seen_slugs = set()
        for type_, path, slug in sorted(found_urls):
            # Nettoyer le slug
            slug_clean = slug.rstrip("/").split("#")[0]

            # Extraire adversaire depuis le slug
            # Format: paris-vs-ADVERSAIRE-N ou match-foot-masculin-paris-vs-ADVERSAIRE-N
            slug_clean = slug_clean.replace("match-foot-masculin-", "")

            if slug_clean in seen_slugs:
                continue
            seen_slugs.add(slug_clean)

            # Extraire le nom de l'adversaire
            adv_match = re.search(r'paris-vs-([a-z0-9\-]+?)(?:-\d+)?$', slug_clean)
            if adv_match:
                opponent = adv_match.group(1).replace("-", " ").title()
            else:
                opponent = slug_clean

            matches.append({
                "slug":     slug_clean,
                "opponent": opponent,
                "path":     path,
                "type":     type_,
            })

    # Afficher le tableau
    if not matches:
        console.print(Panel(
            "[yellow]Aucun match trouve dans le HTML.\n\n"
            "Le site est peut-etre une SPA qui charge les matchs via JS.\n"
            "Lance get_session.py et navigue sur quelques matchs d'abord.[/yellow]",
            border_style="yellow",
        ))
        return

    t = Table(
        title="Matchs disponibles — slugs pour le CSV",
        border_style="blue",
        show_lines=True,
    )
    t.add_column("#",           style="dim", width=4)
    t.add_column("Adversaire",  style="bold white")
    t.add_column("match_slug (a copier dans le CSV)", style="cyan")
    t.add_column("Type",        style="yellow", width=12)

    for i, m in enumerate(matches, 1):
        t.add_row(
            str(i),
            m["opponent"],
            m["slug"],
            m["type"],
        )

    console.print(t)

    # Exemple CSV
    console.print("\n[bold]Exemple de ligne CSV :[/bold]")
    if matches:
        ex = matches[0]
        console.print(
            f"[yellow]email,password,match_slug,category,max_price,quantity[/yellow]"
        )
        console.print(
            f"[green]ton@email.com,motdepasse,[bold]{ex['slug']}[/bold],,150,1[/green]"
        )

    # Sauvegarder dans un fichier
    output = Path("available_matches.txt")
    lines = ["# Matchs disponibles — copie le match_slug dans ton CSV\n",
             "# Format CSV : email,password,match_slug,category,max_price,quantity\n\n"]
    for m in matches:
        lines.append(f"{m['opponent']:30s} | {m['slug']}\n")
    output.write_text("".join(lines))
    console.print(f"\n  💾 [cyan]available_matches.txt[/cyan] — liste sauvegardee")


if __name__ == "__main__":
    run()
