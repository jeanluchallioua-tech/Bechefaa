"""One-time production rename of an option across the shared catalogue."""
import json
import os
import time
import unicodedata

CHANGE = "2026-12-20-groupe-garniture-supplementaire"
GROUP_TITLES_CHANGE = "2026-12-20-titres-ingredients-et-sauces"
WITHOUT_GARNISH_CHANGE = "2026-12-20-sans-garnitures-vers-sans-ingredients"
EXTRA_SAUCE_LABEL_CHANGE = "2026-12-20-titre-sauces-supplementaires"
SUPPLEMENTS_LABEL_CHANGE = "2026-12-20-titre-choix-des-supplements"
PRODUCTION_APP = "app_5361da4b-062c-4185-99a5-0fbccc1c4cd4"
NEW_LABEL = "Avec garniture supplémentaire"


def _old_label(value):
    return isinstance(value, str) and " ".join(value.split()).casefold() == "avec garniture"


def _rename_choices(choices):
    count = 0
    for index, choice in enumerate(choices):
        if _old_label(choice):
            choices[index] = NEW_LABEL
        elif isinstance(choice, list) and choice and _old_label(choice[0]):
            choice[0] = NEW_LABEL
        elif isinstance(choice, dict):
            label = next((choice.get(k) for k in ("name", "label", "title", "value") if choice.get(k)), None)
            if not _old_label(label):
                continue
            for key in ("name", "label", "title", "value"):
                if _old_label(choice.get(key)):
                    choice[key] = NEW_LABEL
        else:
            continue
        count += 1
    return count


def rename_catalog_garniture(data):
    lists = data.get("optionLists")
    central = sum(_rename_choices(values) for values in lists.values() if isinstance(values, list)) if isinstance(lists, dict) else 0
    choices_changed = products_changed = 0
    for product in data.get("products") or []:
        if not isinstance(product, dict):
            continue
        count = 0
        for group in product.get("options") or []:
            if not isinstance(group, dict):
                continue
            # Keep list positions, IDs, rules and prices exactly as stored.
            for key in ("options", "values", "items", "choices"):
                choices = group.get(key)
                if isinstance(choices, list):
                    count += _rename_choices(choices)
        choices_changed += count
        products_changed += int(bool(count))
    return {"central_choices": central, "product_choices": choices_changed, "products": products_changed}


def rename_catalog_garniture_group_titles(data):
    return _rename_group_titles(data, lambda value: NEW_LABEL if _old_label(value) else None)


def rename_ingredient_and_sauce_group_titles(data):
    replacements = {
        "choix des ingredients": "Choix des ingrédients en plus",
        "garnitures": "Sans ingrédients",
        "sauces": "Choix des sauces",
    }

    def new_label(value):
        if not isinstance(value, str):
            return None
        folded = unicodedata.normalize("NFD", " ".join(value.split()).casefold())
        folded = "".join(c for c in folded if not unicodedata.combining(c))
        return replacements.get(folded)

    return {"group_titles": _rename_group_titles(data, new_label)}


def rename_without_garnish_group_titles(data):
    def new_label(value):
        if isinstance(value, str) and " ".join(value.split()).casefold() == "sans garnitures":
            return "Sans ingrédients"
        return None

    return {"group_titles": _rename_group_titles(data, new_label)}


def rename_extra_sauce_group_titles(data):
    def new_label(value):
        if not isinstance(value, str):
            return None
        compact = "".join(c for c in value.casefold() if not c.isspace() and c not in "_-")
        return "Sauces supplémentaires" if compact in ("saucesupp", "saucessupp") else None

    return {"group_titles": _rename_group_titles(data, new_label)}


def rename_supplement_group_titles(data):
    def new_label(value):
        if not isinstance(value, str):
            return None
        folded = unicodedata.normalize("NFC", " ".join(value.split()).casefold())
        return "Choix des suppléments" if folded in ("suppléments", "supplements") else None

    return {"group_titles": _rename_group_titles(data, new_label)}


def _rename_group_titles(data, new_label):
    def rename_fields(mapping, keys):
        changed = 0
        for key in keys:
            replacement = new_label(mapping.get(key))
            if replacement:
                mapping[key] = replacement
                changed += 1
        return changed

    count = 0
    definitions = data.get("optionListDefs")
    if isinstance(definitions, dict):
        for entry in definitions.values():
            if isinstance(entry, dict):
                count += rename_fields(entry, ("title", "label", "name"))
    for product in data.get("products") or []:
        if not isinstance(product, dict):
            continue
        titles = product.get("optionGroupTitles")
        if isinstance(titles, dict):
            count += rename_fields(titles, titles.keys())
        for group in product.get("options") or []:
            if isinstance(group, dict):
                count += rename_fields(group, ("title", "label", "name"))
    return count


def _rename_original_garniture(data):
    counts = rename_catalog_garniture(data)
    counts["group_titles"] = rename_catalog_garniture_group_titles(data)
    return counts


def apply_catalog_garniture_migration(app, db):
    if os.environ.get("CC_APP_ID") != PRODUCTION_APP:
        return
    _apply(app, db, CHANGE, _rename_original_garniture)
    _apply(app, db, GROUP_TITLES_CHANGE, rename_ingredient_and_sauce_group_titles)
    _apply(app, db, WITHOUT_GARNISH_CHANGE, rename_without_garnish_group_titles)
    _apply(app, db, EXTRA_SAUCE_LABEL_CHANGE, rename_extra_sauce_group_titles)
    _apply(app, db, SUPPLEMENTS_LABEL_CHANGE, rename_supplement_group_titles)


def _apply(app, db, change, rename):
    try:
        # Worker startups can overlap. The migration and its marker commit together.
        with db() as conn, conn.transaction():
            conn.execute("SET LOCAL lock_timeout = '2s'")
            conn.execute("SELECT pg_advisory_xact_lock(hashtext(%s))", (change,))
            conn.execute("""CREATE TABLE IF NOT EXISTS bechefaa_catalog_data_changes (
                change_id TEXT PRIMARY KEY, summary JSONB NOT NULL, applied_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
            )""")
            if conn.execute("SELECT 1 FROM bechefaa_catalog_data_changes WHERE change_id=%s", (change,)).fetchone():
                return
            row = conn.execute("SELECT data_json::text AS data_json FROM catalog_admin_v2 WHERE id=1 FOR UPDATE").fetchone()
            if not row:
                return
            data = json.loads(row["data_json"])
            counts = rename(data)
            if any(counts.values()):
                conn.execute("UPDATE catalog_admin_v2 SET data_json=%s::jsonb, updated_at=%s WHERE id=1",
                             (json.dumps(data, ensure_ascii=False), time.time_ns() // 1_000_000))
            conn.execute("INSERT INTO bechefaa_catalog_data_changes(change_id,summary) VALUES(%s,%s::jsonb)",
                         (change, json.dumps(counts)))
        app.logger.info("Renommage catalogue %s : %s", change, counts)
    except Exception:
        app.logger.exception("Le renommage catalogue %s n’a pas pu être appliqué.", change)


