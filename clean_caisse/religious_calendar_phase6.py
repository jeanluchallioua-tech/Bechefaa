"""Calendrier religieux et fermetures exceptionnelles BÉCHÉFAA — Phase 6.

- Import Hebcal par année hébraïque (Paris / diaspora)
- Conservation des événements sources pour contrôle humain
- Fermetures exceptionnelles validées séparément
- Drapeaux prêts pour Site / Deliveroo / Uber Eats

Aucune fermeture n'est activée automatiquement lors d'un import Hebcal.
"""
import hashlib
import json
import urllib.parse
import urllib.request
import unicodedata
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import click
from flask import Response, current_app, jsonify, request, session

from .deliveroo_weekly_hours import weekly_opening_hours

TZ = ZoneInfo("Europe/Paris")
HEBCAL_GEONAME_ID = "2988507"  # Paris
DEFAULT_HEBREW_YEAR = 5787
FRENCH_WEEKDAYS = ("lundi","mardi","mercredi","jeudi","vendredi","samedi","dimanche")
FRENCH_MONTHS = ("janvier","février","mars","avril","mai","juin","juillet","août","septembre","octobre","novembre","décembre")

def _fr_date(dt):
    local = dt.astimezone(TZ)
    return f"{FRENCH_WEEKDAYS[local.weekday()]} {local.day} {FRENCH_MONTHS[local.month-1]} {local.year}"



