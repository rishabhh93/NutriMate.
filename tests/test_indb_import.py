"""INDB import: uses a tiny generated .xlsx, so no real INDB data is in the repo."""
import zipfile

from nutrimate import db, foods, indb_import

HEADERS = ["food_code", "food_name", "energy_kcal", "carb_g", "protein_g", "fat_g",
           "servings_unit", "unit_serving_energy_kcal"]
ROWS = [
    ["ASC001", "Hot tea (Garam Chai)", 16.0, 2.5, 0.4, 0.5, "tea cup", 34.0],
    ["ASC002", "Instant coffee", 23.0, 3.6, 0.6, 0.7, None, None],
    ["ASC003", "Broken row", None, 1.0, 1.0, 1.0, None, None],
]


def make_xlsx(path):
    strings = []

    def sidx(s):
        if s not in strings:
            strings.append(s)
        return strings.index(s)

    def cell(ref, v):
        if v is None:
            return ""
        if isinstance(v, str):
            return f'<c r="{ref}" t="s"><v>{sidx(v)}</v></c>'
        return f'<c r="{ref}"><v>{v}</v></c>'

    def col(i):
        return chr(65 + i)

    rows = [HEADERS] + ROWS
    body = "".join(
        f'<row r="{r + 1}">' + "".join(cell(f"{col(c)}{r + 1}", v) for c, v in enumerate(row)) + "</row>"
        for r, row in enumerate(rows))
    sheet = ('<?xml version="1.0" encoding="UTF-8"?><worksheet xmlns="http://schemas.openxmlformats.org/'
             f'spreadsheetml/2006/main"><sheetData>{body}</sheetData></worksheet>')
    sst = ('<?xml version="1.0" encoding="UTF-8"?><sst xmlns="http://schemas.openxmlformats.org/'
           'spreadsheetml/2006/main">' + "".join(f"<si><t>{s}</t></si>" for s in strings) + "</sst>")
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("xl/worksheets/sheet1.xml", sheet)
        z.writestr("xl/sharedStrings.xml", sst)


def test_import_is_idempotent_and_searchable(tmp_path):
    xlsx = tmp_path / "indb.xlsx"
    make_xlsx(xlsx)
    conn = db.connect(tmp_path / "n.db")
    db.migrate(conn)

    first = indb_import.import_indb(conn, str(xlsx))
    assert first == {"inserted": 2, "updated": 0, "skipped": 1, "kept_corrected": 0}
    second = indb_import.import_indb(conn, str(xlsx))
    assert second == {"inserted": 0, "updated": 2, "skipped": 1, "kept_corrected": 0}
    assert conn.execute("SELECT COUNT(*) FROM food WHERE source='indb'").fetchone()[0] == 2

    hits = foods.search(conn, "tea")
    assert hits and hits[0]["source"] == "indb"
    assert abs(hits[0]["per_100g"]["kcal"] - 16.0) < 1e-9
    # one tea cup = 34 kcal / 16 kcal per 100 g * 100 g = 212.5 g
    assert abs(hits[0]["units"]["tea cup"] - 212.5) < 0.1


def test_recipe_codes_are_marked_as_recipes(tmp_path):
    xlsx = tmp_path / "indb.xlsx"
    make_xlsx(xlsx)
    conn = db.connect(tmp_path / "n.db")
    db.migrate(conn)
    indb_import.import_indb(conn, str(xlsx))
    row = conn.execute("SELECT state_note FROM food WHERE source_ref='ASC001'").fetchone()
    assert row["state_note"] == "recipe"
