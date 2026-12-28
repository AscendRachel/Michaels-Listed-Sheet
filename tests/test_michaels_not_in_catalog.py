from app import db


def test_not_in_catalog_rows_say_what_the_catalog_knows(loaded):
    c = db.conn()
    c.execute("UPDATE products SET michaels_sku_number='777' WHERE sku='SKU-2'")
    c.execute("INSERT INTO deleted_products(sku, at, by) VALUES('OLD-9','2026-12-01 10:00','Tester')")
    f = (b"seller_sku,sku_number,price,quantity\n"
         b"SKU-1,555,30,4\n"
         b"SKU-2-NEW,777,9.99,1\n"     # SKU-2's number under another SKU
         b"sku 3,888,5,2\n"            # SKU-3 typed with a space
         b"OLD-9,999,4,0\n"            # deleted from the catalog
         b"GHOST,123456789012345678,1,1\n")
    pv = loaded.post("/api/michaels/preview", content=f, headers={"X-Filename": "dl.csv"}).json()
    assert pv["not_in_catalog"] == 4
    rows = {r["sku"]: r for r in pv["not_in_catalog_rows"]}
    assert rows["SKU-2-NEW"]["why"] == "same_number" and rows["SKU-2-NEW"]["catalog_sku"] == "SKU-2"
    assert rows["sku 3"]["why"] == "similar_sku" and rows["sku 3"]["catalog_sku"] == "SKU-3"
    assert rows["OLD-9"]["why"] == "deleted" and "2026-12-01" in rows["OLD-9"]["hint"]
    assert rows["GHOST"]["why"] == "unknown" and rows["GHOST"]["price"] == 1
    assert [r["sku"] for r in pv["not_in_catalog_rows"]][0] == "SKU-2-NEW"           # the fixable ones first

    csv = loaded.get("/api/michaels/not-in-catalog.csv", params={"token": pv["token"]})
    assert csv.status_code == 200 and "text/csv" in csv.headers["content-type"]
    text = csv.content.decode("utf-8-sig")
    lines = text.strip().splitlines()
    assert lines[0] == "What the catalog says,Reason,Catalog SKU,seller_sku,sku_number,price,quantity"   # every column of the file
    assert len(lines) == 5 and '"=""123456789012345678"""' in text                                  # Excel keeps every digit
    assert "SKU-1," not in text                                                                        # matched rows aren't in it
    # the reason filter and the search box apply
    only = loaded.get("/api/michaels/not-in-catalog.csv", params={"token": pv["token"], "why": "deleted"}).content.decode("utf-8-sig")
    assert len(only.strip().splitlines()) == 2 and "OLD-9" in only
    found = loaded.get("/api/michaels/not-in-catalog.csv", params={"token": pv["token"], "q": "888"}).content.decode("utf-8-sig")
    assert len(found.strip().splitlines()) == 2 and "sku 3" in found
    assert loaded.get("/api/michaels/not-in-catalog.csv", params={"token": "nope"}).status_code == 400


def test_export_keeps_the_files_extra_columns(loaded):
    f = (b"Seller SKU,Product Name,SKU Number,Price,Quantity,UPC,Image 1\n"
         b"SKU-1,Widget,555,30,4,012345678905,https://x.test/a.jpg\n"
         b"NEW-1,Brand new thing,556,9.99,1,123456789012,https://x.test/b.jpg\n")
    pv = loaded.post("/api/michaels/preview", content=f, headers={"X-Filename": "dl.csv"}).json()
    text = loaded.get("/api/michaels/not-in-catalog.csv", params={"token": pv["token"]}).content.decode("utf-8-sig")
    head, row = text.strip().splitlines()
    assert head.endswith("Seller SKU,Product Name,SKU Number,Price,Quantity,UPC,Image 1")
    assert "Brand new thing" in row and "https://x.test/b.jpg" in row and '"=""123456789012"""' in row
