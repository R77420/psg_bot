#!/usr/bin/env python3
"""
test_proxy3.py — Test proxy directement sur PSG (pas httpbin)
"""
import subprocess
from pathlib import Path
from rich.console import Console

console = Console()

# Charger le proxy le plus recent
proxy_files = sorted(Path(".").glob("proxies*.txt"), key=lambda f: f.stat().st_mtime, reverse=True)
lines = proxy_files[0].read_text().strip().splitlines()
p = lines[0].strip().split(":")
proxy_http   = f"http://{p[2]}:{p[3]}@{p[0]}:{p[1]}"
proxy_socks5 = f"socks5://{p[2]}:{p[3]}@{p[0]}:{p[1]}"

console.print(f"Proxy : [cyan]{p[0]}:{p[1]}[/cyan]")
console.print(f"User  : [cyan]{p[2][:30]}...[/cyan]\n")

def test(label, cmd):
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=15)
    out = (r.stdout + r.stderr)
    # Extraire le code HTTP
    import re
    codes = re.findall(r'HTTP/\S+ (\d+)', out)
    code = codes[-1] if codes else "000"
    # Extraire IP retournee
    ip = re.search(r'"origin"\s*:\s*"([^"]+)"', out)
    ip_str = ip.group(1) if ip else ""
    color = "green" if code in ("200","301","302","403") else "red"
    console.print(f"  {label:45s} [{color}]{code}[/] {ip_str}")
    return code

# Tests sur differents sites
console.print("[bold]Sites de test[/bold]")
test("HTTP  → google.com",         ["curl","-x",proxy_http, "--max-time","8","-sI","http://google.com"])
test("HTTPS → google.com",         ["curl","-x",proxy_http, "--max-time","8","-sI","https://google.com"])
test("HTTP  → ipinfo.io/json",     ["curl","-x",proxy_http, "--max-time","8","-s","http://ipinfo.io/json"])
test("HTTPS → ipinfo.io/json",     ["curl","-x",proxy_http, "--max-time","8","-s","https://ipinfo.io/json"])

console.print("\n[bold]Sites PSG[/bold]")
test("HTTPS → billetterie.psg.fr", ["curl","-x",proxy_http, "--max-time","8","-sI","https://billetterie.psg.fr/fr/"])
test("HTTPS → myaccount.psg.fr",   ["curl","-x",proxy_http, "--max-time","8","-sI","https://myaccount.psg.fr/fr/"])

console.print("\n[bold]Test SOCKS5[/bold]")
test("SOCKS5 → google.com",        ["curl","-x",proxy_socks5,"--max-time","8","-sI","https://google.com"])
test("SOCKS5 → billetterie.psg.fr",["curl","-x",proxy_socks5,"--max-time","8","-sI","https://billetterie.psg.fr/fr/"])

# Voir le message d'erreur Squid complet
console.print("\n[bold]Message erreur Squid complet[/bold]")
r = subprocess.run(
    ["curl","-x",proxy_http,"--max-time","8","-s","http://google.com"],
    capture_output=True, text=True
)
if "ERR_" in r.stdout or "ERR_" in r.stderr:
    import re
    err = re.search(r'ERR_\w+', r.stdout + r.stderr)
    console.print(f"  Squid error : [red]{err.group(0) if err else 'inconnue'}[/red]")
    # Afficher le titre de la page d'erreur
    title = re.search(r'<title>([^<]+)</title>', r.stdout)
    if title:
        console.print(f"  Page titre : {title.group(1)}")
else:
    console.print(f"  Reponse : {(r.stdout+r.stderr)[:200]}")
