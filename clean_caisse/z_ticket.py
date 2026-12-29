"""Ticket thermique d'une clôture Z : lecture seule de l'archive, sans recalcul."""
from datetime import date, datetime
from decimal import Decimal
from textwrap import wrap
from zoneinfo import ZoneInfo

from flask import abort, make_response, render_template_string, request, url_for

from .epson_epos_network_phase6 import _assistant_print_url, _line, _money

WIDTH = 42
PARIS = ZoneInfo("Europe/Paris")


def _archive(conn, day):
    row = conn.execute("""
        SELECT id, business_date, closed_at, first_order_num, last_order_num, order_count,
               total_ht, tax_rate, tax_amount, total_ttc, payments_json
        FROM caisse_z_closures WHERE business_date=%s
    """, (day,)).fetchone()
    if not row:
        abort(404, "Pas de Z enregistré pour cette journée.")
    # Avant le rattachement du comptage espèces, seule la clôture existait.
    cash = None
    if conn.execute("SELECT to_regclass('caisse_z_cash_details') AS details").fetchone()["details"]:
        cash = conn.execute("""
            SELECT opening_amount, cash_sales, theoretical_amount, counted_amount, difference_amount
            FROM caisse_z_cash_details WHERE z_closure_id=%s
        """, (row["id"],)).fetchone()
    return row, cash


def _lines(row, cash):
    def pair(label, value):
        label = " ".join(str(label).split())
        for part in wrap(label, WIDTH) or [""]:
            if len(part) + len(value) + 1 <= WIDTH:
                yield part + value.rjust(WIDTH - len(part))
                return
            yield part
        yield value.rjust(WIDTH)

    def amount(label, value):
        return pair(label, _money(value))

    bar = "-" * WIDTH
    closed = datetime.fromtimestamp(row["closed_at"] / 1000, PARIS)
    yield "BÉCHÉFAA".center(WIDTH)
    yield f"Z DE CAISSE N° {row['id']}".center(WIDTH)
    yield bar
    yield from pair("Journée", date.fromisoformat(row["business_date"]).strftime("%d/%m/%Y"))
    yield from pair("Clôturé le", closed.strftime("%d/%m/%Y %H:%M:%S"))
    yield from pair("Commandes", str(row["order_count"]))
    if row["first_order_num"] is not None and row["last_order_num"] is not None:
        yield from pair("N° de commande", f"{row['first_order_num']} à {row['last_order_num']}")
    yield bar
    yield from amount("Total HT", row["total_ht"])
    rate = format(Decimal(str(row["tax_rate"])).normalize(), "f").replace(".", ",")
    yield from amount("TVA " + rate + " %", row["tax_amount"])
    yield from amount("TOTAL TTC", row["total_ttc"])
    if row["payments_json"]:
        yield bar
        yield "MODES DE RÈGLEMENT"
        for label, value in sorted(row["payments_json"].items()):
            yield from amount(label, value)
    if cash:
        yield bar
        yield "CONTRÔLE ESPÈCES"
        for label, key in (("Fond de caisse", "opening_amount"), ("Ventes espèces", "cash_sales"),
                           ("Espèces théoriques", "theoretical_amount"), ("Espèces comptées", "counted_amount"),
                           ("Écart", "difference_amount")):
            yield from amount(label, cash[key])
    yield bar


def _xml(lines):
    return ('<?xml version="1.0" encoding="UTF-8"?>'
            '<epos-print xmlns="http://www.epson-pos.com/schemas/2011/03/epos-print">'
            '<text align="left" font="font_a" width="1" height="1" emphasized="false"/>'
            + "".join(_line(line) for line in lines)
            + '<feed line="3"/><cut type="feed"/></epos-print>')


_PREVIEW = """<!doctype html><html lang="fr"><head>
<meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Ticket Z n° {{ number }} — {{ day }}</title>
<style>
body{margin:0;padding:64px 8px 24px;font:16px Arial,sans-serif;background:#eef2f6}
main{width:min(100%,410px);margin:auto;text-align:center}
pre{background:white;color:black;padding:18px 0;font:clamp(10px,3.55vw,14px)/1.45 monospace;
box-shadow:0 6px 24px #1421351a;border-radius:6px;display:inline-block;width:100%;margin:12px 0}
a,button{box-sizing:border-box;display:block;padding:14px;width:100%;margin-bottom:10px;
font:bold 16px Arial,sans-serif;border:0;border-radius:10px;color:#fff;text-decoration:none;background:#16365e;cursor:pointer}
.epson{background:#11634e}footer a{color:#16365e;background:transparent}
@media print{
  @page{margin:0}
  body{padding:0;background:white}
  nav,header,footer,.admin-global-nav-phase6{display:none!important}
  main{width:100%;max-width:none;margin:0}
  pre{display:block;width:72mm;max-width:100%;font:7.6pt/1.26 monospace;margin:0 auto;
      padding:3mm 0;box-shadow:none;border-radius:0;break-inside:avoid}
}
</style></head><body><main>
<header>
{% if result=='error' %}<p role="alert">Erreur Epson. Vérifie l’imprimante avant de réessayer.</p>{% endif %}
<a class="epson" href="{{ assistant }}">Imprimer avec Epson</a>
<button type="button" onclick="window.print()">Imprimer depuis le navigateur</button>
</header>
<pre>{{ ticket }}</pre>
<footer><a href="/caisse/z/archive">Archives Z</a><a href="/caisse/z">Z du jour</a></footer>
</main></body></html>"""


def register_z_ticket(app, db):
    @app.get("/caisse/z/ticket/<day>")
    def z_ticket(day):
        try:
            if date.fromisoformat(day).isoformat() != day:
                abort(404)
        except ValueError:
            abort(404)
        with db() as conn:
            row, cash = _archive(conn, day)
        lines = list(_lines(row, cash))
        # Pas d'impression automatique : même le retour Epson ne fait que relire le ticket.
        assistant = _assistant_print_url(_xml(lines), url_for("z_ticket", day=day))
        response = make_response(render_template_string(
            _PREVIEW, number=row["id"], day=day, assistant=assistant,
            ticket="\n".join(lines), result=request.args.get("epson"),
        ))
        response.headers["Cache-Control"] = "private, no-store"
        return response
