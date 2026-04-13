#!/usr/bin/env python3
"""
capture_network.py
================================================================
Utilise Playwright UNE SEULE FOIS pour capturer toutes les
requetes HTTP reelles de la billetterie PSG.

Ce script NE fait PAS d'achat - il enregistre juste les
requetes pour qu'on puisse les rejouer avec curl_cffi.

Resultat : network_log.json avec tous les appels API reels.

Usage : python3 capture_network.py
================================================================
"""
import json
import time
from pathlib import Path
from playwright.sync_api import sync_playwright
from rich.console import Console
from rich.panel import Panel
from rich.table import Table

console = Console()
BASE         = "https://billetterie.psg.fr"
SESSION_FILE = "session.json"
OUTPUT_FILE  = "network_log.json"

# Ignorer ces domaines (analytics, CDN, etc.)
IGNORE_DOMAINS = [
    "google-anal", "linkedin", "facebook", "hotjar", "gtm",
    "doubleclick", "cdn-cgi/rum", "cdn-cgi/challenge",
    "clarity.ms", "bing.com", "twitter", "snapchat",
]


def should_capture(url: str) -> bool:
    if any(d in url for d in IGNORE_DOMAINS):
        return False
    return True


def run():
    console.print(Panel.fit(
        "[bold cyan]Capture reseau PSG[/bold cyan]\n"
        "[dim]Enregistre toutes les requetes HTTP reelles[/dim]",
        border_style="cyan",
    ))

    cookies = json.loads(Path(SESSION_FILE).read_text()).get("cookies", [])

    all_requests  = []
    all_responses = []

    with sync_playwright() as p:
        ctx = p.chromium.launch_persistent_context(
            user_data_dir="/tmp/psg_capture",
            headless=False,
            args=["--no-sandbox", "--disable-blink-features=AutomationControlled"],
            ignore_default_args=["--enable-automation"],
            user_agent="Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
        )
        ctx.add_cookies(cookies)
        page = ctx.new_page()

        # Capturer toutes les requetes
        def on_request(req):
            if not should_capture(req.url):
                return
            entry = {
                "method":      req.method,
                "url":         req.url,
                "headers":     dict(req.headers),
                "post_data":   req.post_data or "",
                "resource_type": req.resource_type,
                "timestamp":   time.time(),
            }
            all_requests.append(entry)
            if req.resource_type in ("xhr", "fetch"):
                console.print(f"  [cyan]{req.method:6s}[/cyan] {req.url[:90]}")

        # Capturer toutes les reponses
        def on_response(resp):
            if not should_capture(resp.url):
                return
            if resp.request.resource_type not in ("xhr", "fetch"):
                return
            try:
                body = resp.json()
            except Exception:
                try:
                    body = resp.text()[:500]
                except Exception:
                    body = ""

            entry = {
                "status":       resp.status,
                "url":          resp.url,
                "headers":      dict(resp.headers),
                "body_preview": body if isinstance(body, str) else json.dumps(body)[:300],
                "is_json":      isinstance(body, (dict, list)),
                "body":         body if isinstance(body, (dict, list)) else None,
            }
            all_responses.append(entry)

        page.on("request",  on_request)
        page.on("response", on_response)

        console.print(Panel(
            "[bold yellow]INSTRUCTIONS :[/bold yellow]\n\n"
            "1. Chrome va s'ouvrir sur la page du match PSG vs Lyon\n"
            "2. Clique sur plusieurs zones du plan (les couleurs)\n"
            "3. Clique sur [bold]ACHETER[/bold] pour un lot\n"
            "4. Arrête-toi quand tu arrives sur le panier\n"
            "5. Reviens ici et appuie sur [bold]Entree[/bold]\n\n"
            "Toutes les requetes sont enregistrees automatiquement.",
            border_style="yellow",
        ))

        # Ouvrir la page Ticketplace
        match_url = BASE + "/fr/second/match-foot-masculin-paris-vs-lyon-2"
        page.goto(match_url, wait_until="domcontentloaded", timeout=25_000)
        page.wait_for_timeout(2000)

        # Fermer popup consent
        for sel in ["button:has-text('ACCEPTER ET FERMER')", "#didomi-notice-agree-button"]:
            try:
                b = page.locator(sel).first
                if b.is_visible(timeout=1500):
                    b.click()
                    break
            except Exception:
                pass

        input("\n  Appuie sur Entree quand tu as fini de naviguer... ")
        page.wait_for_timeout(1000)

        # Sauvegarder les cookies mis a jour
        new_cookies = ctx.cookies()
        Path(SESSION_FILE).write_text(json.dumps({
            "cookies": new_cookies,
            "timestamp": time.time(),
        }, indent=2))

        ctx.close()

    # Analyser et sauvegarder
    console.rule("[bold green]Analyse des requetes capturees[/bold green]")

    # Filtrer les requetes XHR/Fetch PSG uniquement
    psg_reqs = [r for r in all_requests
                if r["resource_type"] in ("xhr", "fetch") and "psg.fr" in r["url"]]

    console.print(f"\n  Total requetes : {len(all_requests)}")
    console.print(f"  XHR/Fetch PSG  : {len(psg_reqs)}")

    # Tableau des requetes importantes
    t = Table(title="Requetes XHR/Fetch PSG", border_style="green", show_lines=True)
    t.add_column("Method", style="dim",  width=7)
    t.add_column("URL",    style="cyan")
    t.add_column("POST?",  width=6)
    for r in psg_reqs:
        t.add_row(
            r["method"],
            r["url"][:85],
            "YES" if r["post_data"] else "",
        )
    console.print(t)

    # Trouver les requetes de panier/lot
    cart_related = [r for r in psg_reqs if any(
        k in r["url"].lower() for k in
        ["cart", "lot", "ticket", "basket", "add", "buy", "purchase", "order", "checkout", "second"]
    )]

    if cart_related:
        console.print("\n[bold green]Requetes liees au panier :[/bold green]")
        for r in cart_related:
            console.print(f"  {r['method']:6s} {r['url']}")
            if r["post_data"]:
                console.print(f"    Payload: {r['post_data'][:200]}")

    # Sauvegarder tout
    log = {
        "all_xhr_fetch": psg_reqs,
        "cart_related": cart_related,
        "all_responses": [r for r in all_responses if "psg.fr" in r["url"]],
        "captured_at": time.time(),
    }
    Path(OUTPUT_FILE).write_text(json.dumps(log, indent=2, ensure_ascii=False))
    console.print(f"\n  Sauvegarde : [cyan]{OUTPUT_FILE}[/cyan]")

    if psg_reqs:
        console.print(Panel(
            "[bold green]Capture reussie ![/bold green]\n\n"
            f"[cyan]{OUTPUT_FILE}[/cyan] contient toutes les requetes.\n\n"
            "Envoie ce fichier pour qu'on construise\n"
            "le bot en HTTP pur (curl_cffi).",
            border_style="green",
        ))
    else:
        console.print("[yellow]Aucune requete XHR/PSG capturee.[/yellow]")


if __name__ == "__main__":
    run()
