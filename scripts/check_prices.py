"""Verifica os preços dos produtos em products.json, guarda o histórico
em docs/data/history.json e manda alertas (iPhone, Mac e e-mail via ntfy).

Variáveis de ambiente (configuradas como "Secrets" no GitHub):
  NTFY_TOPIC  nome do canal no ntfy (obrigatório para receber alertas)
  ALERT_EMAIL         e-mail que recebe cópia dos alertas (opcional)
  GMAIL_USER          conta Gmail que envia os e-mails (opcional)
  GMAIL_APP_PASSWORD  "senha de app" dessa conta Gmail (opcional)
"""

import json
import os
import re
import smtplib
import sys
import time
from datetime import datetime, timezone
from email.message import EmailMessage
from pathlib import Path
from typing import Any, Optional

import requests
from bs4 import BeautifulSoup

ROOT = Path(__file__).resolve().parent.parent
PRODUCTS_FILE = ROOT / "products.json"
HISTORY_FILE = ROOT / "docs" / "data" / "history.json"
MAX_POINTS = 3000

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/131.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "pt-BR,pt;q=0.9,en;q=0.8",
}


# ---------------------------------------------------------------- preço

def parse_price(value: Any) -> Optional[float]:
    """Converte '1.299,90', 'R$ 1299', '1299.90' ou 1299.9 em float."""
    if value is None:
        return None
    if isinstance(value, (int, float)):
        return float(value) if value > 0 else None
    text = re.sub(r"[^\d.,]", "", str(value))
    if not text:
        return None
    if "," in text and "." in text:
        # o separador que aparece por último é o decimal
        if text.rfind(",") > text.rfind("."):
            text = text.replace(".", "").replace(",", ".")
        else:
            text = text.replace(",", "")
    elif "," in text:
        text = text.replace(".", "").replace(",", ".")
    elif text.count(".") > 1 or re.search(r"\.\d{3}$", text):
        text = text.replace(".", "")  # 1.299 = mil duzentos e noventa e nove
    try:
        price = float(text)
    except ValueError:
        return None
    return price if price > 0 else None


def _walk_jsonld(node: Any):
    if isinstance(node, list):
        for item in node:
            yield from _walk_jsonld(item)
    elif isinstance(node, dict):
        yield node
        for key in ("@graph", "offers", "mainEntity", "itemOffered"):
            if key in node:
                yield from _walk_jsonld(node[key])


def price_from_jsonld(soup: BeautifulSoup) -> Optional[float]:
    for tag in soup.find_all("script", type="application/ld+json"):
        try:
            data = json.loads(tag.string or "")
        except (json.JSONDecodeError, TypeError):
            continue
        for node in _walk_jsonld(data):
            kind = node.get("@type")
            kinds = kind if isinstance(kind, list) else [kind]
            if not any(k in ("Offer", "AggregateOffer") for k in kinds):
                continue
            for key in ("price", "lowPrice"):
                price = parse_price(node.get(key))
                if price:
                    return price
            spec = node.get("priceSpecification")
            if isinstance(spec, dict):
                price = parse_price(spec.get("price"))
                if price:
                    return price
    return None


def price_from_meta(soup: BeautifulSoup) -> Optional[float]:
    for attr, name in (
        ("property", "product:price:amount"),
        ("property", "og:price:amount"),
        ("itemprop", "price"),
        ("name", "twitter:data1"),
    ):
        tag = soup.find(attrs={attr: name})
        if tag:
            price = parse_price(tag.get("content") or tag.get_text())
            if price:
                return price
    return None


def extract_price(html: str, selector: Optional[str] = None) -> Optional[float]:
    soup = BeautifulSoup(html, "html.parser")
    if selector:  # seletor CSS manual tem prioridade
        tag = soup.select_one(selector)
        if tag:
            return parse_price(tag.get("content") or tag.get_text(" ", strip=True))
        return None
    return price_from_jsonld(soup) or price_from_meta(soup)


# Seletores conhecidos, usados quando a página não traz o preço em JSON-LD
KNOWN_SELECTORS = {
    "mercadolivre.com.br": "meta[itemprop=price], .ui-pdp-price__second-line .andes-money-amount",
    "amazon.com.br": "#corePrice_feature_div .a-offscreen, #apex_desktop .a-offscreen, .a-price .a-offscreen",
    "magazineluiza.com.br": "[data-testid=price-value]",
}


