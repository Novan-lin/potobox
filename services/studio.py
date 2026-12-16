"""Local accounting for a single studio, independent of photo retention."""
import logging
import sqlite3
from contextlib import closing, contextmanager
from datetime import date

from services.config_service import STORAGE_DIR

DB = STORAGE_DIR / "runtime" / "studio.sqlite3"
DEFAULTS = {"price": 0, "extra": 0, "paper": None, "ink": None, "warning": 10}


@contextmanager
def database():
    DB.parent.mkdir(exist_ok=True, parents=True)
    with closing(sqlite3.connect(DB, timeout=1)) as conn, conn:
        conn.row_factory = sqlite3.Row
        conn.execute("""CREATE TABLE IF NOT EXISTS studio (
            id INTEGER PRIMARY KEY, price INTEGER, extra INTEGER, paper INTEGER,
            ink INTEGER, warning INTEGER, revision INTEGER)""")
        conn.execute("""CREATE TABLE IF NOT EXISTS events (
            day TEXT, kind TEXT, sheets INTEGER, revenue INTEGER)""")
        conn.execute("CREATE INDEX IF NOT EXISTS events_day ON events(day)")
        conn.execute("INSERT OR IGNORE INTO studio VALUES (1, :price,:extra,:paper,:ink,:warning,0)", DEFAULTS)
        yield conn


def balances(conn):
    return dict(conn.execute("SELECT price,extra,paper,ink,warning,revision FROM studio").fetchone())


def configure(values):
    for key in DEFAULTS:
        if key not in values:
            raise ValueError("Lengkapi pengaturan studio.")
        number = values[key]
        if key in ("paper", "ink") and number is None:
            continue
        limit = 100_000_000 if key in ("price", "extra") else 1_000_000
        if type(number) is not int or not 0 <= number <= limit:
            raise ValueError("Gunakan angka bulat positif atau nol sesuai batas kolom.")
    with database() as conn:
        if values.get("revision") != balances(conn)["revision"]:
            raise ValueError("Saldo berubah. Muat ulang sebelum menyimpan.")
        conn.execute("""UPDATE studio SET price=:price, extra=:extra, paper=:paper, ink=:ink,
                     warning=:warning, revision=revision+1""", values)
        return balances(conn)


def record_print(result, kind, day=None):
    """Only count physical sheets accepted by the spooler. Never retry a print on DB errors."""
    if result.get("status") != "printed":
        return
    try:
        sheets = int(result["copies"])
        with database() as conn:
            cfg = balances(conn)
            amount = cfg["price"] + (sheets - 1) * cfg["extra"] if kind == "session" else 0
            conn.execute("INSERT INTO events VALUES (?,?,?,?)",
                         ((day or date.today()).isoformat(), kind, sheets, amount))
            conn.execute("""UPDATE studio SET paper=max(0,paper-?), ink=max(0,ink-?),
                         revision=revision+1""", (sheets, sheets))
    except Exception:
        logging.exception("Cetak terkirim tetapi pencatatan studio gagal")


def report(selected=None):
    when = date.fromisoformat(selected) if selected else date.today()
    with database() as conn:
        rows = conn.execute("""SELECT day, sum(kind='session') AS sessions,
                            sum(sheets) AS sheets, sum(revenue) AS revenue
                            FROM events WHERE day BETWEEN ? AND ? GROUP BY day ORDER BY day DESC""",
                            (when.strftime("%Y-%m-01"), when.strftime("%Y-%m-31")))
        return dict(settings=balances(conn), date=when.isoformat(), days=[dict(row) for row in rows])
