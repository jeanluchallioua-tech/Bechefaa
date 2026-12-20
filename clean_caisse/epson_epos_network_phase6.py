"""Phase 6 — impression Epson ePOS-Print sur TM-m30II réseau.

Le navigateur de la tablette envoie directement le XML ePOS à l'imprimante locale.
Clever Cloud ne tente jamais d'accéder au LAN du restaurant.

Configuration actuelle restaurant:
- Epson TM-m30II
- IP 192.168.250.175
- ePOS-Print activé
- Device ID local_printer
"""
import base64
import json
from html import escape as escape_html
import re
import textwrap
from pathlib import Path
from decimal import Decimal, ROUND_HALF_UP
from datetime import datetime
from zoneinfo import ZoneInfo
from xml.sax.saxutils import escape
from urllib.parse import quote

from PIL import Image, ImageDraw, ImageFont

from flask import Response, jsonify, request, redirect


DEFAULT_HOST = "192.168.10.112"
DEFAULT_DEVICE_ID = "local_printer"


def _line(text=""):
    return '<text>' + escape(str(text or "")) + '</text><feed line="1"/>'


def _money(value):
    try:
        return f"{Decimal(str(value or 0)).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP):.2f}".replace(".", ",") + " EUR"
    except Exception:
        return "0,00 EUR"


def _tax_values(order):
    total = Decimal(str(order.get("total_ttc") if order.get("total_ttc") is not None else order.get("total") or 0)).quantize(Decimal("0.01"))
    rate = Decimal(str(order.get("tax_rate") if order.get("tax_rate") is not None else 10))
    if order.get("total_ht") is not None and order.get("tax_amount") is not None:
        ht = Decimal(str(order.get("total_ht"))).quantize(Decimal("0.01"))
        tax = Decimal(str(order.get("tax_amount"))).quantize(Decimal("0.01"))
    else:
        divisor = Decimal("1") + (rate / Decimal("100"))
        ht = (total / divisor).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        tax = (total - ht).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    return ht, tax, total, rate


def _service_label(order):
    if order.get("table_number") or str(order.get("service_mode") or "").upper()=="SALLE":
        return "SUR PLACE"
    source = str(order.get("source") or "").upper()
    if source in {"LIVRAISON", "DELIVERY"}:
        return "LIVRAISON"
    return "A EMPORTER"


def _option_text(item):
    """Compact selected values for paper only; retain the original order data."""
    text = str(item.get("options_text") or "").strip()
    values = []
    if text:
        normalized = text.replace(";;", " · ").replace("::", ": ")
        for part in re.split(r"[•·|\n]+", normalized):
            group, separator, value = part.partition(":")
            value = (value if separator else group).strip()
            if separator and group.strip().lower().startswith("sans") and not value.lower().startswith("sans"):
                value = "Sans " + value
            if value:
                values.append(value)
    else:
        for option in item.get("options") or []:
            if isinstance(option, dict):
                value = str(option.get("name") or option.get("label") or "").strip()
                if str(option.get("group") or "").strip().lower().startswith("sans") and value and not value.lower().startswith("sans"):
                    value = "Sans " + value
            else:
                value = str(option).strip() if option is not None else ""
            if value:
                values.append(value)
    return " · ".join(values)


def _wrapped_lines(text, columns=48):
    """Wrap at spaces before the printer performs character-level wrapping."""
    return textwrap.wrap(" ".join(str(text).split()), width=columns,
                         break_long_words=False, break_on_hyphens=False) or [""]


def _wrapped_xml(text, columns=48):
    return "".join(_line(line) for line in _wrapped_lines(text, columns))


def _option_image_xml(text):
    # 28 px versus the printer's standard 24-dot font: a modest enlargement.
    # Raster printing allows intermediate sizes instead of doubling the font.
    font = ImageFont.truetype(str(Path(__file__).parent / "print_assets" / "DejaVuSans-receipt.ttf"), size=28)
    width, padding, line_height = 576, 4, 34
    lines, current = [], ""
    for word in str(text).split():
        candidate = (current + " " + word).strip()
        if current and font.getlength(candidate) > width - 2 * padding:
            lines.append(current)
            current = word
        else:
            current = candidate
    if current:
        lines.append(current)
    image = Image.new("1", (width, max(1, len(lines)) * line_height + 8), 0)
    draw = ImageDraw.Draw(image)
    for index, line in enumerate(lines):
        draw.text((padding, 4 + index * line_height), line, font=font, fill=1, anchor="lt")
    # Epson monochrome raster: 1 = black dot, highest bit first, padded rows.
    encoded = base64.b64encode(image.tobytes()).decode("ascii")
    return f'<image width="{width}" height="{image.height}" color="color_1" mode="mono">{encoded}</image>'


def _priced_item_xml(label, price, columns=48):
    amount = _money(price)
    available = columns - len(amount) - 2
    lines = _wrapped_lines(label, available)
    parts = [_line(line) for line in lines[:-1]]
    last = lines[-1]
    if len(last) > available:
        parts.append(_wrapped_xml(last, columns))
        parts.append(_line(amount.rjust(columns)))
    else:
        parts.append(_line(last + " " * (columns - len(last) - len(amount)) + amount))
    return "".join(parts)


def _identity_lines(identity):
    identity = identity or {}
    lines = []
    address = str(identity.get("address") or "").strip()
    postal = str(identity.get("postal_code") or "").strip()
    city = str(identity.get("city") or "").strip()
    for suffix in (", France", " France"):
        if address.lower().endswith(suffix.lower()):
            address = address[:-len(suffix)].rstrip(" ,")
    if city.lower() == "france":
        city = ""
    if address:
        lines.append(address)
    locality = " ".join(x for x in (postal, city) if x)
    if locality:
        lines.append(locality)
    phone = str(identity.get("phone") or "").strip()
    if phone:
        lines.append("Tel. " + phone)
    return [line for line in lines if str(line).strip().lower() != "france"]


