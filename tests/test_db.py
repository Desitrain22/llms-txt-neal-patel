from app import db


def test_init_db_creates_tables(tmp_path):
    conn = db.connect(str(tmp_path / "x.db"))
    db.init_db(conn)
    db.init_db(conn)  # idempotent
    names = {r["name"] for r in db.q(conn, "SELECT name FROM sqlite_master WHERE type='table'")}
    assert {"sites", "runs", "versions", "overrides", "agent_tests", "kv"} <= names


def test_ex_returns_lastrowid_and_q1(tmp_path):
    conn = db.connect(str(tmp_path / "x.db"))
    db.init_db(conn)
    rid = db.ex(conn, "INSERT INTO kv(key, value) VALUES (?, ?)", "a", db.dumps({"n": 1}))
    assert rid >= 1
    assert db.loads(db.q1(conn, "SELECT value FROM kv WHERE key=?", "a")["value"]) == {"n": 1}
    assert db.q1(conn, "SELECT value FROM kv WHERE key=?", "missing") is None