def site_selector(url: str) -> Optional[str]:
    for domain, sel in KNOWN_SELECTORS.items():
        if domain in url:
            return sel
    return None


# ------------------------------------------------- Mercado Livre (API oficial)

ML_API = "https://api.mercadolibre.com"
_ml_token: Optional[str] = None
FOUND_NAMES: dict = {}  # nome oficial descoberto pela API, por link


def ml_token() -> str:
    global _ml_token
    if _ml_token:
        return _ml_token
    cid = os.environ.get("ML_CLIENT_ID", "").strip()
    secret = os.environ.get("ML_CLIENT_SECRET", "").strip()
    if not (cid and secret):
        raise ValueError("Mercado Livre bloqueia robôs: configure ML_CLIENT_ID e ML_CLIENT_SECRET.")
    r = requests.post(
        f"{ML_API}/oauth/token",
        data={"grant_type": "client_credentials", "client_id": cid, "client_secret": secret},
        headers={"Accept": "application/json"},
        timeout=30,
    )
    if not r.ok:
        raise ValueError(f"Mercado Livre recusou as chaves ({r.status_code}): {r.text[:150]}")
    _ml_token = r.json()["access_token"]
    return _ml_token


def ml_get(path: str) -> Any:
    r = requests.get(
        f"{ML_API}{path}",
        headers={"Authorization": f"Bearer {ml_token()}", "Accept": "application/json"},
        timeout=30,
    )
    if not r.ok:
        raise ValueError(f"API do Mercado Livre respondeu {r.status_code} em {path}: {r.text[:150]}")
    return r.json()


def ml_price(url: str) -> float:
    """Aceita link de catálogo (/p/MLB123) ou de anúncio (MLB-123456-...)."""
    m = re.search(r"/p/(MLB\d+)", url, re.I)
    if m:  # página de catálogo: menor preço entre os vendedores
        pid = m.group(1).upper()
        data = ml_get(f"/products/{pid}")
        if data.get("name"):
            FOUND_NAMES[url] = data["name"]
        winner = (data.get("buy_box_winner") or {}).get("price")
        prices = [winner] if winner else []
        try:
            items = ml_get(f"/products/{pid}/items").get("results", [])
            prices += [i.get("price") for i in items if i.get("price")]
        except ValueError:
            pass
        if not prices:
            raise ValueError("Produto do catálogo sem ofertas ativas no momento.")
        return float(min(prices))
    m = re.search(r"MLB-?(\d+)", url, re.I)
    if not m:
        raise ValueError("Não achei o código MLB no link do Mercado Livre.")
    data = ml_get(f"/items/MLB{m.group(1)}")
    if data.get("title"):
        FOUND_NAMES[url] = data["title"]
    if data.get("status") not in (None, "active"):
        raise ValueError(f"Anúncio {data.get('status')} no Mercado Livre.")
    return float(data["price"])


def fetch_price(product: dict) -> float:
    url = product["url"]
    if re.search(r"mercadoli[vb]re\.com", url):
        return ml_price(url)
    selector = product.get("selector")
    price = None
    try:
        resp = requests.get(url, headers=HEADERS, timeout=30)
        if resp.ok:
            price = extract_price(resp.text, selector)
            if price is None and not selector and site_selector(url):
                price = extract_price(resp.text, site_selector(url))
    except requests.RequestException as exc:
        raise ValueError(f"Não consegui abrir a página: {exc}") from exc
    if not resp.ok:
        raise ValueError(f"O site respondeu com erro {resp.status_code} (pode estar bloqueando robôs).")

    if price is None:
        raise ValueError(
            "Preço não encontrado (o site pode ter bloqueado o robô, "
            "ou é preciso informar um 'selector')."
        )
    return price


# ------------------------------------------------------------- alertas

def brl(value: float) -> str:
    s = f"{value:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
    return f"R$ {s}"


