#!/usr/bin/env python3
"""
generate_tasks.py
Genere tasks.csv depuis le dernier fichier proxies Carbon AIO.
Regenere a chaque fois pour avoir des sessions fraiches.

Usage : python3 generate_tasks.py
"""
import json
from pathlib import Path
from rich.console import Console
from rich.panel import Panel

console = Console()

EMAIL    = "tidjane_cissokho.01@outlook.com"
PASSWORD = "Boozer77."

MATCHES = {
    "1": ("paris-vs-lyon-2",      "PSG vs Lyon   — 19 Avr"),
    "2": ("paris-vs-nantes-2",    "PSG vs Nantes — 22 Avr"),
    "3": ("paris-vs-lorient",     "PSG vs Lorient — 02 Mai"),
    "4": ("paris-vs-liverpool-1", "PSG vs Liverpool — 14 Avr (UCL)"),
}


def convert_proxy(line: str) -> str:
    """host:port:user:pass → http://user:pass@host:port"""
    p = line.strip().split(":")
    if len(p) < 4:
        return ""
    return f"http://{p[2]}:{p[3]}@{p[0]}:{p[1]}"


def find_latest_proxy_file() -> Path:
    """Trouve le fichier proxies le plus recent."""
    candidates = sorted(
        list(Path(".").glob("proxie*.txt")) + list(Path(".").glob("proxy*.txt")),
        key=lambda f: f.stat().st_mtime,
        reverse=True,
    )
    return candidates[0] if candidates else None


def main():
    console.print(Panel.fit("[bold cyan]Generate Tasks CSV[/bold cyan]", border_style="cyan"))

    # Trouver le fichier proxies
    proxy_file = find_latest_proxy_file()
    if not proxy_file:
        console.print("[red]Aucun fichier proxies*.txt trouve.[/red]")
        console.print("Telecharge le depuis le dashboard Carbon AIO et place-le ici.")
        return

    console.print(f"  Fichier proxies : [cyan]{proxy_file.name}[/cyan]")

    # Charger et convertir
    raw_lines = [l for l in proxy_file.read_text().strip().splitlines() if l.strip()]
    proxies = [convert_proxy(l) for l in raw_lines]
    proxies = [p for p in proxies if p]
    console.print(f"  Proxies charges : [green]{len(proxies)}[/green]")

    # Tester le premier proxy rapidement
    import subprocess
    console.print("\n  Test du premier proxy...", end=" ")
    p0 = proxies[0]
    result = subprocess.run(
        ["curl", "-x", p0, "--max-time", "8", "--silent",
         "-w", "%{http_code}", "-o", "/dev/null", "http://httpbin.org/ip"],
        capture_output=True, text=True
    )
    code = result.stdout.strip()
    if code == "200":
        console.print(f"[green]✓ OK ({code})[/green]")
    else:
        console.print(f"[red]✗ ({code or 'timeout'}) — proxies peut-etre expires[/red]")
        console.print("[yellow]  Regenere les proxies depuis le dashboard Carbon AIO[/yellow]")
        if input("  Continuer quand meme ? [o/n] ").lower() != "o":
            return

    # Choisir le match
    console.print("\n[bold cyan]Matchs disponibles :[/bold cyan]")
    for k, (slug, label) in MATCHES.items():
        console.print(f"  [cyan]{k}[/cyan]. {label}  [dim]({slug})[/dim]")
    console.print("  [cyan]M[/cyan]. Entrer manuellement")

    choice = input("\nChoix match : ").strip()
    if choice in MATCHES:
        slug, label = MATCHES[choice]
        console.print(f"  → [green]{label}[/green]")
    else:
        slug = input("Slug : ").strip()

    cat   = input("Categorie (CAT15/vide=any) : ").strip()
    max_p = input("Prix max euros (0=sans limite) : ").strip() or "0"
    nb    = int(input(f"Nb taches (1-{len(proxies)}) : ").strip() or "5")
    nb    = min(nb, len(proxies))

    # Generer le CSV
    lines = ["email,password,match_slug,category,max_price,quantity,proxy"]
    for i in range(nb):
        lines.append(f"{EMAIL},{PASSWORD},{slug},{cat},{max_p},1,{proxies[i]}")

    out = Path("tasks.csv")
    out.write_text("\n".join(lines))

    console.print(Panel(
        f"[bold green]✅ {nb} taches generees[/bold green]\n\n"
        f"Match  : [cyan]{slug}[/cyan]\n"
        f"Cat    : {cat or 'any'}\n"
        f"Max    : {max_p}€\n"
        f"Proxy  : {proxies[0].split('@')[1][:40]}\n\n"
        f"Lance  : [bold]python3 bot.py tasks.csv[/bold]",
        border_style="green",
    ))


if __name__ == "__main__":
    main()
