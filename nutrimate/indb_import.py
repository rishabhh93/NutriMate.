"""Import the Indian Nutrient Databank (INDB) spreadsheet into the `food` table.

Personal use only: the source repository has no licence. The data is loaded into the
database file on the server (git-ignored `data/`); this module never writes data files
into the repo.

Reads the .xlsx with the standard library (zipfile + XML), so no extra packages are needed.
Idempotent: a row is identified by (source='indb', source_ref=food_code); re-running updates it.
Rows already corrected by corrections_import (quality='chatgpt') are never overwritten.
"""
from __future__ import annotations

import re
import sqlite3
import sys
import zipfile
import xml.etree.ElementTree as ET

NS = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}


def _col_index(ref: str) -> int:
    letters = re.match(r"[A-Z]+", ref).group(0)
    n = 0
    for ch in letters:
        n = n * 26 + (ord(ch) - 64)
    return n - 1


def read_rows(path: str) -> list[dict]:
    """Return the first sheet as a list of {header: value} dicts."""
    with zipfile.ZipFile(path) as z:
        strings: list[str] = []
        if "xl/sharedStrings.xml" in z.namelist():
            root = ET.fromstring(z.read("xl/sharedStrings.xml"))
            for si in root.findall("m:si", NS):
                strings.append("".join(t.text or "" for t in si.iter(f"{{{NS['m']}}}t")))
        sheet = ET.fromstring(z.read("xl/worksheets/sheet1.xml"))

    table: list[list[str | float | None]] = []
    for row in sheet.iter(f"{{{NS['m']}}}row"):
        cells: list[str | float | None] = []
        for c in row.findall("m:c", NS):
            idx = _col_index(c.get("r"))
            while len(cells) < idx:
                cells.append(None)
            v = c.find("m:v", NS)
            if v is None or v.text is None:
                val = None
            elif c.get("t") == "s":
                val = strings[int(v.text)]
            elif c.get("t") in ("str", "inlineStr"):
                val = v.text
            else:
                val = float(v.text)
            cells.append(val)
        table.append(cells)

    header = [str(h) for h in table[0]]
    out = []
    for cells in table[1:]:
        cells = cells + [None] * (len(header) - len(cells))
        out.append(dict(zip(header, cells)))
    return out


def _num(v) -> float | None:
    return float(v) if isinstance(v, (int, float)) and v == v else None   # NaN check


def import_indb(conn: sqlite3.Connection, path: str) -> dict:
    """Insert or update every INDB row. Returns counts."""
    from .foods import add_food  # local import keeps this module light

    from .calc import indb_quality

    inserted = updated = skipped = kept = 0
    for r in read_rows(path):
        code = r.get("food_code")
        name = r.get("food_name")
        kcal, carb, prot, fat = (_num(r.get("energy_kcal")), _num(r.get("carb_g")),
                                 _num(r.get("protein_g")), _num(r.get("fat_g")))
        if not code or not name or None in (kcal, carb, prot, fat):
            skipped += 1
            continue

        units: dict[str, float] = {}
        unit = (r.get("servings_unit") or "").strip().lower()
        serv_kcal = _num(r.get("unit_serving_energy_kcal"))
        if unit and serv_kcal and kcal:
            grams = serv_kcal / kcal * 100.0          # kcal per serving / kcal per gram
            if grams > 0:
                units[unit] = round(grams, 1)

        state = "recipe" if str(code).startswith(("ASC", "BFP", "OSR")) else None
        quality = indb_quality(kcal, prot, carb, fat)
        existing = conn.execute("SELECT id, quality FROM food WHERE source='indb' AND source_ref=?",
                                (str(code),)).fetchone()
        if existing is None:
            food_id = add_food(conn, name=str(name), kcal_100g=kcal, protein_100g=prot, carb_100g=carb,
                               fat_100g=fat, source="indb", source_ref=str(code), state_note=state,
                               dataset_version="indb-xlsx", units=units)
            conn.execute("UPDATE food SET quality=? WHERE id=?", (quality, food_id))
            inserted += 1
        elif existing["quality"] == "chatgpt":
            kept += 1                                 # corrected numbers win over the raw INDB file
        else:
            conn.execute("UPDATE food SET name=?, kcal_100g=?, protein_100g=?, carb_100g=?, "
                         "fat_100g=?, state_note=?, quality=? WHERE id=?",
                         (str(name), kcal, prot, carb, fat, state, quality, existing["id"]))
            for u, g in units.items():
                conn.execute("INSERT INTO food_unit(food_id, unit_name, grams) VALUES (?,?,?) "
                             "ON CONFLICT(food_id, unit_name) DO UPDATE SET grams=excluded.grams",
                             (existing["id"], u, g))
            updated += 1
    conn.commit()
    return {"inserted": inserted, "updated": updated, "skipped": skipped, "kept_corrected": kept}


if __name__ == "__main__":
    import os
    from . import db

    if len(sys.argv) != 2:
        sys.exit("usage: python -m nutrimate.indb_import PATH/TO/INDB.xlsx")
    conn = db.connect(os.environ.get("NUTRIMATE_DB", "/data/nutrimate.db"))
    db.migrate(conn)
    print(import_indb(conn, sys.argv[1]))