def register_religious_calendar_phase6(app, db):
    def ensure_tables(conn):
        conn.execute("""CREATE TABLE IF NOT EXISTS caisse_hebrew_calendar_events(
            event_key TEXT PRIMARY KEY,
            hebrew_year INTEGER NOT NULL,
            title TEXT,
            hebrew_title TEXT,
            category TEXT,
            subcat TEXT,
            starts_at TIMESTAMPTZ,
            raw_json JSONB NOT NULL,
            imported_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        )""")
        conn.execute("""CREATE TABLE IF NOT EXISTS caisse_exceptional_closures(
            id BIGSERIAL PRIMARY KEY,
            name TEXT NOT NULL,
            starts_at TIMESTAMPTZ NOT NULL,
            ends_at TIMESTAMPTZ NOT NULL,
            source TEXT NOT NULL DEFAULT 'MANUAL',
            hebrew_year INTEGER,
            site_enabled BOOLEAN NOT NULL DEFAULT TRUE,
            deliveroo_enabled BOOLEAN NOT NULL DEFAULT TRUE,
            uber_enabled BOOLEAN NOT NULL DEFAULT TRUE,
            active BOOLEAN NOT NULL DEFAULT TRUE,
            notes TEXT,
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        )""")
        conn.execute("""CREATE TABLE IF NOT EXISTS caisse_religious_hours_overrides(
            event_key TEXT PRIMARY KEY,
            hours_json JSONB NOT NULL,
            updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        )""")
        conn.execute("""CREATE INDEX IF NOT EXISTS idx_exceptional_closures_window
            ON caisse_exceptional_closures(active, starts_at, ends_at)""")

    def fetch_hebcal(year):
        params = {
            "v": "1",
            "cfg": "json",
            "year": str(int(year)),
            "yt": "H",
            "i": "off",          # diaspora
            "maj": "on",        # fêtes majeures
            "min": "on",        # fêtes mineures
            "mf": "on",         # jeûnes mineurs
            "mod": "on",        # fêtes modernes
            "nx": "on",         # Roch Hodech
            "c": "on",          # allumage des bougies
            "M": "on",          # havdalah / tombée de la nuit
            "geo": "geoname",
            "geonameid": HEBCAL_GEONAME_ID,
            "lg": "fr",
        }
        url = "https://www.hebcal.com/hebcal?" + urllib.parse.urlencode(params)
        req = urllib.request.Request(
            url,
            headers={
                "Accept": "application/json",
                "User-Agent": "Bechefaa-Religious-Calendar/1.0",
            },
        )
        with urllib.request.urlopen(req, timeout=20) as resp:
            return json.loads(resp.read().decode("utf-8"))

    def parse_dt(value):
        text = str(value or "").strip()
        if not text:
            return None
        try:
            if "T" in text:
                return datetime.fromisoformat(text.replace("Z", "+00:00"))
            # Les fêtes Hebcal peuvent être renvoyées comme simple date YYYY-MM-DD.
            # On les positionne à midi local pour préserver correctement le jour civil.
            return datetime.fromisoformat(text).replace(hour=12, tzinfo=TZ)
        except Exception:
            return None

    def import_year(year):
        data = fetch_hebcal(year)
        items = data.get("items") if isinstance(data, dict) else []
        items = items if isinstance(items, list) else []
        kept = []
        for idx, item in enumerate(items):
            if not isinstance(item, dict):
                continue
            category = str(item.get("category") or "")
            if category not in {"holiday", "candles", "havdalah"}:
                continue
            starts_at = parse_dt(item.get("date"))
            key_src = "|".join([
                str(year),
                category,
                str(item.get("title") or ""),
                str(item.get("date") or ""),
                str(idx),
            ])
            # Stable enough across a re-import while avoiding extra dependencies.
            import hashlib
            event_key = hashlib.sha1(key_src.encode("utf-8")).hexdigest()
            kept.append((event_key, item, starts_at))

        with db() as conn:
            with conn.transaction():
                ensure_tables(conn)
                for event_key, item, starts_at in kept:
                    conn.execute("""INSERT INTO caisse_hebrew_calendar_events
                        (event_key,hebrew_year,title,hebrew_title,category,subcat,starts_at,raw_json,imported_at)
                        VALUES(%s,%s,%s,%s,%s,%s,%s,%s::jsonb,NOW())
                        ON CONFLICT(event_key) DO UPDATE SET
                            title=EXCLUDED.title,
                            hebrew_title=EXCLUDED.hebrew_title,
                            category=EXCLUDED.category,
                            subcat=EXCLUDED.subcat,
                            starts_at=EXCLUDED.starts_at,
                            raw_json=EXCLUDED.raw_json,
                            imported_at=NOW()
                    """, (
                        event_key,
                        int(year),
                        str(item.get("title") or ""),
                        str(item.get("hebrew") or ""),
                        str(item.get("category") or ""),
                        str(item.get("subcat") or ""),
                        starts_at,
                        json.dumps(item, ensure_ascii=False),
                    ))
        return len(kept), data.get("location") if isinstance(data, dict) else None, len(items)

    def _site_hours_config():
        try:
            with db() as conn:
                row = conn.execute(
                    "SELECT config_json FROM caisse_site_order_hours WHERE id=1"
                ).fetchone()
            if not row:
                return None
            raw = row["config_json"]
            return raw if isinstance(raw, dict) else json.loads(raw)
        except Exception:
            return None

    def _floor_half_hour(dt):
        local = dt.astimezone(TZ).replace(second=0, microsecond=0)
        minute = 30 if local.minute >= 30 else 0
        return local.replace(minute=minute)

    def _pre_shabbat_closure(start_dt):
        # Règle BÉCHÉFAA :
        # 1) calcul religieux = entrée - 2h30, arrondi à la demi-heure inférieure ;
        # 2) ne jamais dépasser la fermeture habituelle du dernier service avant l'entrée ;
        # 3) dernière commande = 30 min avant la fermeture retenue.
        local_start = start_dt.astimezone(TZ)
        special_close = _floor_half_hour(local_start - timedelta(hours=2, minutes=30))

        cfg = _site_hours_config() or {}
        days = cfg.get("days") or {}
        day_keys = ("monday","tuesday","wednesday","thursday","friday","saturday","sunday")
        day_cfg = days.get(day_keys[local_start.weekday()]) or {}
        normal_close = None

        event_minutes = local_start.hour * 60 + local_start.minute
        for pair in (day_cfg.get("slots") or []):
            if not isinstance(pair, (list, tuple)) or len(pair) < 2:
                continue
            try:
                sh, sm = map(int, str(pair[0]).split(":"))
                eh, em = map(int, str(pair[1]).split(":"))
            except Exception:
                continue
            start_minutes = sh * 60 + sm
            end_minutes = eh * 60 + em
            if start_minutes < event_minutes and end_minutes <= event_minutes:
                candidate = local_start.replace(hour=eh, minute=em, second=0, microsecond=0)
                if normal_close is None or candidate > normal_close:
                    normal_close = candidate

        close_dt = special_close
        if normal_close is not None and normal_close < close_dt:
            close_dt = normal_close

        last_order_dt = close_dt - timedelta(minutes=30)
        return {
            "restaurant_closes": close_dt.strftime("%H:%M"),
            "last_order": last_order_dt.strftime("%H:%M"),
            "cutoff_minutes": 30,
            "holiday_entry": local_start.strftime("%H:%M"),
            "normal_close": normal_close.strftime("%H:%M") if normal_close else None,
            "special_close": special_close.strftime("%H:%M"),
            "rule": "EARLIEST_OF_NORMAL_OR_ENTRY_MINUS_2H30",
        }

    def _service_rule_preview(event_row):
        starts_at = event_row.get("starts_at")
        category = str(event_row.get("category") or "")
        if category != "candles" or not starts_at:
            return None
        preview = _pre_shabbat_closure(starts_at)
        preview["explanation"] = (
            f"Entrée à {preview['holiday_entry']} : fermeture calculée à "
            f"{preview['restaurant_closes']}, dernière commande à {preview['last_order']}."
        )
        return preview

    def _fold_text(value):
        text = unicodedata.normalize("NFKD", str(value or ""))
        text = "".join(ch for ch in text if not unicodedata.combining(ch))
        return text.lower()

    def _simplify_holiday_title(title):
        raw = str(title or "").strip()
        low = raw.lower()
        if "pesach" in low or "pessa" in low or "pessah" in low:
            # Hebcal distingue plusieurs jours; pour l'exploitation on garde
            # uniquement les deux blocs de fermeture de Pessa'h.
            if any(token in low for token in ("vii", "viii", "7", "8", "seventh", "eighth")):
                return "Pessa’h 2"
            return "Pessa’h 1"
        return raw

    def _ceil_quarter(dt):
        local = dt.astimezone(TZ).replace(second=0, microsecond=0)
        remainder = local.minute % 15
        if remainder:
            local += timedelta(minutes=15 - remainder)
        return local

    def _shabbat_reopening(exit_dt):
        # Règle BÉCHÉFAA : sortie + 30 min, arrondie au quart d'heure supérieur.
        opening = _ceil_quarter(exit_dt + timedelta(minutes=30))
        ordering = opening + timedelta(minutes=15)
        service_end = opening.replace(hour=23, minute=0, second=0, microsecond=0)
        if service_end <= opening:
            service_end = opening + timedelta(hours=2, minutes=45)
        return {
            "opening_at": opening.isoformat(),
            "opening_date": _fr_date(opening),
            "opening_time": opening.strftime("%H:%M"),
            "ordering_at": ordering.isoformat(),
            "ordering_date": _fr_date(ordering),
            "ordering_time": ordering.strftime("%H:%M"),
            "service_end_at": service_end.isoformat(),
            "service_end_time": service_end.strftime("%H:%M"),
        }

    def _next_order_resume(after_dt):
        cfg = _site_hours_config() or {}
        days = cfg.get("days") or {}
        day_keys = ("monday","tuesday","wednesday","thursday","friday","saturday","sunday")
        local = after_dt.astimezone(TZ)
        for offset in range(0, 8):
            candidate_date = local.date() + timedelta(days=offset)
            day_key = day_keys[candidate_date.weekday()]
            day_cfg = days.get(day_key) or {}
            if not day_cfg.get("enabled"):
                continue
            slots = day_cfg.get("slots") or []
            for pair in slots:
                if not isinstance(pair, (list, tuple)) or len(pair) < 2:
                    continue
                try:
                    hh, mm = map(int, str(pair[0]).split(":"))
                    candidate = datetime(
                        candidate_date.year, candidate_date.month, candidate_date.day,
                        hh, mm, tzinfo=TZ
                    )
                except Exception:
                    continue
                if candidate > local:
                    return {
                        "at": candidate.isoformat(),
                        "date": _fr_date(candidate),
                        "time": candidate.strftime("%H:%M"),
                    }
        return None

    def _operational_periods(events, load_saved=True, strict=False, reference_date=None, channel="site"):
        """Transforme les événements Hebcal en périodes lisibles pour le restaurant."""
        rows = [dict(x) for x in events]
        rows.sort(key=lambda x: x.get("starts_at") or datetime.max.replace(tzinfo=TZ))

        hidden_titles = (
            "Rosh Chodesh", "Roch H", "Hanukkah", "Chanukah", "Hanoucca", "H̲anoucca",
            "Yom HaAliyah", "Yom Ha’Alyah", "Yom Ha'Aliyah", "Yom ha’Alyah", "Yom ha'Aliyah",
            "Selichot", "Selihot", "Seli'hot", "Selihoth"
        )
        candles = [x for x in rows if str(x.get("category") or "") == "candles" and x.get("starts_at")]
        havdalahs = [x for x in rows if str(x.get("category") or "") == "havdalah" and x.get("starts_at")]
        holidays = [
            x for x in rows
            if str(x.get("category") or "") == "holiday"
            and x.get("starts_at")
            and not any(_fold_text(h) in _fold_text(x.get("title") or "") for h in hidden_titles)
            and not any(token in _fold_text(x.get("title") or "") for token in ("hanoukah","hanukkah","chanukah","hanoucca"))
        ]

        periods = []
        used_havdalah = set()
        covered_until = None
        for candle in candles:
            start = candle["starts_at"]
            if covered_until and start <= covered_until:
                continue
            end = None
            end_index = None
            for idx, hv in enumerate(havdalahs):
                if idx in used_havdalah:
                    continue
                if hv["starts_at"] > start:
                    end = hv["starts_at"]
                    end_index = idx
                    break
            if not end:
                continue

            in_window = []
            for h in holidays:
                hs = h["starts_at"]
                # Fête datée pendant la période, ou le jour civil suivant l'entrée.
                if start.date() <= hs.astimezone(TZ).date() <= end.astimezone(TZ).date():
                    title = _simplify_holiday_title(h.get("title"))
                    if title and title not in in_window:
                        in_window.append(title)

            # Écarter les libellés de Hol Hamoed / Hoshana Rabba du titre opérationnel.
            significant = [
                t for t in in_window
                if "CH" not in t.upper()
                and "HOSHANA" not in t.upper()
                and "HOCHAN" not in t.upper()
                and "SUKKOT VII" not in t.upper()
                and "SOUKKOT VII" not in t.upper()
            ]
            is_holiday = bool(significant)
            if is_holiday:
                # Les deux jours diaspora consécutifs restent une seule fermeture.
                name = " / ".join(significant)
            else:
                name = "Chabbat"

            preview = _service_rule_preview(candle)
            if not preview:
                preview = _pre_shabbat_closure(start)
            shabbat_reopen = _shabbat_reopening(end) if not is_holiday else None
            resume = shabbat_reopen or _next_order_resume(end)
            periods.append({
                "event_key": candle["event_key"],
                "type": "holiday" if is_holiday else "shabbat",
                "name": name,
                "entry_at": start.isoformat(),
                "exit_at": end.isoformat(),
                "entry_date": _fr_date(start),
                "entry_time": start.astimezone(TZ).strftime("%H:%M"),
                "exit_date": _fr_date(end),
                "exit_time": end.astimezone(TZ).strftime("%H:%M"),
                "closure_time": preview.get("restaurant_closes") if preview else None,
                "last_order": preview.get("last_order") if preview else None,
                "resume_at": (resume.get("ordering_at") if shabbat_reopen else resume.get("at")) if resume else None,
                "resume_date": (resume.get("ordering_date") if shabbat_reopen else resume.get("date")) if resume else None,
                "resume_time": (resume.get("ordering_time") if shabbat_reopen else resume.get("time")) if resume else None,
                "restaurant_reopen_date": shabbat_reopen.get("opening_date") if shabbat_reopen else None,
                "restaurant_reopen_time": shabbat_reopen.get("opening_time") if shabbat_reopen else None,
                "service_end_time": shabbat_reopen.get("service_end_time") if shabbat_reopen else None,
                "deliveroo_rule": "Fermé chaque Chabbat" if not is_holiday else "Fermeture exceptionnelle",
                "uber_rule": "Fermé chaque Chabbat" if not is_holiday else "Fermeture exceptionnelle",
            })
            if end_index is not None:
                used_havdalah.add(end_index)
            covered_until = end

        overrides = []
        if load_saved:
            with db() as conn:
                with conn.transaction():
                    if not strict: ensure_tables(conn)
                    overrides = conn.execute("SELECT event_key,hours_json FROM caisse_religious_hours_overrides").fetchall()
        saved = {r["event_key"]: r["hours_json"] if isinstance(r["hours_json"], dict) else json.loads(r["hours_json"]) for r in overrides}
        for p in periods:
            site_custom = saved.get(p["event_key"], {})
            deliveroo_custom = saved.get("deliveroo:" + p["event_key"], {})
            p["deliveroo_hours"] = {**{k: p.get(k) for k in ("closure_time", "last_order", "resume_at", "restaurant_reopen_time", "service_end_time")}, **site_custom, **deliveroo_custom}
            p["deliveroo_custom_hours"] = deliveroo_custom
            custom = {**site_custom, **deliveroo_custom} if channel == "deliveroo" else site_custom
            p["automatic_hours"] = {k: p.get(k) for k in ("closure_time", "last_order", "resume_at", "restaurant_reopen_time", "service_end_time")}
            p["custom_hours"] = custom
            p.update(custom)
            if p.get("resume_at"):
                resume = datetime.fromisoformat(p["resume_at"]).astimezone(TZ)
                p["resume_date"] = _fr_date(resume)
                p["resume_time"] = resume.strftime("%H:%M")
            if p.get("restaurant_reopen_time") and p.get("resume_at"):
                p["restaurant_reopen_date"] = p["resume_date"]

        today = reference_date or datetime.now(TZ).date()
        periods = [
            p for p in periods
            if datetime.fromisoformat(p["exit_at"]).astimezone(TZ).date() >= today
        ]
        return periods

    def automatic_site_order_override(now=None, strict=False, channel="site", service_mode="delivery"):
        """Décision automatique du calendrier pour la prise de commandes du site.

        - ferme plus tôt avant Chabbat / fête à partir de la dernière commande calculée ;
        - maintient la fermeture pendant toute la période religieuse ;
        - ouvre exceptionnellement le samedi soir après Chabbat à l'heure de reprise calculée ;
        - ne remplace jamais les horaires hebdomadaires en dehors de ces exceptions.
        """
        now = (now or datetime.now(TZ)).astimezone(TZ)
        try:
            with db() as conn:
                if not strict: ensure_tables(conn)
                events = conn.execute("""SELECT event_key,hebrew_year,title,hebrew_title,category,subcat,starts_at
                    FROM caisse_hebrew_calendar_events
                    WHERE starts_at >= %s AND starts_at <= %s
                    ORDER BY starts_at NULLS LAST, title
                """, (now - timedelta(days=8), now + timedelta(days=45))).fetchall()

            if strict:
                candles=[row for row in events if row['category']=='candles' and row['starts_at'] and now-timedelta(days=8)<=row['starts_at']<=now+timedelta(days=8)]
                exits=[row['starts_at'] for row in events if row['category']=='havdalah' and row['starts_at']]
                if not candles or not any(candle['starts_at']>=now for candle in candles) or any(not any(exit_at>candle['starts_at'] for exit_at in exits) for candle in candles):
                    raise ValueError("Calendrier Fêtes et Chabbat incomplet")
            periods = _operational_periods(events,strict=strict,reference_date=now.date() if strict else None,channel=channel)
            cfg = _site_hours_config() or {}
            if strict and not cfg: raise ValueError("Horaires du calendrier absents")
            cutoff = int(cfg.get("cutoff_minutes", 30)) if channel == "site" and service_mode != "pickup" else 0

            for p in periods:
                entry = datetime.fromisoformat(p["entry_at"]).astimezone(TZ)
                resume = datetime.fromisoformat(p["resume_at"]).astimezone(TZ) if p.get("resume_at") else None

                # Pickup remains available until the restaurant closes; explicit
                # Deliveroo calendar last-order overrides retain their priority.
                stop_time = p.get("closure_time") if channel == "site" and service_mode == "pickup" else p.get("last_order")
                if stop_time:
                    hh, mm = map(int, stop_time.split(":"))
                    order_stop = entry.replace(hour=hh, minute=mm, second=0, microsecond=0)
                else:
                    order_stop = entry

                if order_stop <= now and (resume is None or now < resume):
                    return {
                        "mode": "closed",
                        "source": "RELIGIOUS_CALENDAR",
                        "type": p.get("type"),
                        "name": p.get("name"),
                        "order_stop_at": order_stop.isoformat(),
                        "restaurant_closes": p.get("closure_time"),
                        "last_order": p.get("last_order"),
                        "resume_at": resume.isoformat() if resume else None,
                        "resume_date": p.get("resume_date"),
                        "resume_time": p.get("resume_time"),
                    }

                # Le samedi reste fermé dans le planning hebdomadaire.
                # Après un Chabbat normal, le calendrier crée donc une ouverture
                # exceptionnelle pour les commandes entre la reprise et la fin
                # de service moins le délai habituel.
                if p.get("type") == "shabbat" and resume and now >= resume and p.get("service_end_time"):
                    eh, em = map(int, p["service_end_time"].split(":"))
                    service_end = resume.replace(hour=eh, minute=em, second=0, microsecond=0)
                    if service_end <= resume:
                        service_end += timedelta(days=1)
                    order_end = service_end - timedelta(minutes=cutoff)
                    if resume <= now < order_end:
                        return {
                            "mode": "open",
                            "source": "RELIGIOUS_CALENDAR",
                            "type": "shabbat",
                            "name": p.get("name"),
                            "resume_at": resume.isoformat(),
                            "resume_date": p.get("resume_date"),
                            "resume_time": p.get("resume_time"),
                            "service_end_at": service_end.isoformat(),
                            "service_end_time": p.get("service_end_time"),
                            "order_end_at": order_end.isoformat(),
                            "order_end_time": order_end.strftime("%H:%M"),
                        }
                    if order_end <= now < service_end:
                        return {
                            "mode": "closed",
                            "source": "RELIGIOUS_CALENDAR",
                            "type": "shabbat",
                            "name": p.get("name"),
                            "reason": "Fin des commandes avant fermeture du service",
                            "service_end_at": service_end.isoformat(),
                            "service_end_time": p.get("service_end_time"),
                            "order_end_at": order_end.isoformat(),
                            "order_end_time": order_end.strftime("%H:%M"),
                        }
            return None
        except Exception:
            if strict: raise
            return None

    # Décision dynamique utilisée par le moteur central des horaires du site.
    app.config["BECHEFAA_SITE_ORDER_CALENDAR_OVERRIDE"] = automatic_site_order_override

    def active_site_closure(now=None, channel="site", strict=False):
        now = now or datetime.now(TZ)
        try:
            with db() as conn:
                if not strict: ensure_tables(conn)
                column={"site":"site_enabled","deliveroo":"deliveroo_enabled","uber":"uber_enabled"}[channel]
                row = conn.execute(f"""SELECT id,name,starts_at,ends_at,source,notes
                    FROM caisse_exceptional_closures
                    WHERE active=TRUE AND {column}=TRUE
                      AND starts_at <= %s AND ends_at > %s
                    ORDER BY starts_at ASC LIMIT 1
                """, (now, now)).fetchone()
                conn.commit()
            if not row:
                return None
            return {
                "id": row["id"],
                "name": row["name"],
                "starts_at": row["starts_at"].isoformat(),
                "ends_at": row["ends_at"].isoformat(),
                "source": row["source"],
                "notes": row["notes"],
            }
        except Exception:
            if strict: raise
            return None

    # Utilisable par le module d'horaires sans import circulaire.
    app.config["BECHEFAA_ACTIVE_SITE_CLOSURE"] = active_site_closure

    @app.get("/api/public/exceptional-closure")
    def public_exceptional_closure():
        closure = active_site_closure()
        return jsonify({"ok": True, "closed": bool(closure), "closure": closure})

    @app.route("/api/admin/religious-calendar", methods=["GET", "POST"])
    def religious_calendar_get():
        publishing = request.method == "POST"
        if publishing and (not request.is_json or request.headers.get("Origin") != "https://caisse.bechefaa.fr"
                           or session.get("caisse_auth") is not True):
            return jsonify(ok=False, error="Session administrateur requise."), 403
        year = int(request.args.get("hebrew_year") or DEFAULT_HEBREW_YEAR)
        with db() as conn:
            with conn.transaction():
                ensure_tables(conn)
                events = conn.execute("""SELECT event_key,hebrew_year,title,hebrew_title,category,subcat,starts_at
                    FROM caisse_hebrew_calendar_events
                    WHERE hebrew_year=%s
                    ORDER BY starts_at NULLS LAST, title
                """, (year,)).fetchall()
                closures = conn.execute("""SELECT id,name,starts_at,ends_at,source,hebrew_year,
                    site_enabled,deliveroo_enabled,uber_enabled,active,notes
                    FROM caisse_exceptional_closures
                    WHERE hebrew_year=%s OR hebrew_year IS NULL
                    ORDER BY starts_at
                """, (year,)).fetchall()
        week = request.args.get("deliveroo_week")
        if publishing and not week:
            return jsonify(ok=False, error="Semaine requise."), 400
        if week:
            try:
                monday = date.fromisoformat(week)
                hours = deliveroo_week_hours(monday, events, closures)
            except (TypeError, KeyError, ValueError) as exc:
                return jsonify(ok=False, error=str(exc)), 422
            if publishing:
                payload = request.get_json(silent=True)
                if not isinstance(payload, dict) or payload.get("opening_hours") != hours:
                    return jsonify(ok=False, error="Les horaires ont changé. Recalculez l’aperçu."), 409
                return publish_deliveroo_hours(monday, hours)
            return jsonify(ok=True, monday=monday.isoformat(), opening_hours=hours, calls_deliveroo=False)
        return jsonify({
            "ok": True,
            "timezone": "Europe/Paris",
            "location": "Paris, France",
            "hebrew_year": year,
            "periods": _operational_periods(events),
            "events": [{
                **dict(x),
                "starts_at": x["starts_at"].isoformat() if x.get("starts_at") else None,
                "service_rule_preview": _service_rule_preview(dict(x)),
            } for x in events],
            "closures": [{
                **dict(x),
                "starts_at": x["starts_at"].isoformat(),
                "ends_at": x["ends_at"].isoformat(),
            } for x in closures],
        })

    def deliveroo_week_hours(monday, events, closures):
        config = _site_hours_config()
        if not config:
            raise ValueError("Horaires habituels indisponibles.")
        periods = _operational_periods(events, strict=True, reference_date=monday - timedelta(days=7))
        week_end = monday + timedelta(days=7)
        if not any(monday <= date.fromisoformat(p["entry_at"][:10]) < week_end for p in periods):
            raise ValueError("Calendrier incomplet pour cette semaine.")
        relevant_periods = [p for p in periods if date.fromisoformat(p["entry_at"][:10]) < week_end]
        return weekly_opening_hours(monday, config["days"], relevant_periods, closures)

    def deliveroo_admin(conn):
        from .security_pin_phase44 import COOKIE_NAME

        if session.get("caisse_auth") is not True:
            return False
        return bool(conn.execute("""SELECT 1 FROM caisse_security_sessions s
            JOIN caisse_security_users u ON u.user_key=s.user_key
            WHERE s.token=%s AND s.user_key='ADMIN' AND u.pin_hash <> ''
            AND s.expires_at > EXTRACT(EPOCH FROM NOW()) * 1000""",
            (request.cookies.get(COOKIE_NAME, ""),)).fetchone())

    def sync_current_deliveroo_week():
        today = datetime.now(TZ).date()
        monday = today - timedelta(days=today.weekday())
        start = datetime.combine(monday - timedelta(days=7), datetime.min.time(), TZ)
        end = datetime.combine(monday + timedelta(days=17), datetime.min.time(), TZ)
        with db() as conn:
            events = conn.execute("""SELECT event_key,hebrew_year,title,hebrew_title,category,subcat,starts_at
                FROM caisse_hebrew_calendar_events WHERE starts_at >= %s AND starts_at < %s
                ORDER BY starts_at, title""", (start, end)).fetchall()
            closures = conn.execute("""SELECT starts_at,ends_at,active,deliveroo_enabled
                FROM caisse_exceptional_closures
                WHERE active AND deliveroo_enabled AND starts_at < %s AND ends_at > %s""",
                (end, start)).fetchall()
        hours = deliveroo_week_hours(monday, events, [
            {**dict(row), "starts_at": row["starts_at"].isoformat(), "ends_at": row["ends_at"].isoformat()}
            for row in closures
        ])
        response = app.make_response(publish_deliveroo_hours(monday, hours, automatic=True))
        return response.get_json()

    @app.cli.command("sync-deliveroo-hours")
    def sync_deliveroo_hours_command():
        if "BECHEFAA_DELIVEROO_MENU_TRANSPORT" not in app.config:
            return
        try:
            result = sync_current_deliveroo_week()
        except Exception as exc:
            raise click.ClickException("Calcul des horaires Deliveroo indisponible.") from exc
        if not result.get("ok"):
            raise click.ClickException(json.dumps(result, ensure_ascii=False))
        if not result.get("already_synced"):
            click.echo("Horaires Deliveroo enregistrés et relus.")

    def publish_deliveroo_hours(monday, hours, *, automatic=False):
        from .deliveroo_production_menu_phase6 import API_HOST, ProviderFailure, target

        today = datetime.now(TZ).date()
        if monday != today - timedelta(days=today.weekday()):
            return jsonify(ok=False, error="Seule la semaine en cours peut être publiée."), 409
        stage = "configuration"
        try:
            dest = target()
            if (dest["brand_id"], dest["site_id"]) != ("bechefaa-fr", "bechefaa-fontenay-01"):
                return jsonify(ok=False, error="Établissement Deliveroo inattendu."), 409
            client = current_app.config["BECHEFAA_DELIVEROO_MENU_TRANSPORT"]
            url = API_HOST + "/site/v1/brands/bechefaa-fr/sites/bechefaa-fontenay-01/opening_hours"
            with db() as conn, conn.transaction():
                if not automatic and not deliveroo_admin(conn):
                    return jsonify(ok=False, error="Ouvrez une session Administrateur dans la zone sécurité."), 403
                key = "deliveroo-hours-trial:bechefaa-fontenay-01"
                locked = conn.execute("SELECT pg_try_advisory_xact_lock(hashtext(%s)) AS locked",
                                      (key,)).fetchone()["locked"]
                if not locked:
                    return jsonify(ok=False, error="Une opération sur les horaires est en cours."), 409
                trial_table = conn.execute("SELECT to_regclass('deliveroo_hours_trial') AS name").fetchone()["name"]
                if trial_table and conn.execute("SELECT 1 FROM deliveroo_hours_trial WHERE id=1").fetchone():
                    return jsonify(ok=False, error="Une restauration de test est en attente."), 409
                stage = "suivi"
                fingerprint = hashlib.sha256(json.dumps(hours, sort_keys=True).encode()).hexdigest()
                conn.execute("""CREATE TABLE IF NOT EXISTS deliveroo_weekly_hours_sync (
                    id integer PRIMARY KEY, week_start date NOT NULL, fingerprint text NOT NULL
                )""")
                if automatic and conn.execute("""SELECT 1 FROM deliveroo_weekly_hours_sync
                    WHERE id=1 AND week_start=%s AND fingerprint=%s""", (monday, fingerprint)).fetchone():
                    return jsonify(ok=True, already_synced=True)
                stage = "lecture_initiale"
                token = client.token()
                previous = client.send(url, "GET", token=token)["opening_hours"]
                if previous != hours:
                    stage = "publication"
                    client.send(url, "POST", data=json.dumps({"opening_hours": hours}).encode(),
                                token=token, json_response=False)
                    stage = "verification"
                    current = client.send(url, "GET", token=token)["opening_hours"]
                    if current != hours:
                        return jsonify(ok=False, error="Les horaires envoyés diffèrent de la relecture Deliveroo.",
                                       stage=stage, opening_hours=current), 502
                conn.execute("""INSERT INTO deliveroo_weekly_hours_sync VALUES (1, %s, %s)
                    ON CONFLICT (id) DO UPDATE SET week_start=EXCLUDED.week_start,
                    fingerprint=EXCLUDED.fingerprint""", (monday, fingerprint))
                return jsonify(ok=True, message="Horaires enregistrés et relus chez Deliveroo.", opening_hours=hours)
        except ProviderFailure as exc:
            return jsonify(ok=False, error="Action Deliveroo non confirmée.", stage=stage,
                           provider_http_status=exc.status), 502
        except Exception:
            return jsonify(ok=False, error="Action Deliveroo non confirmée.", stage=stage), 502

    @app.put("/api/admin/religious-calendar/hours/<event_key>")
    def religious_hours_save(event_key):
        channel = request.args.get("channel", "site")
        if channel not in ("site", "deliveroo"):
            return jsonify(ok=False, error="Canal inconnu."), 400
        sync_enabled = "BECHEFAA_DELIVEROO_MENU_TRANSPORT" in app.config
        if sync_enabled:
            with db() as conn:
                if request.headers.get("Origin") != "https://caisse.bechefaa.fr" or not deliveroo_admin(conn):
                    return jsonify(ok=False, error="Ouvrez une session Administrateur dans la zone sécurité."), 403
        storage_key = ("deliveroo:" if channel == "deliveroo" else "") + event_key
        body = request.get_json(silent=True) or {}
        if not isinstance(body, dict):
            return jsonify(ok=False, error="Horaires invalides."), 400
        allowed = {"closure_time", "last_order", "resume_at", "restaurant_reopen_time", "service_end_time"}
        if set(body) - allowed:
            return jsonify(ok=False, error="Champ horaire inconnu."), 400
        hours = {}
        try:
            for key, value in body.items():
                if not value:
                    continue
                if key == "resume_at":
                    dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
                    dt = dt.replace(tzinfo=TZ) if dt.tzinfo is None else dt.astimezone(TZ)
                    hours[key] = dt.isoformat()
                else:
                    parsed = datetime.strptime(str(value), "%H:%M")
                    hours[key] = parsed.strftime("%H:%M")
        except (TypeError, ValueError):
            return jsonify(ok=False, error="Saisissez des horaires valides."), 400
        with db() as conn:
            with conn.transaction():
                ensure_tables(conn)
                event = conn.execute("SELECT starts_at FROM caisse_hebrew_calendar_events WHERE event_key=%s AND category='candles'", (event_key,)).fetchone()
                if not event:
                    return jsonify(ok=False, error="Période introuvable."), 404
                if hours:
                    events = conn.execute("""SELECT event_key,hebrew_year,title,hebrew_title,category,subcat,starts_at
                        FROM caisse_hebrew_calendar_events WHERE starts_at >= %s AND starts_at <= %s
                        ORDER BY starts_at""", (event["starts_at"] - timedelta(days=1), event["starts_at"] + timedelta(days=10))).fetchall()
                    # Validate against automatic defaults rather than previously saved values.
                    period = next((p for p in _operational_periods(events, load_saved=channel == "deliveroo") if p["event_key"] == event_key), None)
                    if not period:
                        return jsonify(ok=False, error="Période indisponible. Actualisez le calendrier."), 400
                    base_hours = {k: period.get(k) for k in allowed} if channel == "deliveroo" else period["automatic_hours"]
                    effective = {**base_hours, **hours}
                    if effective.get("last_order") and effective.get("closure_time") and effective["last_order"] > effective["closure_time"]:
                        return jsonify(ok=False, error="La dernière commande doit précéder la fermeture."), 400
                    if effective.get("closure_time") and effective["closure_time"] > datetime.fromisoformat(period["entry_at"]).astimezone(TZ).strftime("%H:%M"):
                        return jsonify(ok=False, error="La fermeture doit précéder l’entrée de Chabbat ou de fête."), 400
                    if effective.get("restaurant_reopen_time") and effective.get("resume_at") and effective["restaurant_reopen_time"] > datetime.fromisoformat(effective["resume_at"]).astimezone(TZ).strftime("%H:%M"):
                        return jsonify(ok=False, error="La reprise des commandes doit suivre la réouverture du restaurant."), 400
                    if effective.get("resume_at") and datetime.fromisoformat(effective["resume_at"]) < datetime.fromisoformat(period["exit_at"]):
                        return jsonify(ok=False, error="La reprise doit suivre la sortie de Chabbat ou de fête."), 400
                    conn.execute("""INSERT INTO caisse_religious_hours_overrides(event_key,hours_json)
                        VALUES(%s,%s::jsonb) ON CONFLICT(event_key) DO UPDATE
                        SET hours_json=EXCLUDED.hours_json,updated_at=NOW()""", (storage_key, json.dumps(hours)))
                else:
                    conn.execute("DELETE FROM caisse_religious_hours_overrides WHERE event_key=%s", (storage_key,))
        if sync_enabled:
            try:
                sync_result = sync_current_deliveroo_week()
            except Exception:
                sync_result = {"ok": False}
            return jsonify(ok=True, deliveroo_sync=sync_result)
        return jsonify(ok=True)

    @app.post("/api/admin/religious-calendar/import")
    def religious_calendar_import():
        body = request.get_json(silent=True) or {}
        year = int(body.get("hebrew_year") or DEFAULT_HEBREW_YEAR)
        try:
            count, location, received = import_year(year)
            return jsonify({
                "ok": True,
                "hebrew_year": year,
                "events_received": received,
                "events_imported": count,
                "location": location,
                "message": "Événements Hebcal importés sans activer de fermeture automatiquement.",
            })
        except Exception as exc:
            return jsonify({"ok": False, "error": str(exc)}), 502

    @app.post("/api/admin/exceptional-closures")
    def exceptional_closure_create():
        body = request.get_json(silent=True) or {}
        name = str(body.get("name") or "").strip()
        try:
            starts_at = datetime.fromisoformat(str(body.get("starts_at") or "").replace("Z", "+00:00"))
            ends_at = datetime.fromisoformat(str(body.get("ends_at") or "").replace("Z", "+00:00"))
        except Exception:
            return jsonify({"ok": False, "error": "Dates de fermeture invalides."}), 400
        if not name or ends_at <= starts_at:
            return jsonify({"ok": False, "error": "Nom ou plage de fermeture invalide."}), 400

        with db() as conn:
            with conn.transaction():
                ensure_tables(conn)
                row = conn.execute("""INSERT INTO caisse_exceptional_closures
                    (name,starts_at,ends_at,source,hebrew_year,site_enabled,
                     deliveroo_enabled,uber_enabled,active,notes)
                    VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
                    RETURNING id
                """, (
                    name, starts_at, ends_at,
                    str(body.get("source") or "MANUAL"),
                    body.get("hebrew_year"),
                    bool(body.get("site_enabled", True)),
                    bool(body.get("deliveroo_enabled", True)),
                    bool(body.get("uber_enabled", True)),
                    bool(body.get("active", True)),
                    str(body.get("notes") or ""),
                )).fetchone()
        return jsonify({"ok": True, "id": row["id"]})

    @app.get("/administration/calendrier-religieux")
    def religious_calendar_page():
        return Response("""<!doctype html><html lang="fr"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>BÉCHÉFAA • Calendrier religieux</title>
<style>*{box-sizing:border-box}body{margin:0;background:#f3f8ff;font-family:Arial;color:#0b1f3a}.top{background:#0038b8;color:#fff;padding:16px 22px;border-bottom:4px solid #fff;box-shadow:0 3px 14px #0038b822}.w{max-width:1500px;margin:28px auto;padding:18px}.box{background:#fff;border:1px solid #d6e5ff;border-radius:16px;padding:22px;margin-bottom:18px;box-shadow:0 6px 22px #0038b812}button,input{min-height:44px;border-radius:9px;border:1px solid #8db5ff;padding:8px}button{background:#0038b8;color:#fff;font-weight:800;cursor:pointer}button:hover{background:#0057d9}.row{padding:9px 0;border-bottom:1px solid #eee}.muted{color:#4c6693}.planning-head,.planning-row{display:grid;grid-template-columns:1.2fr .85fr .85fr 1.15fr 1.15fr;gap:18px;align-items:stretch}.planning-head{font-weight:900;background:#0038b8;color:#fff;border-radius:10px;padding:12px 14px;margin-bottom:8px}.planning-row{padding:0;border-bottom:10px solid #f3f8ff;border-radius:14px;overflow:hidden;box-shadow:0 3px 12px #0038b810}.planning-cell{min-width:0;padding:18px 14px;min-height:130px}.planning-cell:nth-child(1){background:#eaf3ff;border-left:5px solid #0038b8}.planning-cell:nth-child(2){background:#ffffff;border-left:5px solid #6ea8ff}.planning-cell:nth-child(3){background:#edf5ff;border-left:5px solid #00a3ff}.planning-cell:nth-child(4){background:#fff8e6;border-left:5px solid #d99b20}.planning-cell:nth-child(5){background:#e8faf7;border-left:5px solid #00b8a9}.hours-label{display:block;font-size:13px;margin:8px 0}.hours-label input{display:block;width:100%;margin-top:4px}.hours-actions{display:flex;flex-wrap:wrap;gap:6px;margin-top:12px}.hours-status{margin-top:8px;font-size:13px}.planning-title{font-size:21px;font-weight:900;margin-bottom:8px;color:#0038b8}.type-badge{display:inline-block;margin-bottom:8px;padding:5px 9px;border-radius:999px;color:#fff;font-size:12px;font-weight:900;letter-spacing:.4px}.type-badge.shabbat{background:#0038b8}.type-badge.holiday{background:#d97706}.time-big{font-size:30px;font-weight:900;line-height:1.05;color:#0038b8}.time-sub{margin-top:5px;font-size:14px;font-weight:800;color:#4c6693}.date-line{font-size:15px;line-height:1.45}.badge{display:inline-block;margin-top:8px;margin-right:6px;padding:5px 8px;border-radius:999px;background:#dceaff;color:#0038b8;font-size:12px;font-weight:800}@media(max-width:1200px){.planning-head{display:none}.planning-row{grid-template-columns:1fr}.planning-cell{padding:8px 0}.planning-cell:before{display:block;font-weight:900;margin-bottom:4px}.planning-cell:nth-child(1):before{content:'Chabbat / fête'}.planning-cell:nth-child(2):before{content:'Fermeture BÉCHÉFAA'}.planning-cell:nth-child(3):before{content:'Reprise des commandes'}.planning-cell:nth-child(4):before{content:'Horaires personnalisés — Site'}.planning-cell:nth-child(5):before{content:'Deliveroo'}}</style></head>
<body><div class="top"><b>BÉCHÉFAA • Calendrier religieux & fermetures</b></div><div class="w">
<div class="box"><h1>Calendrier hébraïque</h1><p class="muted">Paris • diaspora • import Hebcal. L'import ne ferme jamais automatiquement le restaurant.</p>
<label>Année hébraïque <input id="year" type="number" value="5787"></label>
<button onclick="imp()">Importer / actualiser Hebcal</button> <button onclick="load()">Afficher</button><div id="msg"></div></div>
<div class="box"><h2>Aperçu des horaires Deliveroo</h2><form id="deliverooPreview"><label>Lundi de la semaine <input id="deliverooWeek" type="date" required></label> <button type="submit">Calculer les horaires</button></form><button id="deliverooPublish" type="button" disabled>Publier les horaires hebdomadaires sur Deliveroo</button><p id="deliverooPublishResult" role="status"></p><p id="deliverooAutoResult" role="status"></p><pre id="deliverooPreviewResult" role="status"></pre></div>
<div class="box"><h2>Planning des fermetures</h2><p class="muted">Uniquement Chabbat et fêtes entraînant une fermeture. Les horaires personnalisés sont conservés après actualisation Hebcal et appliqués aux commandes du site. Deliveroo reprend ces horaires par défaut ; sa colonne permet un réglage indépendant. Ces réglages pilotent l’acceptation dans la caisse, pas les horaires publiés chez Deliveroo. Les règles Uber restent inchangées.</p><div class="planning-head"><div>Chabbat / fêtes</div><div>Fermeture BÉCHÉFAA</div><div>Reprise des commandes</div><div>Horaires personnalisés — Site</div><div>Deliveroo</div></div><div id="periods"></div></div>
<div class="box"><h2>Fermetures validées</h2><div id="closures"></div></div>
</div><script>
const $=id=>document.getElementById(id);
let deliverooPreviewRequest=null;
$('deliverooPublish').onclick=async()=>{
  if(!deliverooPreviewRequest||!window.confirm('Remplacer les horaires hebdomadaires actuellement publiés sur Deliveroo par les créneaux affichés ?'))return;
  $('deliverooPublish').disabled=true;
  const result=$('deliverooPublishResult');
  result.textContent='Envoi et relecture en cours…';
  try {
    const {params,hours}=deliverooPreviewRequest;
    const response=await fetch('/api/admin/religious-calendar?'+params,{
      method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({opening_hours:hours})
    });
    const data=await response.json();
    result.textContent=(data.message||data.error||'Résultat indisponible.')+(data.provider_http_status?' (HTTP '+data.provider_http_status+')':'');
  } catch {
    result.textContent='Réponse interrompue. Vérifiez les horaires chez Deliveroo.';
  }
};
$('deliverooPreview').onsubmit=async event=>{
  event.preventDefault();
  $('deliverooPublish').disabled=true;
  deliverooPreviewRequest=null;
  $('deliverooPublishResult').textContent='';
  const result=$('deliverooPreviewResult');
  result.textContent='Calcul en cours…';
  try {
    const params=new URLSearchParams({hebrew_year:$('year').value,deliveroo_week:$('deliverooWeek').value});
    const response=await fetch('/api/admin/religious-calendar?'+params,{cache:'no-store'});
    const data=await response.json();
    if(!response.ok||!data.ok){result.textContent=data.error||'Aperçu indisponible.';return;}
    deliverooPreviewRequest={params,hours:data.opening_hours};
    $('deliverooPublish').disabled=false;
    const labels=['Lundi','Mardi','Mercredi','Jeudi','Vendredi','Samedi','Dimanche'];
    result.textContent=['monday','tuesday','wednesday','thursday','friday','saturday','sunday'].map((day,index)=>
      labels[index]+' — '+(data.opening_hours[day].map(slot=>slot.local_start_time+' à '+slot.local_end_time).join(', ')||'Fermé')
    ).join('\\n');
  } catch {
    result.textContent='Aperçu indisponible.';
  }
};
const safe=v=>String(v??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
function hoursEditor(x,channel='site'){
  if(channel==='deliveroo')x={...x,...x.deliveroo_hours,custom_hours:x.deliveroo_custom_hours};
  const fields=[['closure_time','Fermeture','time'],['last_order','Dernière commande','time'],['restaurant_reopen_time','Réouverture restaurant','time'],['resume_at','Reprise des commandes','datetime-local'],['service_end_time','Fin de service','time']];
  return '<div class="planning-cell hours-editor" data-event="'+safe(x.event_key)+'" data-channel="'+channel+'">'+(channel==='deliveroo'?'<p><b>Acceptation Deliveroo</b><br>Fermé pendant Chabbat et les fêtes. Sans réglage spécifique : horaires du site.</p>':'')+fields.filter(([k])=>x.type==='shabbat'||!['restaurant_reopen_time','service_end_time'].includes(k)).map(([k,label,type])=>'<label class="hours-label">'+label+'<input type="'+type+'" name="'+k+'" value="'+safe(k==='resume_at'?(x[k]||'').slice(0,16):(x[k]||''))+'"></label>').join('')+'<div class="hours-actions"><button onclick="saveHours(this,false)">Enregistrer</button><button onclick="saveHours(this,true)">'+(channel==='deliveroo'?'Suivre les horaires du site':'Rétablir le calcul')+'</button></div><div class="hours-status" role="status">'+(Object.keys(x.custom_hours||{}).length?'Horaires personnalisés enregistrés':(channel==='deliveroo'?'Suit les horaires du site':'Calcul automatique'))+'</div></div>';
}
async function saveHours(button,reset){
  const box=button.closest('.hours-editor'),status=box.querySelector('.hours-status'),buttons=box.querySelectorAll('button');
  const body=reset?{}:Object.fromEntries([...box.querySelectorAll('input')].map(i=>[i.name,i.value]));
  buttons.forEach(b=>b.disabled=true);status.textContent='Enregistrement…';
  try{const r=await fetch('/api/admin/religious-calendar/hours/'+encodeURIComponent(box.dataset.event)+'?channel='+encodeURIComponent(box.dataset.channel),{method:'PUT',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)}),d=await r.json();if(!r.ok||!d.ok)throw Error(d.error||'Enregistrement impossible');if(d.deliveroo_sync)$('deliverooAutoResult').textContent=d.deliveroo_sync.ok?'Planning de la semaine synchronisé avec Deliveroo.':'Horaires enregistrés dans la caisse. La synchronisation Deliveroo sera retentée.';await load();}catch(e){status.textContent=e.message;}finally{buttons.forEach(b=>b.disabled=false);}
}
async function load(){let y=$('year').value;let r=await fetch('/api/admin/religious-calendar?hebrew_year='+encodeURIComponent(y),{cache:'no-store'}),d=await r.json();$('periods').innerHTML=(d.periods||[]).map(x=>{let type=x.type==='shabbat'?'CHABBAT':'FÊTE';let typeClass=x.type==='shabbat'?'shabbat':'holiday';let close=(x.closure_time&&x.last_order)?('<div class="time-big">'+x.closure_time+'</div><div class="time-sub">Fermeture BÉCHÉFAA</div><div style="margin-top:14px"><div class="time-big" style="font-size:24px">'+x.last_order+'</div><div class="time-sub">Dernière commande</div></div>'):'Selon horaires enregistrés';let resume=(x.resume_date&&x.resume_time)?((x.restaurant_reopen_time?('<div class="time-big">'+x.restaurant_reopen_time+'</div><div class="time-sub">Réouverture restaurant</div><div style="margin-top:14px">'):'')+'<div class="time-big" style="font-size:24px">'+x.resume_time+'</div><div class="time-sub">Reprise des commandes</div>'+(x.restaurant_reopen_time?'</div>':'')+(x.service_end_time?('<div style="margin-top:14px"><b>Fin service :</b> '+x.service_end_time+'</div>'):'')):'À définir';return '<div class="planning-row"><div class="planning-cell"><span class="type-badge '+typeClass+'">'+type+'</span><div class="planning-title">'+x.name+'</div><div class="date-line"><b>Entrée :</b> '+x.entry_date+' à <b>'+x.entry_time+'</b></div><div class="date-line"><b>Sortie :</b> '+x.exit_date+' à <b>'+x.exit_time+'</b></div><span class="badge">Deliveroo : '+x.deliveroo_rule+'</span></div><div class="planning-cell">'+close+'</div><div class="planning-cell">'+resume+'</div>'+hoursEditor(x)+hoursEditor(x,'deliveroo')+'</div>'}).join('')||'Aucune période à afficher.';$('closures').innerHTML=(d.closures||[]).map(x=>'<div class="row"><b>'+x.name+'</b><br>'+x.starts_at+' → '+x.ends_at+'<br><span class="muted">Site '+x.site_enabled+' • Deliveroo '+x.deliveroo_enabled+' • actif '+x.active+'</span></div>').join('')||'Aucune fermeture validée.'}
async function imp(){$('msg').textContent='Import…';let r=await fetch('/api/admin/religious-calendar/import',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({hebrew_year:Number($('year').value)})}),d=await r.json();$('msg').textContent=d.ok?('Importé : '+d.events_imported+' événements'):'Erreur : '+d.error;if(d.ok)load()}load();
</script></body></html>""", content_type="text/html; charset=utf-8", headers={"Cache-Control": "no-store"})




