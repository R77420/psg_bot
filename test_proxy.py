#!/usr/bin/env python3
"""
test_proxy.py — Teste la connexion via proxy Carbon AIO
"""
import subprocess
from pathlib import Path
from rich.console import Console

console = Console()

def convert(line):
    p = line.strip().split(":")
    return {"host": p[0], "port": p[1], "user": p[2], "password": p[3]}

# Charger le premier proxy
lines = Path("proxies_carbon_1775939758922.txt").read_text().strip().splitlines()
proxy = convert(lines[0])

console.print(f"[bold]Proxy test[/bold]")
console.print(f"  Host : {proxy['host']}:{proxy['port']}")
console.print(f"  User : {proxy['user'][:30]}...")

url = "https://billetterie.psg.fr/fr/second/match-foot-masculin-paris-vs-lyon-2/"

# Test 1 : HTTP proxy (CONNECT)
console.print("\n[cyan]Test 1 : HTTP proxy[/cyan]")
proxy_url_http = f"http://{proxy['user']}:{proxy['password']}@{proxy['host']}:{proxy['port']}"
result = subprocess.run([
    "curl", "-x", proxy_url_http, "-I", "--max-time", "10",
    "--silent", "--write-out", "%{http_code} %{url_effective}",
    url
], capture_output=True, text=True)
console.print(f"  HTTP : {result.stdout.strip() or result.stderr.strip()[:100]}")

# Test 2 : SOCKS5 proxy
console.print("\n[cyan]Test 2 : SOCKS5 proxy[/cyan]")
proxy_url_socks = f"socks5://{proxy['user']}:{proxy['password']}@{proxy['host']}:{proxy['port']}"
result2 = subprocess.run([
    "curl", "-x", proxy_url_socks, "-I", "--max-time", "10",
    "--silent", "--write-out", "%{http_code} %{url_effective}",
    url
], capture_output=True, text=True)
console.print(f"  SOCKS5 : {result2.stdout.strip() or result2.stderr.strip()[:100]}")

# Test 3 : HTTP proxy sans CONNECT (--proxytunnel off)
console.print("\n[cyan]Test 3 : HTTP proxy direct (no tunnel)[/cyan]")
result3 = subprocess.run([
    "curl", "-x", proxy_url_http, "--no-proxy-tunnel",
    "-I", "--max-time", "10",
    "--silent", "--write-out", "%{http_code} %{url_effective}",
    url
], capture_output=True, text=True)
console.print(f"  No-tunnel : {result3.stdout.strip() or result3.stderr.strip()[:100]}")

# Test 4 : curl_cffi avec socks5
console.print("\n[cyan]Test 4 : curl_cffi SOCKS5[/cyan]")
try:
    from curl_cffi.requests import Session
    s = Session(impersonate="chrome124")
    s.proxies = {"http": proxy_url_socks, "https": proxy_url_socks}
    s.headers["Cookie"] = "test=1"
    r = s.get(url, timeout=10)
    console.print(f"  SOCKS5 curl_cffi : {r.status_code} → {str(r.url)[:60]}")
except Exception as e:
    console.print(f"  SOCKS5 curl_cffi : [red]{e}[/red]")

# Test 5 : curl_cffi HTTP proxy
console.print("\n[cyan]Test 5 : curl_cffi HTTP proxy[/cyan]")
try:
    from curl_cffi.requests import Session
    s2 = Session(impersonate="chrome124")
    s2.proxies = {"http": proxy_url_http, "https": proxy_url_http}
    s2.headers["Cookie"] = "test=1"
    r2 = s2.get(url, timeout=10)
    console.print(f"  HTTP curl_cffi : {r2.status_code} → {str(r2.url)[:60]}")
except Exception as e:
    console.print(f"  HTTP curl_cffi : [red]{e}[/red]")

console.print("\n[bold]Resultat :[/bold]")
console.print("  Le test qui retourne 200 ou 403 (pas d'erreur curl) = bon format a utiliser")
