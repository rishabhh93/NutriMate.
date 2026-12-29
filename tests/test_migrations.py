"""Upgrading a database that already has data, like the live one on the VPS."""
from importlib import resources

from nutrimate import db


def old_db(path, upto):
    """A database built only up to migration `upto`, with some data in it."""
    c = db.connect(path)
    for target, filename in db.MIGRATIONS:
        if target > upto:
            break
        c.executescript(resources.files("nutrimate.db").joinpath(filename).read_text())
        c.execute(f"PRAGMA user_version = {target}")
    c.execute("INSERT INTO food(source, name, aliases, kcal_100g, protein_100g, carb_100g, fat_100g) "
              "VALUES ('test','Egg','',143,12.6,0.7,9.5)")
    c.execute("INSERT INTO meal(local_date, slot, eaten_at_utc, idempotency_key, created_at_utc) "
              "VALUES ('2026-12-09','breakfast','2026-12-09T03:00:00+00:00','k1','2026-12-09T03:00:00+00:00')")
    c.execute("INSERT INTO reminder_event(local_date, slot, state, sent_at_utc) "
              "VALUES ('2026-12-09','dinner','sent','2026-12-09T15:30:00+00:00')")
    c.execute("UPDATE reminder_slot SET local_time='03:45' WHERE name='lunch'")   # the old test time
    c.commit()
    return c


def test_upgrade_from_v3_keeps_data_and_applies_the_new_schedule(tmp_path):
    c = old_db(tmp_path / "n.db", upto=3)
    db.migrate(c)
    assert c.execute("PRAGMA user_version").fetchone()[0] == db.MIGRATIONS[-1][0]
    slots = {r["name"]: (r["local_time"], r["enabled"]) for r in c.execute("SELECT * FROM reminder_slot")}
    assert slots == {"breakfast": ("09:00", 0), "lunch": ("15:00", 1), "snack": ("18:00", 1),
                     "dinner": ("22:00", 1), "summary": ("00:00", 1)}
    assert c.execute("SELECT COUNT(*) FROM food").fetchone()[0] == 1
    assert c.execute("SELECT COUNT(*) FROM meal").fetchone()[0] == 1
    assert c.execute("SELECT COUNT(*) FROM reminder_event").fetchone()[0] == 1


def test_migrate_twice_is_a_no_op(tmp_path):
    c = db.connect(tmp_path / "n.db")
    db.migrate(c)
    c.execute("UPDATE reminder_slot SET local_time='15:30' WHERE name='lunch'"); c.commit()
    db.migrate(c)                                      # a restart must not reset his own times
    assert c.execute("SELECT local_time FROM reminder_slot WHERE name='lunch'").fetchone()[0] == "15:30"


def test_upgrade_to_v5_labels_indb_numbers(tmp_path):
    c = old_db(tmp_path / "n.db", upto=4)
    c.execute("INSERT INTO food(source, name, aliases, kcal_100g, protein_100g, carb_100g, fat_100g) "
              "VALUES ('indb','Fine dish','',100,5,10,4.4), ('indb','Broken dish','',300,2,2,2)")
    c.commit()
    db.migrate(c)
    q = {r[0]: r[1] for r in c.execute("SELECT name, quality FROM food")}
    assert q == {"Egg": None, "Fine dish": "unverified", "Broken dish": "implausible"}