def _kitchen_xml(order):
    from .receipt_photo_layout import receipt_xml
    return receipt_xml(order, "kitchen")


def _client_xml(order, identity=None):
    from .receipt_photo_layout import receipt_xml
    return receipt_xml(order, "client", identity)


def _combined_xml(order, identity=None):
    """Un seul travail Epson : cuisine + coupe, puis client + coupe."""
    kitchen = _kitchen_xml(order)
    client = _client_xml(order, identity)
    declaration = '<?xml version="1.0" encoding="UTF-8"?>'
    root = '<epos-print xmlns="http://www.epson-pos.com/schemas/2011/03/epos-print">'

    def body(xml):
        x = xml
        if x.startswith(declaration):
            x = x[len(declaration):]
        if x.startswith(root):
            x = x[len(root):]
        if x.endswith('</epos-print>'):
            x = x[:-len('</epos-print>')]
        return x

    return declaration + root + body(kitchen) + body(client) + '</epos-print>'


def _expense_note_xml(order, identity=None, persons=1):
    identity = identity or {}
    ht, tax, total, rate = _tax_values(order)
    try:
        created_ms = int(order.get("created_at") or 0)
        dt = datetime.fromtimestamp(created_ms / 1000, tz=ZoneInfo("Europe/Paris"))
    except Exception:
        dt = datetime.now(ZoneInfo("Europe/Paris"))
    brand = str(identity.get("name") or "BECHEFAA").strip() or "BECHEFAA"
    parts = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        '<epos-print xmlns="http://www.epson-pos.com/schemas/2011/03/epos-print">',
        '<text align="center" font="font_a" width="2" height="2" emphasized="true"/>',
        _line(brand),
        '<text width="1" height="1" emphasized="false"/>',
        _line("NOTE DE FRAIS"),
    ]
    for line in _identity_lines(identity):
        parts.append(_line(line))
    siret = str(identity.get("siret") or "").strip()
    if siret:
        parts.append(_line("Siret : " + siret))
    parts.extend([
        _line("--------------------------------"),
        _line("Date : " + dt.strftime("%d/%m/%Y %H:%M")),
        _line("Nombre de repas : " + str(persons)),
        _line("--------------------------------"),
        '<text align="left"/>',
        _line("TOTAL HT        " + _money(ht)),
        _line("TVA " + f"{rate:g}".replace(".", ",") + " %       " + _money(tax)),
        '<text width="2" height="1" emphasized="true"/>',
        _line("TOTAL TTC " + _money(total)),
        '<text width="1" height="1" emphasized="false"/>',
        _line("--------------------------------"),
        '<text align="center"/>',
        _line("Justificatif de frais"),
        '<feed line="3"/>',
        '<cut type="feed"/>',
        '</epos-print>',
    ])
    return "".join(parts)


def _assistant_launch_html(xml, title="Epson", site_order_id=None):
    return_to=request.args.get('return_to','/pos')
    if return_to not in ('/pos','/historique-modification'):return_to='/pos'
    order_query = "&site_print_order=" + quote(str(site_order_id), safe="") if site_order_id else ""
    back_url = return_to + ("?epson=pending" + order_query if site_order_id else "")
    assistant_url = (
        "tmprintassistant://tmprintassistant.epson.com/print?"
        "ver=1"
        "&data-type=eposprintxml"
        "&data=" + quote(xml, safe="")
        + "&timeout=30000"
        + "&success=" + quote(request.url_root.rstrip("/") + return_to + "?epson=success" + order_query, safe="")
        + "&error=" + quote(request.url_root.rstrip("/") + return_to + "?epson=error" + order_query, safe="")
        + "&error-dialog=yes"
    )
    if 'Android' in request.headers.get('User-Agent',''):
        assistant_url='intent://'+assistant_url.split('://',1)[1]+'#Intent;scheme=tmprintassistant;package=com.epson.tmassistant;end'
    safe_url = assistant_url.replace("\\", "\\\\").replace("'", "\\'")
    html = f"""<!doctype html><html lang="fr"><head><meta charset="utf-8">
<title>{title}</title>
<meta name="viewport" content="width=device-width,initial-scale=1">
<style>body{{font-family:Arial,sans-serif;background:#111827;color:#fff;padding:24px;text-align:center}}
.box{{max-width:520px;margin:60px auto;background:#1f2937;border-radius:16px;padding:24px}}
button{{padding:12px 18px;border:0;border-radius:9px;font-weight:800}}</style>
</head><body><div class="box"><h2>{title}</h2><p>Ouverture de TM Print Assistant…</p>
<button onclick="launch()">Ouvrir Epson</button><p><a href="{escape_html(back_url, quote=True)}" style="color:white">Revenir à la caisse</a></p></div>
<script>
let launchedAt=0,leftForAssistant=false;
function launch(){{launchedAt=Date.now();window.location.href='{safe_url}';}}
function returnToPos(){{if(launchedAt&&leftForAssistant&&!document.hidden)window.location.replace({json.dumps(back_url)});}}
window.addEventListener('focus',returnToPos);
document.addEventListener('visibilitychange',()=>{{if(document.hidden&&launchedAt)leftForAssistant=true;else returnToPos();}});
window.addEventListener('load',launch);
</script></body></html>"""
    return Response(html, content_type="text/html; charset=utf-8")