def send_email(title: str, message: str, url: str) -> bool:
    to = os.environ.get("ALERT_EMAIL", "").strip()
    user = os.environ.get("GMAIL_USER", "").strip()
    pwd = os.environ.get("GMAIL_APP_PASSWORD", "").replace(" ", "").strip()
    if not (to and user and pwd):
        return False
    msg = EmailMessage()
    msg["Subject"] = title
    msg["From"] = f"Monitor de preços <{user}>"
    msg["To"] = to
    msg.set_content(f"{message}\n\nVer produto: {url}")
    try:
        with smtplib.SMTP_SSL("smtp.gmail.com", 465, timeout=30) as smtp:
            smtp.login(user, pwd)
            smtp.send_message(msg)
        print("  e-mail enviado")
        return True
    except (smtplib.SMTPException, OSError) as exc:
        print(f"  falha ao enviar e-mail: {exc}")
        return False


def notify(title: str, message: str, url: str) -> bool:
    emailed = send_email(title, message, url)
    return push(title, message, url) or emailed


def push(title: str, message: str, url: str) -> bool:
    topic = os.environ.get("NTFY_TOPIC", "").strip()
    if not topic:
        print("  (sem NTFY_TOPIC configurado: alerta não enviado)")
        return False
    payload = {
        "topic": topic,
        "title": title,
        "message": message,
        "click": url,
        "tags": ["moneybag"],
        "priority": 4,
    }
    server = os.environ.get("NTFY_SERVER", "https://ntfy.sh").rstrip("/")
    try:
        r = requests.post(server, data=json.dumps(payload).encode("utf-8"), timeout=20)
        r.raise_for_status()
        print("  alerta enviado")
        return True
    except requests.RequestException as exc:
        print(f"  falha ao enviar alerta: {exc}")
        return False


# ---------------------------------------------------------------- main

def main() -> int:
    products = json.loads(PRODUCTS_FILE.read_text(encoding="utf-8"))
    history = {}
    if HISTORY_FILE.exists():
        history = json.loads(HISTORY_FILE.read_text(encoding="utf-8"))

    now = datetime.now(timezone.utc).replace(microsecond=0).isoformat()
    active_ids = set()

    for product in products:
        pid = product["id"]
        active_ids.add(pid)
        entry = history.setdefault(pid, {"history": []})
        entry.update(
            name=product.get("name") or entry.get("name") or pid,
            url=product["url"],
            target_price=product.get("target_price"),
            last_checked=now,
        )
        print(f"> {entry['name']}")
        try:
            price = fetch_price(product)
        except Exception as exc:  # noqa: BLE001
            entry["last_error"] = str(exc)[:300]
            print(f"  erro: {exc}")
            continue

        entry["last_error"] = None
        if not product.get("name") and FOUND_NAMES.get(product["url"]):
            entry["name"] = FOUND_NAMES[product["url"]]
        name = entry["name"]
        previous = entry["history"][-1]["price"] if entry["history"] else None
        entry["history"].append({"t": now, "price": price})
        entry["history"] = entry["history"][-MAX_POINTS:]
        print(f"  preço: {brl(price)}")

        target = product.get("target_price")
        last_alert = entry.get("last_alert_price")
        if not target:
            # sem preço-alvo: avisa toda vez que o preço cair
            if previous is not None and price < previous:
                pct = (previous - price) / previous * 100
                notify(
                    f"Baixou: {name}",
                    f"De {brl(previous)} para {brl(price)} (-{pct:.0f}%)",
                    product["url"],
                )
        elif price <= target:
            # avisa ao atingir o alvo e de novo se cair ainda mais
            if last_alert is None or price < last_alert:
                sent = notify(
                    f"Baixou: {name}",
                    f"Agora {brl(price)} (alvo {brl(target)})"
                    + (f", antes {brl(previous)}" if previous else ""),
                    product["url"],
                )
                if sent:
                    entry["last_alert_price"] = price
        elif last_alert is not None:
            entry["last_alert_price"] = None  # voltou a subir: rearma o alerta

        time.sleep(2)  # gentil com os sites

    # remove do painel produtos tirados de products.json
    history = {k: v for k, v in history.items() if k in active_ids}
    HISTORY_FILE.parent.mkdir(parents=True, exist_ok=True)
    HISTORY_FILE.write_text(
        json.dumps(history, ensure_ascii=False, indent=1), encoding="utf-8"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
