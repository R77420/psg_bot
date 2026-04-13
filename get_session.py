#!/usr/bin/env python3
"""
get_session.py v2 — Genere session.json via proxy ByteProxies
Le cookie QueueIT sera valide pour l'IP du proxy, pas celle de Chrome.

Usage : python3 get_session.py
"""
import json
import time
import getpass
from pathlib import Path
from playwright.sync_api import sync_playwright, TimeoutError as PWTimeout
from rich.console import Console
from rich.panel import Panel

console = Console()
TICKET_BASE  = "https://billetterie.psg.fr"
SSO_BASE     = "https://myaccount.psg.fr"
SESSION_FILE = "session.json"
PROFILE_DIR  = "/tmp/psg_profile_proxy"


def get_first_proxy():
    """Charge le premier proxy ByteProxies."""
    for fname in ["proxie_byte.txt", "proxies_byte.txt"]:
        if Path(fname).exists():
            line = Path(fname).read_text().strip().splitlines()[0]
            p = line.strip().split(":")
            if len(p) >= 4:
                return f"http://{p[2]}:{p[3]}@{p[0]}:{p[1]}"
    return None


def close_consent(page):
    for sel in ["button:has-text('ACCEPTER ET FERMER')", "#didomi-notice-agree-button",
                "button:has-text('ACCEPTER')"]:
        try:
            b = page.locator(sel).first
            if b.is_visible(timeout=1000):
                b.click()
                page.wait_for_timeout(400)
                return
        except Exception:
            pass


def wait_queue(page, timeout_s=35):
    deadline = time.time() + timeout_s
    while time.time() < deadline:
        if "waitingroom" not in page.url:
            return True
        page.wait_for_timeout(1200)
    return False


def run(email, password):
    proxy_url = get_first_proxy()

    console.print(Panel.fit(
        f"[bold cyan]🎭 Get Session[/bold cyan]\n"
        f"[dim]Proxy : {proxy_url.split('@')[1] if proxy_url else 'aucun'}[/dim]",
        border_style="cyan",
    ))

    with sync_playwright() as p:
        launch_kwargs = dict(
            user_data_dir=PROFILE_DIR,
            headless=False,
            args=["--no-sandbox", "--disable-blink-features=AutomationControlled",
                  "--ignore-certificate-errors"],
            ignore_default_args=["--enable-automation"],
            user_agent="Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
            locale="fr-FR",
        )
        if proxy_url:
            launch_kwargs["proxy"] = {
                "server": proxy_url,
                "bypass": ""
            }

        ctx = p.chromium.launch_persistent_context(**launch_kwargs)
        page = ctx.new_page()

        # 1. Billetterie
        console.print("[cyan]1/4[/cyan] Billetterie...", end=" ")
        page.goto(TICKET_BASE + "/fr/", wait_until="domcontentloaded", timeout=30_000)
        page.wait_for_timeout(2000)
        close_consent(page)
        if "waitingroom" in page.url:
            console.print("[yellow]Queue-it...[/yellow]", end=" ")
            wait_queue(page, 40)
        close_consent(page)
        console.print(f"[green]✓[/green]")

        # 2. SSO
        console.print("[cyan]2/4[/cyan] SSO...", end=" ")
        page.goto(SSO_BASE + "/fr/lookup", wait_until="domcontentloaded", timeout=15_000)
        page.wait_for_timeout(1200)
        close_consent(page)
        console.print("[green]✓[/green]")

        # 3. Email
        console.print(f"[cyan]3/4[/cyan] Email...", end=" ")
        try:
            inp = page.locator('input[name="email_lookup[email]"]')
            inp.wait_for(timeout=8_000)
            inp.fill(email)
            page.keyboard.press("Enter")
            page.wait_for_url(f"{SSO_BASE}/fr/login**", timeout=8_000)
            console.print("[green]✓[/green]")
        except PWTimeout:
            console.print(f"[yellow]{page.url[:50]}[/yellow]")

        page.wait_for_timeout(800)
        close_consent(page)

        # 4. Password
        console.print("[cyan]4/4[/cyan] Mot de passe...", end=" ")
        try:
            pwd = page.locator('input[type="password"]').first
            pwd.wait_for(timeout=8_000)
            pwd.fill(password)
            page.locator('button[type="submit"]').first.click()
            page.wait_for_timeout(2500)
            console.print(f"[green]✓[/green] → {page.url[:60]}")
        except PWTimeout:
            console.print(f"[red]✗ {page.url}[/red]")
            ctx.close()
            return

        # Retour billetterie
        console.print("[dim]Retour billetterie...[/dim]")
        page.goto(TICKET_BASE + "/fr/", wait_until="domcontentloaded", timeout=30_000)
        page.wait_for_timeout(2000)
        close_consent(page)
        if "waitingroom" in page.url:
            console.print("[yellow]Queue-it...[/yellow]", end=" ")
            wait_queue(page, 30)
        page.wait_for_timeout(2000)

        console.print(Panel(
            "[bold yellow]Navigation libre[/bold yellow]\n\n"
            "Clique sur quelques matchs pour charger les cookies.\n"
            "Appuie [bold]Entrée[/bold] quand prêt.",
            border_style="yellow",
        ))
        input("  ⏳ Entrée... ")

        cookies = ctx.cookies()
        Path(SESSION_FILE).write_text(json.dumps({
            "cookies": cookies,
            "timestamp": time.time(),
            "proxy": proxy_url,
        }, indent=2))
        console.print(f"  💾 [cyan]{SESSION_FILE}[/cyan] ({len(cookies)} cookies)")
        ctx.close()

    console.print(Panel(
        "[bold green]✅ Session prête ![/bold green]\n"
        "Lance : [cyan]node bot.js tasks.csv[/cyan]",
        border_style="green",
    ))


if __name__ == "__main__":
    email    = input("Email PSG    : ").strip()
    password = getpass.getpass("Mot de passe : ")
    run(email, password)
