#!/usr/bin/env python3
"""
test_cookie_inject.py — Verifie que le bot utilise bien la Methode B
"""
import json
from pathlib import Path
from curl_cffi.requests import Session
from rich.console import Console

console = Console()
SESSION_FILE = "session.json"
BASE = "https://billetterie.psg.fr"

def run():
    cookies = json.loads(Path(SESSION_FILE).read_text()).get("cookies", [])

    s = Session(impersonate="chrome124")
    s.headers.update({
        "User-Agent":         "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
        "Accept-Language":    "fr",
        "Accept":             "text/html,application/xhtml+xml,*/*;q=0.9",
        "sec-ch-ua":          '"Chromium";v="125", "Not.A/Brand";v="24"',
        "sec-ch-ua-mobile":   "?0",
        "sec-ch-ua-platform": '"Linux"',
    })

    # Methode B exacte — Cookie header brut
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
    s.headers["Cookie"] = "; ".join(all_parts)
    console.print(f"  Cookie header (debut): {s.headers['Cookie'][:80]}...")

    # Test sur la page du match
    url = BASE + "/fr/second/match-foot-masculin-paris-vs-liverpool-1/"
    console.print(f"\n  GET {url}")
    r = s.get(url, timeout=15)
    console.print(f"  Status : {r.status_code}")
    console.print(f"  URL    : {str(r.url)[:80]}")

    if r.status_code == 200 and "waitingroom" not in str(r.url):
        console.print("[green]✅ Succes — le bot peut acceder a la page[/green]")
        # Chercher _token et show
        import re
        token = re.search(r'name=["\']_token["\'][^>]+value=["\']([^"\']+)["\']', r.text)
        show  = re.search(r'data-show=["\']([a-z0-9]+)["\']', r.text)
        zones_count = len(re.findall(r'data-(?:zone-id|zone)=["\']([a-z0-9]+)["\']', r.text))
        console.print(f"  _token : {'TROUVE' if token else 'ABSENT'}")
        console.print(f"  show   : {show.group(1) if show else 'ABSENT'}")
        console.print(f"  zones  : {zones_count} trouvees")
        if token:
            console.print(f"\n[bold green]Bot pret a fonctionner ![/bold green]")
        else:
            console.print("[yellow]Page chargee mais _token absent — page differente ?[/yellow]")
            console.print(f"  HTML debut: {r.text[:300]}")
    elif "waitingroom" in str(r.url):
        console.print("[red]Queue-it actif — relance get_session.py[/red]")
    else:
        console.print(f"[red]403 — {r.text[:200]}[/red]")

if __name__ == "__main__":
    run()
