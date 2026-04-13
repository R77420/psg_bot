#!/usr/bin/env python3
"""
debug_403.py — Diagnostique exactement pourquoi le bot recoit un 403
"""
import json
import sys
from pathlib import Path
from curl_cffi.requests import Session
from rich.console import Console
from rich.table import Table

console = Console()
SESSION_FILE = "session.json"
BASE = "https://billetterie.psg.fr"


def run():
    # 1. Lire session.json
    data = json.loads(Path(SESSION_FILE).read_text())
    all_cookies = data.get("cookies", [])
    console.print(f"[cyan]Total cookies dans session.json : {len(all_cookies)}[/cyan]\n")

    # Afficher les cookies importants
    t = Table(title="Cookies PSG", border_style="blue", show_lines=True)
    t.add_column("Nom",     style="cyan", no_wrap=True)
    t.add_column("Domaine", style="yellow")
    t.add_column("Valeur",  style="dim")
    key_names = ["QueueIT", "PHPSESSID", "cf_clearance", "__cf_bm", "SERVERID", "hapQit"]
    for c in all_cookies:
        if any(k in c.get("name","") for k in key_names):
            t.add_row(c["name"][:45], c.get("domain",""), c.get("value","")[:40])
    console.print(t)

    # 2. Test avec injection manuelle de TOUS les cookies
    console.print("\n[cyan]Test GET billetterie avec tous les cookies...[/cyan]")
    s = Session(impersonate="chrome124")
    s.headers.update({
        "User-Agent":      "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
        "Accept-Language": "fr",
        "Accept":          "text/html,application/xhtml+xml,*/*;q=0.9",
        "sec-ch-ua":       '"Chromium";v="125", "Not.A/Brand";v="24"',
        "sec-ch-ua-mobile": "?0",
        "sec-ch-ua-platform": '"Linux"',
    })

    # Methode A : injecter via cookie jar avec domaine
    injected = 0
    for c in all_cookies:
        name   = c.get("name", "")
        value  = c.get("value", "")
        domain = c.get("domain", "")
        if not name or not value:
            continue
        # Injecter sur les deux domaines possibles
        if "psg.fr" in domain or not domain:
            s.cookies.set(name, value, domain="billetterie.psg.fr")
            s.cookies.set(name, value, domain=".psg.fr")
            injected += 1

    console.print(f"  {injected} cookies injectes")

    # Afficher ce qui va etre envoye
    console.print(f"  Cookies dans la session curl : {len(list(s.cookies.items()))}")

    # Test requete
    url = BASE + "/fr/second/match-foot-masculin-paris-vs-lyon-2/"
    console.print(f"\n  GET {url}")
    r = s.get(url, timeout=15)
    console.print(f"  Status : [{'green' if r.status_code == 200 else 'red'}]{r.status_code}[/]")
    console.print(f"  URL finale : {str(r.url)[:80]}")
    console.print(f"  Content-Type : {r.headers.get('content-type','')}")

    if r.status_code == 200:
        console.print("[bold green]✅ Acces OK — le bot peut fonctionner ![/bold green]")
        # Verifier qu'on a bien du HTML de la billetterie
        if "second" in r.text or "billet" in r.text.lower():
            console.print("  HTML contient bien la page Ticketplace")
        # Chercher le _token
        import re
        token = re.search(r'name=["\']_token["\'][^>]+value=["\']([^"\']+)["\']', r.text)
        show  = re.search(r'data-show=["\']([a-z0-9]+)["\']', r.text)
        console.print(f"  _token : {'TROUVE' if token else 'ABSENT'}")
        console.print(f"  show   : {'TROUVE ('+show.group(1)+')' if show else 'ABSENT'}")

    elif r.status_code == 403:
        console.print("[bold red]❌ 403 — Cloudflare/QueueIT bloque encore[/bold red]")
        console.print("\n  Cookies envoyes dans la requete :")
        # Voir les cookies effectivement envoyes
        for k, v in s.cookies.items():
            console.print(f"    {k} = {v[:40]}")

        console.print("\n[yellow]Solution : utilise un proxy residentiels FR.[/yellow]")
        console.print("  Les cookies QueueIT sont lies a l'IP de Chrome.")
        console.print("  Avec curl_cffi sur une IP differente = 403.")
        console.print("\n  Option 1 : proxy gratuit temporaire pour tester")
        console.print("  Option 2 : reste sur Playwright pour l'achat final")

    # 3. Test Methode B — cookie header direct (string)
    console.print("\n[cyan]Methode B : Cookie header en string brut...[/cyan]")
    s2 = Session(impersonate="chrome124")
    s2.headers.update({
        "User-Agent":      "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
        "Accept-Language": "fr",
        "sec-ch-ua":       '"Chromium";v="125", "Not.A/Brand";v="24"',
        "sec-ch-ua-mobile": "?0",
        "sec-ch-ua-platform": '"Linux"',
    })

    # Construire le header Cookie comme une string
    cookie_parts = []
    for c in all_cookies:
        name  = c.get("name", "")
        value = c.get("value", "")
        domain = c.get("domain", "")
        if name and value and "psg.fr" in domain:
            cookie_parts.append(f"{name}={value}")

    if cookie_parts:
        s2.headers["Cookie"] = "; ".join(cookie_parts)
        console.print(f"  Cookie header: {s2.headers['Cookie'][:100]}...")

    r2 = s2.get(url, timeout=15)
    console.print(f"  Status methode B : [{'green' if r2.status_code == 200 else 'red'}]{r2.status_code}[/]")

    if r2.status_code == 200:
        console.print("[bold green]✅ Methode B fonctionne ![/bold green]")
        console.print("  On va utiliser le Cookie header direct dans le bot.")
    else:
        console.print("[yellow]Les deux methodes retournent 403.[/yellow]")
        console.print("L'IP est bloquee — un proxy est necessaire.")


if __name__ == "__main__":
    run()
