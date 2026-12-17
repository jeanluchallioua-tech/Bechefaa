"""Transactional confirmation for a fully settled website order."""
import json
import logging
import os
import re
import smtplib
import ssl
from decimal import Decimal
from email.message import EmailMessage
from email.headerregistry import Address

logger = logging.getLogger(__name__)


def valid_receipt_email(value):
    if not isinstance(value, str) or len(value) > 254 or not value.isascii():
        return False
    local, sep, domain = value.rpartition("@")
    atom = r"[A-Za-z0-9!#$%&'*+/=?^_`{|}~-]+"
    label = r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?"
    return bool(sep and len(local) <= 64
                and re.fullmatch(atom + r"(?:\." + atom + r")*", local)
                and re.fullmatch(label + r"(?:\." + label + r")+", domain))



def _ensure_outbox(conn):
    conn.execute("""CREATE TABLE IF NOT EXISTS caisse_site_receipt_outbox (
        order_id TEXT PRIMARY KEY REFERENCES caisse_orders(id) ON DELETE CASCADE,
        payload JSONB, attempts INTEGER NOT NULL DEFAULT 0,
        next_try TIMESTAMPTZ NOT NULL DEFAULT NOW(),
        sent_at TIMESTAMPTZ
    )""")


def _money(amount):
    return f"{Decimal(str(amount or 0)):.2f}".replace(".", ",") + " €"


def _snapshot(order, items):
    delivery = str(order.get("source") or "").upper() in {"LIVRAISON", "DELIVERY"}
    body = ["Bonjour,", "", "Votre commande BÉCHÉFAA est payée.", "",
            f"Commande n° {order['num']} — " + ("Livraison" if delivery else "À emporter"), ""]
    for item in items:
        qty = int(item["qty"])
        body.append(f"{qty} × {item['name']} — {_money(Decimal(str(item['unit_price'])) * qty)}")
        if item.get("options_text"):
            body.append("    " + item["options_text"])
    if order.get("discount_amount"):
        body.append("Remise : −" + _money(order["discount_amount"]))
    if order.get("delivery_fee"):
        body.append("Livraison : " + _money(order["delivery_fee"]))
    body.extend(["", "Total payé : " + _money(order["total"])])
    if delivery and order.get("address"):
        body.extend(["", "Adresse de livraison : " + order["address"],
                     " ".join(filter(None, (order.get("postal_code"), order.get("city"))))])
    body.extend(["", "Merci pour votre commande !", "L’équipe BÉCHÉFAA"])
    return {"recipient": order["email"], "subject": f"BÉCHÉFAA — Commande n° {order['num']} payée",
            "body": "\n".join(body)}


def queue_paid_site_receipt(db, order_id):
    """Deduplicate by order ID. Never roll back an already confirmed payment."""
    try:
        with db() as conn:
            _ensure_outbox(conn)
            order = conn.execute("""SELECT * FROM caisse_orders
                WHERE id=%s AND sales_channel='SITE' AND payment_status='PAYÉE'
                  AND total > 0 AND paid_amount >= total
                  AND NOT EXISTS (SELECT 1 FROM caisse_site_receipt_outbox WHERE order_id=%s)
                FOR SHARE""", (order_id, order_id)).fetchone()
            if not order or not valid_receipt_email(order.get("email")):
                return False
            items = conn.execute("""SELECT name,qty,unit_price,options_text FROM caisse_order_items
                WHERE order_id=%s ORDER BY position,id""", (order_id,)).fetchall()
            if not items:
                return False
            return bool(conn.execute("""INSERT INTO caisse_site_receipt_outbox(order_id,payload)
                 VALUES(%s,%s::jsonb) ON CONFLICT(order_id) DO NOTHING""",
                 (order_id, json.dumps(_snapshot(order, items), ensure_ascii=False))).rowcount)
    except Exception:
        logger.error("Impossible de mettre en file une confirmation de commande SITE")
        return False


def _smtp_config():
    host, user, password, sender = (os.getenv("BECHEFAA_RECEIPT_SMTP_" + key, "").strip()
                                    for key in ("HOST", "USER", "PASSWORD", "FROM"))
    if not all((host, user, password, sender)) or not valid_receipt_email(sender):
        return None
    port = int(os.getenv("BECHEFAA_RECEIPT_SMTP_PORT", "587"))
    if port not in (465, 587):
        raise ValueError("Port SMTP attendu : 465 ou 587")
    return host, port, user, password, sender


def _deliver(config, order_id, payload):
    host, port, user, password, sender = config
    msg = EmailMessage()
    msg["From"] = Address(display_name="BÉCHÉFAA", addr_spec=sender)
    msg["To"] = payload["recipient"]
    msg["Subject"] = payload["subject"]
    msg["Message-ID"] = f"<confirmation.{order_id}@{sender.rsplit('@', 1)[1]}>"
    msg.set_content(payload["body"])
    tls = ssl.create_default_context()
    if port == 465:
        smtp = smtplib.SMTP_SSL(host, port, timeout=8, context=tls)
    else:
        smtp = smtplib.SMTP(host, port, timeout=8)
    try:
        if port != 465:
            smtp.starttls(context=tls)
        smtp.login(user, password)
        smtp.send_message(msg)
    finally:
        # A failed QUIT must not make us retry a message already accepted.
        try:
            smtp.close()
        except OSError:
            pass


def run_pending(db, config, limit=15):
    with db() as conn:
        _ensure_outbox(conn)
    sent = 0
    for _ in range(limit):
        with db() as conn:
            row = conn.execute("""SELECT order_id,payload,attempts FROM caisse_site_receipt_outbox
                WHERE sent_at IS NULL AND payload IS NOT NULL AND next_try <= NOW() AND attempts < 8
                ORDER BY next_try LIMIT 1 FOR UPDATE SKIP LOCKED""").fetchone()
            if not row:
                break
            payload = row["payload"]
            if isinstance(payload, str):
                payload = json.loads(payload)
            try:
                _deliver(config, row["order_id"], payload)
            except Exception as exc:
                logger.warning("Échec SMTP confirmation SITE (%s)", type(exc).__name__)
                delay = min(60, 2 ** (row["attempts"] + 1))
                conn.execute("""UPDATE caisse_site_receipt_outbox
                    SET attempts=attempts+1,next_try=NOW()+%s*INTERVAL '1 minute'
                    WHERE order_id=%s""", (delay, row["order_id"]))
            else:
                conn.execute("""UPDATE caisse_site_receipt_outbox SET sent_at=NOW(),payload=NULL
                    WHERE order_id=%s""", (row["order_id"],))
                sent += 1
    return sent


def main():
    config = _smtp_config()
    if config is None:
        return
    from .app import db
    run_pending(db, config)


if __name__ == "__main__":
    main()
