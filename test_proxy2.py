#!/usr/bin/env python3
"""
test_proxy2.py — Diagnostic complet proxy Carbon AIO
"""
import subprocess
from pathlib import Path
from rich.console import Console

console = Console()

def convert(line):
    p = line.strip().split(":")
    return {"host": p[0], "port": p[1], "user": p[2], "password": p[3]}

lines = Path("proxies_carbon_1775939758922.txt").read_text().strip().splitlines()
proxy = convert(lines[0])
proxy_http = f"http://{proxy['user']}:{proxy['password']}@{proxy['host']}:{proxy['port']}"

def curl_test(label, args):
    result = subprocess.run(
        ["curl"] + args + ["--max-time", "10", "--silent",
         "-w", "\nHTTP_CODE:%{http_code}"],
        capture_output=True, text=True
    )
    out = result.stdout + result.stderr
    code_line = [l for l in out.splitlines() if "HTTP_CODE" in l]
    code = code_line[0].replace("HTTP_CODE:", "") if code_line else "ERR"
    error_line = [l for l in out.splitlines() if "curl:" in l.lower() or "error" in l.lower() or "denied" in l.lower()]
    error = error_line[0][:80] if error_line else ""
    console.print(f"  {label:35s} → [{'green' if code == '200' else 'yellow' if code in ('301','302','403') else 'red'}]{code}[/] {error}")
    return code

console.print("[bold]1. Test proxy sur sites neutres[/bold]")
curl_test("http://httpbin.org/ip",      ["-x", proxy_http, "http://httpbin.org/ip"])
curl_test("https://httpbin.org/ip",     ["-x", proxy_http, "https://httpbin.org/ip"])
curl_test("https://ifconfig.me",        ["-x", proxy_http, "https://ifconfig.me"])

console.print("\n[bold]2. Test proxy sur PSG[/bold]")
curl_test("billetterie.psg.fr",         ["-x", proxy_http, "https://billetterie.psg.fr/fr/"])
curl_test("myaccount.psg.fr",           ["-x", proxy_http, "https://myaccount.psg.fr/fr/lookup"])

console.print("\n[bold]3. Test sans auth (proxy ouvert ?)[/bold]")
proxy_noauth = f"http://{proxy['host']}:{proxy['port']}"
curl_test("Sans auth",                   ["-x", proxy_noauth, "https://httpbin.org/ip"])

console.print("\n[bold]4. Test autres ports Carbon AIO connus[/bold]")
for port in ["62345", "62346", "62347", "62348", "62349", "62350", "62400", "8080", "3128"]:
    p2 = f"http://{proxy['user']}:{proxy['password']}@{proxy['host']}:{port}"
    curl_test(f"Port {port}", ["-x", p2, "--max-time", "5", "https://httpbin.org/ip"])

console.print("\n[bold]5. Verifier l'IP du proxy[/bold]")
result = subprocess.run(
    ["curl", "-x", proxy_http, "--max-time", "10", "--silent", "https://httpbin.org/ip"],
    capture_output=True, text=True
)
console.print(f"  IP via proxy : {result.stdout.strip() or result.stderr[:80]}")

console.print("\n[yellow]Si tous les tests echouent :[/yellow]")
console.print("  → Verifie sur carbon-aio.com que ton abonnement est actif")
console.print("  → Regarde si l'IP de ta machine est whitelistee")
console.print("  → Essaie le port SOCKS5 depuis le dashboard Carbon")