def enrich_order_delivery_contact(conn, order, row):
    """Resolve the same customer fields for the receipt and on-screen preview."""
    details=row.get('delivery_details')
    if isinstance(details,str):
        try:
            details=json.loads(details)
        except ValueError:
            details={}
    details=dict(details) if isinstance(details,dict) else {}
    profile=None
    if row.get('customer_id'):
        # Also complete empty/partial snapshots from the linked customer file.
        profile=conn.execute("SELECT door_intercom,floor,instructions,notes,phone,email FROM caisse_clients WHERE id=%s",(row['customer_id'],)).fetchone()
    elif all(str(row.get(key) or '').strip() for key in ('customer_name','address','city')):
        # Legacy orders can lack the customer link. Complete them only when
        # the full name, street and city identify exactly one customer file.
        matches=conn.execute("""SELECT door_intercom,floor,instructions,notes,phone,email
            FROM caisse_clients
            WHERE (LOWER(TRIM(display_name))=LOWER(TRIM(%s))
                   OR LOWER(TRIM(first_name || ' ' || last_name))=LOWER(TRIM(%s)))
              AND LOWER(TRIM(address))=LOWER(TRIM(%s))
              AND LOWER(TRIM(city))=LOWER(TRIM(%s))
            LIMIT 2""",(row['customer_name'],row['customer_name'],row['address'],row['city'])).fetchall()
        if len(matches)==1:
            profile=matches[0]
    if profile:
        for key in ('door_intercom','floor','instructions','notes'):
            if str(profile.get(key) or '').strip() and not str(details.get(key) or '').strip():
                details[key]=str(profile[key]).strip()
        for key in ('phone','email'):
            if not str(order.get(key) or '').strip():
                order[key]=profile.get(key) or ''
    order['delivery_details']=details
    return order


