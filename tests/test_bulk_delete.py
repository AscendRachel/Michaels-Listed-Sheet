import time

from app import db


def _fill(n_products=3000, n_old_runs=40):
    c = db.conn()
    c.executemany("INSERT INTO products(sku, name, link, active, row_order) VALUES(?,?,?,1,?)",
                  [(f"BULK-{i}", f"Bulk product {i}", "https://www.amazon.com/dp/X", i) for i in range(n_products)])
    for run in range(1, n_old_runs + 1):                        # every finished run keeps a task row per product
        c.execute("INSERT INTO runs(id, started_at, total, state) VALUES(?, '2026-01-01 00:00:00', ?, 'done')", (run, n_products))
        c.executemany("INSERT INTO tasks(run_id, sku, seq, state) VALUES(?,?,?, 'done')",
                      [(run, f"BULK-{i}", i) for i in range(n_products)])
    open_run = n_old_runs + 1
    c.execute("INSERT INTO runs(id, started_at, total, state) VALUES(?, '2026-01-02 00:00:00', ?, 'open')", (open_run, n_products))
    c.executemany("INSERT INTO tasks(run_id, sku, seq, state) VALUES(?,?,?,?)",
                  [(open_run, f"BULK-{i}", i, "done" if i % 3 == 0 else "pending") for i in range(n_products)])
    return open_run


def test_deleting_thousands_of_rows_is_quick_and_stops_the_scraper_asking_for_them(loaded):
    open_run = _fill()
    skus = [f"BULK-{i}" for i in range(1500)] + ["NOPE"]
    t0 = time.time()
    r = loaded.post("/api/products/delete", json={"skus": skus}).json()
    took = time.time() - t0
    assert r["deleted"] == 1500 and r["skus"] == skus[:1500]                   # in the order they were selected
    assert took < 10, f"deleting 1,500 rows took {took:.1f}s"
    c = db.conn()
    assert c.execute("SELECT COUNT(*) FROM products WHERE sku LIKE 'BULK-%'").fetchone()[0] == 1500
    assert c.execute("SELECT COUNT(*) FROM deleted_products WHERE sku LIKE 'BULK-%'").fetchone()[0] == 1500
    # the open run no longer hands out the deleted products; what was already checked stays, so do older runs
    deleted = "CAST(SUBSTR(sku, 6) AS INTEGER) < 1500"
    assert c.execute(f"SELECT COUNT(*) FROM tasks WHERE run_id=? AND state='pending' AND {deleted}", (open_run,)).fetchone()[0] == 0
    assert c.execute(f"SELECT COUNT(*) FROM tasks WHERE run_id=? AND state='done' AND {deleted}", (open_run,)).fetchone()[0] == 500
    assert c.execute(f"SELECT COUNT(*) FROM tasks WHERE run_id=? AND state='pending' AND NOT {deleted}", (open_run,)).fetchone()[0] == 1000
    assert c.execute("SELECT COUNT(*) FROM tasks WHERE run_id=1").fetchone()[0] == 3000
    # a deleted row can still be restored
    assert loaded.post("/api/products/restore", json={"skus": ["BULK-7"]}).json()["restored"] == 1
