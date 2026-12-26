from app import catalog, db, sheet


def dup_flags():
    return {r["sku"]: r["link_dup"] for r in sheet.rows(["SKU-1", "SKU-2", "SKU-3", "SKU-4"])}


def test_rows_linking_to_the_same_amazon_item_are_marked(loaded):
    # sample links: SKU-1 .../dp/B000000001, SKU-2 .../dp/B000000002?th=1, SKU-3 .../dp/B000000003, SKU-4 example.com/x
    assert dup_flags() == {"SKU-1": 0, "SKU-2": 0, "SKU-3": 0, "SKU-4": 0}
    c = db.conn()
    c.execute("UPDATE products SET link='https://www.amazon.com/Some-Name/dp/b000000002/ref=sr_1?th=1&psc=1' WHERE sku='SKU-3'")
    assert dup_flags() == {"SKU-1": 0, "SKU-2": 1, "SKU-3": 1, "SKU-4": 0}          # same ASIN, written differently
    c.execute("UPDATE products SET link='https://www.amazon.com/gp/product/B000000001' WHERE sku='SKU-4'")
    assert dup_flags()["SKU-1"] == 1 and dup_flags()["SKU-4"] == 1                   # /gp/product/ links count too
    c.execute("UPDATE products SET active=0 WHERE sku='SKU-4'")                         # a removed product is no duplicate
    assert dup_flags()["SKU-1"] == 0


def test_empty_and_non_amazon_links(loaded):
    c = db.conn()
    c.execute("UPDATE products SET link='' WHERE sku IN ('SKU-1','SKU-2')")
    assert dup_flags()["SKU-1"] == 0 and dup_flags()["SKU-2"] == 0                   # two empty links are not duplicates
    c.execute("UPDATE products SET link='https://example.com/X ' WHERE sku='SKU-3'")
    assert dup_flags()["SKU-3"] == 1 and dup_flags()["SKU-4"] == 1                   # other sites: the same link, case and spaces aside


def test_filter_and_sort_by_the_duplicate_colour(loaded):
    db.conn().execute("UPDATE products SET link='https://www.amazon.com/dp/B000000001?x=1' WHERE sku='SKU-3'")
    assert loaded.post("/api/sheet/skus", json={"color": "cell_dup"}).json()["skus"] == ["SKU-1", "SKU-3"]
    order = loaded.post("/api/sheet/skus", json={"sort": "color:cell_dup"}).json()["skus"]
    assert set(order[:2]) == {"SKU-1", "SKU-3"}


def test_the_duplicate_check_uses_its_index(loaded):
    plan = " ".join(r[3] for r in db.conn().execute(f"EXPLAIN QUERY PLAN SELECT {catalog.LIST_COLS} FROM products WHERE sku='SKU-1'"))
    assert "ix_products_linkkey" in plan