def register_epson_epos_network_phase6(app, db, ensure_order_schema, order_payload):
    @app.get("/api/epson/receipt-layout")
    def receipt_layout_version():
        return jsonify({"ok": True, "version": "2026-10-08-approved-v3",
                        "shared_preview_renderer": True})

    @app.after_request
    def receipt_cache_headers(response):
        if request.path.startswith(("/epson/", "/api/epson/", "/impression/", "/apercu/")) or request.path in {"/pos", "/cuisine-preparation", "/api/epson/receipt-layout"}:
            response.headers["Cache-Control"] = "no-store, max-age=0"
            response.headers["X-Bechefaa-Receipt-Layout"] = "2026-10-08-approved-v3"
        return response

    @app.get("/apercu/tickets/<order_number>")
    def receipt_preview_by_number_phase6(order_number):
        # SELECT only: no printing, order update or printer configuration.
        try:
            with db() as conn:
                rows = conn.execute(
                    "SELECT id FROM caisse_orders WHERE num::text=%s LIMIT 2",
                    (order_number,),
                ).fetchall()
            if not rows:
                return "Commande introuvable", 404
            if len(rows) != 1:
                return "Plusieurs commandes portent ce numéro", 409
            order_id = quote(str(rows[0]["id"]), safe="")
            title = escape("Commande " + order_number)
            html = f'''<!doctype html><html lang="fr"><head><meta charset="utf-8">
<title>Aperçu {title}</title><style>
body{{font-family:Arial,sans-serif;background:#e5e7eb;margin:20px;color:#111827}}
.tickets{{display:flex;gap:24px;flex-wrap:wrap}}section{{background:white;padding:16px;border-radius:8px}}
img{{width:330px;height:auto;display:block}}h2{{font-size:18px}}
</style></head><body><h1>{title}</h1>
<p>Aperçus uniquement : aucune impression ne se lance. Ces images utilisent le même rendu que les tickets Epson.</p>
<div class="tickets"><section><h2>Ticket cuisine</h2>
<img alt="Ticket cuisine" src="/apercu/image-ticket/kitchen/{order_id}"></section>
<section><h2>Ticket client</h2>
<img alt="Ticket client" src="/apercu/image-ticket/client/{order_id}"></section></div>
</body></html>'''
            response = Response(html, content_type="text/html; charset=utf-8")
            response.headers["Cache-Control"] = "no-store"
            return response
        except Exception:
            app.logger.error("Receipt preview lookup failed")
            return "Aperçu indisponible", 503

    @app.get("/apercu/image-ticket/<kind>/<order_id>")
    def receipt_image_preview(kind, order_id):
        if kind not in {"kitchen", "client"}:
            return "Ticket introuvable", 404
        try:
            from .receipt_photo_layout import receipt_png
            with db() as conn:
                order = _load_print_order(conn, order_id)
                identity = _load_identity(conn)
            if not order:
                return "Commande introuvable", 404
            return Response(receipt_png(order, kind, identity), mimetype="image/png", headers={"Cache-Control":"no-store"})
        except Exception:
            app.logger.exception("Receipt image preview failed")
            return "Aperçu indisponible", 503

    def _load_identity(conn):
        try:
            rows = conn.execute("SELECT setting_key,setting_value FROM caisse_restaurant_settings").fetchall()
            return {r["setting_key"]: (r["setting_value"] or "") for r in rows}
        except Exception:
            return {}

    def _ensure_ticket_columns(conn):
        conn.execute("ALTER TABLE caisse_orders ADD COLUMN IF NOT EXISTS manual_discount_percent NUMERIC(5,2) NULL")
        conn.execute("ALTER TABLE caisse_orders ADD COLUMN IF NOT EXISTS discount_amount NUMERIC(12,2) NOT NULL DEFAULT 0")
        conn.execute("ALTER TABLE caisse_orders ADD COLUMN IF NOT EXISTS subtotal_before_discount NUMERIC(12,2) NULL")
        conn.execute("ALTER TABLE caisse_orders ADD COLUMN IF NOT EXISTS delivery_details JSONB NULL")
        conn.execute("ALTER TABLE caisse_orders ADD COLUMN IF NOT EXISTS total_ttc NUMERIC(12,2)")
        conn.execute("ALTER TABLE caisse_orders ADD COLUMN IF NOT EXISTS total_ht NUMERIC(12,2)")
        conn.execute("ALTER TABLE caisse_orders ADD COLUMN IF NOT EXISTS tax_rate NUMERIC(6,3)")
        conn.execute("ALTER TABLE caisse_orders ADD COLUMN IF NOT EXISTS tax_amount NUMERIC(12,2)")
        conn.execute("ALTER TABLE caisse_orders ADD COLUMN IF NOT EXISTS table_number INTEGER NULL")
        conn.execute("ALTER TABLE caisse_orders ADD COLUMN IF NOT EXISTS table_label TEXT NULL")

    def _load_print_order(conn, order_id):
        ensure_order_schema(conn)
        _ensure_ticket_columns(conn)
        conn.commit()
        row = conn.execute(
            """SELECT id,num,customer_id,customer_name,phone,email,address,postal_code,city,delivery_details,
                      source,payment,status,total,total_ttc,total_ht,tax_rate,tax_amount,discount_amount,subtotal_before_discount,manual_discount_percent,
                      table_number,table_label,created_at,updated_at
               FROM caisse_orders WHERE id=%s""",
            (order_id,),
        ).fetchone()
        if not row:
            return None
        order = order_payload(conn, row)
        for key in ("phone","email","address","postal_code","city","total_ttc","total_ht","tax_rate","tax_amount","table_number","table_label"):
            order[key] = row.get(key)
        enrich_order_delivery_contact(conn, order, row)
        order["service_mode"] = "SALLE" if row.get("table_number") else ("LIVRAISON" if str(row.get("source") or "").upper() in {"LIVRAISON","DELIVERY"} else "EMPORTER")
        return order

    def _ensure_network_defaults(conn):
        conn.execute("""CREATE TABLE IF NOT EXISTS caisse_hardware_config (
            config_key TEXT PRIMARY KEY,
            config_value TEXT NOT NULL,
            updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        )""")
        defaults = {
            "printer_mode": "NETWORK",
            "printer_brand": "EPSON",
            "printer_model": "TM-m30II",
            "printer_host": DEFAULT_HOST,
            "printer_name": DEFAULT_DEVICE_ID,
        }
        for key, value in defaults.items():
            conn.execute(
                """INSERT INTO caisse_hardware_config(config_key,config_value,updated_at)
                   VALUES (%s,%s,NOW())
                   ON CONFLICT (config_key) DO UPDATE
                   SET config_value = CASE
                       WHEN caisse_hardware_config.config_value='' THEN EXCLUDED.config_value
                       WHEN %s='printer_mode' AND caisse_hardware_config.config_value='USB' THEN EXCLUDED.config_value
                       WHEN %s='printer_model' AND caisse_hardware_config.config_value='TM-m30' THEN EXCLUDED.config_value
                       WHEN %s='printer_host' AND caisse_hardware_config.config_value='192.168.250.175' THEN EXCLUDED.config_value
                       ELSE caisse_hardware_config.config_value
                   END,
                   updated_at=NOW()""",
                (key, value, key, key, key),
            )

    @app.get("/epson/print-client/<order_id>")
    def epson_print_client_navigation_phase6(order_id):
        try:
            with db() as conn:
                order = _load_print_order(conn, order_id)
                if not order:
                    return "Commande introuvable", 404
                identity = _load_identity(conn)
            return _assistant_launch_html(_client_xml(order, identity), "Ticket client")
        except Exception as exc:
            return "Impression Epson impossible : " + str(exc), 500

    @app.get("/epson/print-kitchen/<order_id>")
    def epson_print_kitchen_navigation_phase6(order_id):
        try:
            with db() as conn:
                order = _load_print_order(conn, order_id)
                if not order:
                    return "Commande introuvable", 404
            return _assistant_launch_html(_kitchen_xml(order), "Ticket cuisine")
        except Exception as exc:
            return "Impression Epson impossible : " + str(exc), 500

    @app.get("/epson/print-order-pack/<order_id>")
    def epson_print_order_pack_navigation_phase6(order_id):
        site_order_id = order_id if request.args.get("incoming_site") == "1" else None
        try:
            with db() as conn:
                order = _load_print_order(conn, order_id)
                if not order:
                    if site_order_id:
                        return redirect("/pos?epson=error&site_print_order=" + quote(site_order_id, safe=""), code=303)
                    return "Commande introuvable", 404
                identity = _load_identity(conn)
            return _assistant_launch_html(_combined_xml(order, identity), "Cuisine + client", site_order_id)
        except Exception as exc:
            if site_order_id:
                return redirect("/pos?epson=error&site_print_order=" + quote(site_order_id, safe=""), code=303)
            return "Impression Epson impossible : " + str(exc), 500

    @app.get("/epson/print-expense-note/<order_id>")
    def epson_print_expense_note_navigation_phase6(order_id):
        try:
            try:
                persons = int(request.args.get("persons") or 1)
            except (TypeError, ValueError):
                persons = 1
            persons = max(1, min(persons, 99))
            with db() as conn:
                order = _load_print_order(conn, order_id)
                if not order:
                    return "Commande introuvable", 404
                pay = conn.execute(
                    "SELECT payment_status,paid_amount FROM caisse_orders WHERE id=%s",
                    (order_id,),
                ).fetchone()
                payment_status = str((pay or {}).get("payment_status") or "").strip().upper()
                paid_amount = Decimal(str((pay or {}).get("paid_amount") or 0))
                if paid_amount <= 0 and payment_status not in {"PAYÉE","PAYEE","PAID","ENCAISSÉE","ENCAISSEE"}:
                    return "Note de frais disponible uniquement après encaissement.", 409
                identity = _load_identity(conn)
            return _assistant_launch_html(_expense_note_xml(order, identity, persons), "Note de frais")
        except Exception as exc:
            return "Impression Epson impossible : " + str(exc), 500

    @app.get("/api/epson/config-phase6")
    def epson_config_phase6():
        try:
            with db() as conn:
                with conn.transaction():
                    _ensure_network_defaults(conn)
                rows = conn.execute(
                    "SELECT config_key,config_value FROM caisse_hardware_config"
                ).fetchall()
            cfg = {r["config_key"]: r["config_value"] for r in rows}
            return jsonify({
                "ok": True,
                "host": cfg.get("printer_host") or DEFAULT_HOST,
                "device_id": cfg.get("printer_name") or DEFAULT_DEVICE_ID,
                "model": cfg.get("printer_model") or "TM-m30II",
                "mode": cfg.get("printer_mode") or "NETWORK",
            })
        except Exception as exc:
            return jsonify({"ok": False, "error": "Configuration Epson indisponible", "detail": str(exc)}), 500

    @app.get("/api/epson/kitchen-xml/<order_id>")
    def epson_kitchen_xml_phase6(order_id):
        try:
            with db() as conn:
                order = _load_print_order(conn, order_id)
                if not order:
                    return "Commande introuvable", 404
            xml = _kitchen_xml(order)
            response = Response(xml, content_type="text/xml; charset=utf-8")
            response.headers["Cache-Control"] = "no-store"
            return response
        except Exception as exc:
            return "Ticket Epson indisponible : " + str(exc), 500

    @app.get("/api/epson/client-xml/<order_id>")
    def epson_client_xml_phase6(order_id):
        try:
            with db() as conn:
                order = _load_print_order(conn, order_id)
                if not order:
                    return "Commande introuvable", 404
                identity = _load_identity(conn)
            xml = _client_xml(order, identity)
            response = Response(xml, content_type="text/xml; charset=utf-8")
            response.headers["Cache-Control"] = "no-store"
            return response
        except Exception as exc:
            return "Ticket Epson indisponible : " + str(exc), 500

    @app.get("/api/epson/order-pack-xml/<order_id>")
    def epson_order_pack_xml_phase6(order_id):
        try:
            with db() as conn:
                order = _load_print_order(conn, order_id)
                if not order:
                    return "Commande introuvable", 404
                identity = _load_identity(conn)
            xml = _combined_xml(order, identity)
            response = Response(xml, content_type="text/xml; charset=utf-8")
            response.headers["Cache-Control"] = "no-store"
            return response
        except Exception as exc:
            return "Ticket Epson indisponible : " + str(exc), 500

    @app.get("/api/epson/expense-note-xml/<order_id>")
    def epson_expense_note_xml_phase6(order_id):
        try:
            try:
                persons = int(request.args.get("persons") or 1)
            except (TypeError, ValueError):
                persons = 1
            persons = max(1, min(persons, 99))
            with db() as conn:
                order = _load_print_order(conn, order_id)
                if not order:
                    return "Commande introuvable", 404
                pay = conn.execute(
                    "SELECT payment_status,paid_amount FROM caisse_orders WHERE id=%s",
                    (order_id,),
                ).fetchone()
                payment_status = str((pay or {}).get("payment_status") or "").strip().upper()
                paid_amount = Decimal(str((pay or {}).get("paid_amount") or 0))
                if paid_amount <= 0 and payment_status not in {"PAYÉE","PAYEE","PAID","ENCAISSÉE","ENCAISSEE"}:
                    return "Note de frais disponible uniquement après encaissement.", 409
                identity = _load_identity(conn)
            xml = _expense_note_xml(order, identity, persons)
            response = Response(xml, content_type="text/xml; charset=utf-8")
            response.headers["Cache-Control"] = "no-store"
            return response
        except Exception as exc:
            return "Note de frais Epson indisponible : " + str(exc), 500

    @app.after_request
    def inject_epson_network_phase6(response):
        if request.path not in ("/pos", "/historique-modification") or response.status_code != 200 or response.mimetype != "text/html":
            return response
        html = response.get_data(as_text=True)
        if 'id="bechefaa-epson-phase6"' in html:
            return response

        addon = r'''
<style id="bechefaa-epson-phase6">
#epson-status{position:fixed;right:12px;bottom:12px;z-index:99998;background:#111827;color:#fff;
border-radius:8px;padding:7px 10px;font:700 11px Arial,sans-serif;box-shadow:0 2px 8px #0004}
#epson-status.ok{background:#166534}#epson-status.err{background:#991b1b}#epson-status.work{background:#92400e}
</style>
<div id="epson-status">Epson : initialisation…</div>
<script>
(function(){
 const box=document.getElementById('epson-status');
 let cfg=null, nativeFetch=window.fetch.bind(window), printed=new Set();
 let assistantPending=false,assistantHidden=false;
 function assistantReturn(){if(!assistantPending||document.hidden||!assistantHidden)return;assistantPending=false;assistantHidden=false;status('ok','Epson : retour à la caisse');window.dispatchEvent(new Event('bechefaa:print-return'));}
 document.addEventListener('visibilitychange',()=>{if(document.hidden&&assistantPending)assistantHidden=true;else assistantReturn();});
 window.addEventListener('focus',assistantReturn);

 function status(kind,msg){box.className=kind||'';box.textContent=msg}
 function epsonDiag(stage){
   try{
     const standalone=window.matchMedia&&window.matchMedia('(display-mode: standalone)').matches;
     const navStandalone=window.navigator.standalone===true;
     sessionStorage.setItem('bechefaa_epson_diag',JSON.stringify({
       stage:stage||'',href:window.location.href,standalone:!!standalone,navStandalone:!!navStandalone,
       ua:String(navigator.userAgent||'').slice(0,180),ts:Date.now()
     }));
   }catch(e){}
 }

 async function getConfig(){
   if(cfg)return cfg;
   const r=await nativeFetch('/api/epson/config-phase6',{cache:'no-store'});
   const d=await r.json();
   if(!r.ok||!d.ok)throw new Error(d.error||'Configuration Epson impossible');
   cfg=d;return d;
 }

 const android=/Android/i.test(navigator.userAgent||'');
 const directKey='bechefaa_site_epos_verified_v1';
 const emptyEpos='<epos-print xmlns="http://www.epson-pos.com/schemas/2011/03/epos-print"/>';
 function validDirectHost(host){
   const parts=String(host||'').split('.');
   if(parts.length!==4||!parts.every(p=>/^\d{1,3}$/.test(p)&&String(Number(p))===p&&Number(p)<=255))return false;
   const [a,b]=parts.map(Number);
   return a===10||(a===172&&b>=16&&b<=31)||(a===192&&b===168);
 }
 function directConfigKey(c){return c.host+'|'+(c.device_id||'local_printer');}
 function verifiedPort(c){
   if(!c||!validDirectHost(c.host))return null;
   try{
     const saved=JSON.parse(localStorage.getItem(directKey)||'null');
     if(saved?.printer===directConfigKey(c)&&[443,8143].includes(saved.port))return saved.port;
   }catch(_){}
   return null;
 }
 async function sendDirect(c, port, xml){
   const url='https://'+c.host+(port===443?'':':'+port)+'/cgi-bin/epos/service.cgi?devid='+encodeURIComponent(c.device_id||'local_printer')+'&timeout=7000';
   const soap='<?xml version="1.0" encoding="UTF-8"?><s:Envelope xmlns:s="http://schemas.xmlsoap.org/soap/envelope/"><s:Body>'+xml+'</s:Body></s:Envelope>';
   const controller=new AbortController(),timer=setTimeout(()=>controller.abort(),9000);
   try{
     const r=await nativeFetch(url,{method:'POST',mode:'cors',credentials:'omit',cache:'no-store',
       redirect:'error',headers:{'Content-Type':'text/xml; charset=utf-8','SOAPAction':''},
       body:soap,signal:controller.signal});
     if(!r.ok)throw Error('Epson HTTP '+r.status);
     const doc=new DOMParser().parseFromString(await r.text(),'application/xml');
     const answer=doc.getElementsByTagNameNS('http://www.epson-pos.com/schemas/2011/03/epos-print','response')[0];
     if(!answer||!['true','1'].includes(answer.getAttribute('success')))throw Error('Epson : réponse non confirmée');
   }finally{clearTimeout(timer);}
 }
 let directProbe=null,directProbeAfter=0,directPortInTab=null;
 function preparedPort(c){
   if(!c||!validDirectHost(c.host))return null;
   return verifiedPort(c)||(directPortInTab?.printer===directConfigKey(c)?directPortInTab.port:null);
 }
 async function probeSiteDirect(c){
   if(!validDirectHost(c?.host))return null;
   for(const port of [443,8143]){
     try{
       // A connectivity check carries no order data and prints nothing.
       await sendDirect(c,port,emptyEpos);
       directPortInTab={printer:directConfigKey(c),port};
       try{localStorage.setItem(directKey,JSON.stringify(directPortInTab))}catch(_){}
       return port;
     }catch(_){}
   }
   return null;
 }
 async function prepareSiteDirectPrint(){
   if(!android||window.location.pathname!=='/pos')return null;
   if(preparedPort(cfg))return preparedPort(cfg);
   if(directProbe)return directProbe;
   if(Date.now()<directProbeAfter)return null;
   directProbe=(async()=>{
     try{return await probeSiteDirect(await getConfig());}
     catch(_){return null;}
     finally{directProbeAfter=Date.now()+90000;directProbe=null;}
   })();
   return directProbe;
 }
 function installDirectSetup(c, retry=false){
   if(!android||window.location.pathname!=='/pos')return;
   if(verifiedPort(c)&&!retry){status('ok','Epson : impression directe activée');return;}
   if(!validDirectHost(c.host)||document.querySelector?.('#bechefaa-site-epos-test'))return;
   const button=document.createElement('button');
   button.id='bechefaa-site-epos-test';
   button.type='button';
   button.textContent='Tester l’impression auto du site';
   button.style.cssText='position:fixed;right:12px;bottom:40px;z-index:99998;padding:8px 10px;border:0;border-radius:8px;background:#1f2937;color:white;font:700 12px Arial;cursor:pointer';
   button.onclick=async()=>{
     button.disabled=true;
     status('work','Epson : connexion directe en cours (sans ticket)…');
     try{
       const port=await probeSiteDirect(c);
       if(!port)throw Error('Imprimante inaccessible en HTTPS');
       status('ok','Epson : impression directe activée pour le site');
       button.remove();
       window.dispatchEvent(new Event('bechefaa:print-return'));
     }catch(_){
       status('err','Epson : connexion directe indisponible • méthode habituelle conservée');
       button.disabled=false;
     }
   };
   document.body.appendChild(button);
 }
 async function printSiteDirect(orderId, port){
   status('work','Epson : impression directe cuisine + client…');
   const r=await nativeFetch('/api/epson/order-pack-xml/'+encodeURIComponent(orderId),{cache:'no-store'});
   if(!r.ok)throw Error('Tickets cuisine/client introuvables');
   try{
     await sendDirect(cfg,port,await r.text());
   }catch(error){
     status('err','Epson : envoi direct non confirmé');
     // Do not resend a ticket after an ambiguous response. Only invalidate the
     // route so a future order can discover the connection again.
     directPortInTab=null;
     directProbeAfter=0;
     try{localStorage.removeItem(directKey)}catch(_){}
     installDirectSetup(cfg,true);
     throw error;
   }
   status('ok','Epson : cuisine + client transmis');
   return 'direct-confirmed';
 }

 async function openPrintAssistant(xml,label,orderId){
   const assistantUrl='tmprintassistant://tmprintassistant.epson.com/print?'
     +'ver=1'
     +'&data-type=eposprintxml'
     +'&data='+encodeURIComponent(xml)
     +'&timeout=30000'
     +'&success='+encodeURIComponent(window.location.origin+window.location.pathname+'?epson=success')
     +'&error='+encodeURIComponent(window.location.origin+window.location.pathname+'?epson=error')
     +'&error-dialog=yes';
   if(orderId)printed.add(String(label)+':'+String(orderId));
   epsonDiag('before-assistant');
   status('work','Epson : ouverture TM Print Assistant…');
   assistantPending=true;assistantHidden=false;
   window.location.href=assistantUrl;
   return true;
 }

 async function printClient(orderId){
   if(!orderId)return true;
   if(/Android/i.test(navigator.userAgent||''))return printNavigation('client',orderId);
   status('work','Epson : préparation du ticket client…');
   const xr=await nativeFetch('/api/epson/client-xml/'+encodeURIComponent(orderId),{cache:'no-store'});
   if(!xr.ok)throw new Error('Ticket client introuvable');
   const xml=await xr.text();
   if(/Android/i.test(navigator.userAgent||''))return openPrintAssistant(xml,'client',orderId);
   window.location.href='/impression/client/'+encodeURIComponent(orderId);
   return true;
 }

 async function printOrderPack(orderId, options){
   if(!orderId)return true;
   if(android){
     if(options?.autoPaidSite===true){
       const port=preparedPort(cfg)||await prepareSiteDirectPrint();
       if(port)return printSiteDirect(orderId,port);
     }
     if(options?.onlyDirect===true)return 'direct-unavailable';
     return printNavigation('order-pack',orderId,null,options?.incomingSite===true);
   }
   status('work','Epson : préparation cuisine + client…');
   const xr=await nativeFetch('/api/epson/order-pack-xml/'+encodeURIComponent(orderId),{cache:'no-store'});
   if(!xr.ok)throw new Error('Tickets cuisine/client introuvables');
   const xml=await xr.text();
   if(/Android/i.test(navigator.userAgent||''))return openPrintAssistant(xml,'order-pack',orderId);


   const c=await getConfig();
   const ports=[8143,443];
   let pr=null,usedPort=null,lastErr=null;
   for(const port of ports){
     const url='https://'+c.host+(port===443?'':':'+port)+'/cgi-bin/epos/service.cgi?devid='+encodeURIComponent(c.device_id||'local_printer')+'&timeout=10000';
     try{
       const candidate=await nativeFetch(url,{method:'POST',mode:'cors',cache:'no-store',headers:{'Content-Type':'text/xml; charset=utf-8'},body:xml});
       const candidateBody=await candidate.text();
       if(!candidate.ok)throw new Error('HTTP '+candidate.status+' sur port '+port);
       if(/Welcome to Socket\\.IO/i.test(candidateBody))throw new Error('Port '+port+' réservé à Socket.IO');
       if(/success\\s*=\\s*["']false["']/i.test(candidateBody))throw new Error('Epson a refusé les tickets sur port '+port);
       pr=candidate;usedPort=port;break;
     }catch(e){lastErr=e}
   }
   if(!pr)throw new Error('ePOS HTTPS inaccessible (8143/443)'+(lastErr?': '+(lastErr.message||lastErr):''));
   printed.add('order-pack:'+String(orderId));
   status('ok','Epson : cuisine + client imprimés • port '+usedPort);
   setTimeout(()=>status('ok','Epson TM-m30II prête'),3500);
   return true;
 }

 window.bechefaaPrintOrderPack=printOrderPack;
 window.bechefaaSiteDirectPrintReady=()=>android&&Boolean(preparedPort(cfg));
 window.bechefaaPrepareSiteDirectPrint=prepareSiteDirectPrint;

 async function printKitchen(orderId){
   if(!orderId)return true;
   if(/Android/i.test(navigator.userAgent||''))return printNavigation('kitchen',orderId);
   status('work','Epson : préparation du ticket…');
   const xr=await nativeFetch('/api/epson/kitchen-xml/'+encodeURIComponent(orderId),{cache:'no-store'});
   if(!xr.ok)throw new Error('Ticket cuisine introuvable');
   const xml=await xr.text();
   if(/Android/i.test(navigator.userAgent||''))return openPrintAssistant(xml,'kitchen',orderId);

   // Android / Samsung Internet : méthode officielle Epson TM Print Assistant.
   // L'application reçoit l'ePOS-Print XML via le schéma URL et relaie
   // l'impression vers la TM-m30II déjà sélectionnée dans TM Print Assistant.

   // Secours hors Android : communication ePOS réseau directe.
   const c=await getConfig();
   const ports=[8143,443];
   let pr=null,body='',usedPort=null,lastErr=null;
   for(const port of ports){
     const url='https://'+c.host+(port===443?'':':'+port)+'/cgi-bin/epos/service.cgi?devid='+encodeURIComponent(c.device_id||'local_printer')+'&timeout=10000';
     try{
       const candidate=await nativeFetch(url,{
         method:'POST',
         mode:'cors',
         cache:'no-store',
         headers:{'Content-Type':'text/xml; charset=utf-8'},
         body:xml
       });
       const candidateBody=await candidate.text();
       if(!candidate.ok)throw new Error('HTTP '+candidate.status+' sur port '+port);
       if(/Welcome to Socket\\.IO/i.test(candidateBody))throw new Error('Port '+port+' réservé à Socket.IO');
       if(/success\\s*=\\s*["']false["']/i.test(candidateBody))throw new Error('Epson a refusé le ticket sur port '+port);
       pr=candidate;body=candidateBody;usedPort=port;break;
     }catch(e){lastErr=e}
   }
   if(!pr)throw new Error('ePOS HTTPS inaccessible (8143/443)'+(lastErr?': '+(lastErr.message||lastErr):''));
   printed.add(orderId);
   status('ok','Epson : ticket cuisine imprimé • port '+usedPort);
   setTimeout(()=>status('ok','Epson TM-m30II prête'),3500);
   return true;
 }
 async function printExpenseNote(orderId,persons){
   if(!orderId)return true;
   const n=Math.max(1,Math.min(99,parseInt(persons||1,10)||1));
   if(/Android/i.test(navigator.userAgent||''))return printNavigation('expense-note',orderId,n);
   status('work','Epson : préparation de la note de frais…');
   const xr=await nativeFetch('/api/epson/expense-note-xml/'+encodeURIComponent(orderId)+'?persons='+encodeURIComponent(n),{cache:'no-store'});
   if(!xr.ok){
     const detail=await xr.text().catch(()=> '');
     throw new Error(detail||'Note de frais introuvable');
   }
   const xml=await xr.text();
   if(/Android/i.test(navigator.userAgent||''))return openPrintAssistant(xml,'expense-note',orderId);
   window.location.href='/impression/note-de-frais/'+encodeURIComponent(orderId)+'?persons='+encodeURIComponent(n);
   return true;
 }
 async function testConnection(){
   try{
     const c=await getConfig();
     status('ok','Epson TM-m30II • '+c.host);
     installDirectSetup(c);
   }catch(e){
     status('err','Epson : configuration indisponible');
   }
 }

 function printNavigation(kind,orderId,persons,incomingSite=false){
   const returnTo=window.location.pathname==='/historique-modification'?'/historique-modification':'/pos';
   let path='/epson/print-'+kind+'/'+encodeURIComponent(orderId)+'?return_to='+encodeURIComponent(returnTo);
   if(persons)path+='&persons='+encodeURIComponent(persons);
   if(incomingSite)path+='&incoming_site=1';
   status('work','Epson : ouverture de l’impression…');
   epsonDiag('print-navigation-'+kind);
   window.location.href=path;
   return true;
 }

 window.fetch=async function(input,init){
   const url=typeof input==='string'?input:(input&&input.url)||'';
   const method=String((init&&init.method)||'GET').toUpperCase();
   const res=await nativeFetch(input,init);
   if(method==='POST' && /\/api\/orders\/[^/]+\/send-kitchen(?:\?|$)/.test(url)){
     try{
       const d=await res.clone().json();
       if(res.ok && d && d.ok!==false && d.id){
         printOrderPack(d.id).catch(e=>status('err','Epson : '+(e.message||'impression impossible')));
       }
     }catch(e){}
   }
   return res;
 };

 // Permet au mode hors connexion de déclencher l'impression après resynchronisation
 // dès qu'il transmettra des identifiants de commandes réelles.
 if(navigator.serviceWorker){
   navigator.serviceWorker.addEventListener('message',e=>{
     const d=e.data||{};
     const ids=Array.isArray(d.print_order_ids)?d.print_order_ids:[];
     ids.forEach(id=>printOrderPack(id).catch(err=>status('err','Epson : '+(err.message||'impression impossible'))));
   });
 }

 window.bechefaaPrintKitchen=printKitchen;
 window.bechefaaPrintClient=printClient;
 window.bechefaaPrintExpenseNote=printExpenseNote;
 if(new URLSearchParams(window.location.search).get('epson')==='success'){
   epsonDiag('success-return');
   let d=null;try{d=JSON.parse(sessionStorage.getItem('bechefaa_epson_diag')||'null')}catch(e){}
   const standalone=window.matchMedia&&window.matchMedia('(display-mode: standalone)').matches;
   status('ok','Epson : impression terminée • retour à la caisse');
 }
 if(new URLSearchParams(window.location.search).get('epson')==='error')status('err','Epson : impression non confirmée. Vérifiez l’imprimante avant de relancer.');
 if(new URLSearchParams(window.location.search).has('epson')){
   getConfig().then(c=>{if(!verifiedPort(c))installDirectSetup(c);}).catch(()=>{});
 }else testConnection();
})();
</script>'''
        html = html.replace("</body>", addon + "</body>")
        response.set_data(html)
        response.content_length = len(response.get_data())
        return response






