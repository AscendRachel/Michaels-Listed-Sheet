from tests.test_sheet import row


def preview(c, data):
    pv = c.post("/api/michaels/preview", content=data, headers={"X-Filename": "dl.csv"}).json()
    assert pv["ok"], pv
    return pv


def apply(c, pv, clear):
    r = c.post("/api/michaels/apply", json={"token": pv["token"], "clear_missing": clear})
    assert r.status_code == 200, r.text
    return r.json()


def test_products_missing_from_the_download_lose_their_sku_number(loaded):
    apply(loaded, preview(loaded, b"seller_sku,sku_number,price,quantity\nSKU-1,555,30,4\nSKU-2,556,9.99,1\nSKU-3,557,5,2\n"), True)
    assert [row(loaded, s)["michaels_sku_number"] for s in ("SKU-1", "SKU-2", "SKU-3")] == ["555", "556", "557"]
    # the next download no longer has SKU-2: the marketplace removed it
    pv = preview(loaded, b"seller_sku,sku_number,price,quantity\nSKU-1,555,30,4\nSKU-3,,5,2\n")
    assert pv["will_clear"] == 1 and pv["sku_numbers_clear"] == 1 and pv["sku_numbers_total"] == 3
    res = apply(loaded, pv, True)
    assert res["sku_numbers_cleared"] == 1
    two = row(loaded, "SKU-2")
    assert not two["michaels_sku_number"] and two["michaels_price"] is None and two["michaels_qty"] is None
    assert row(loaded, "SKU-1")["michaels_sku_number"] == "555"
    assert row(loaded, "SKU-3")["michaels_sku_number"] == "557"            # in the file with a blank number: kept
    # the old number is in the product's edit history
    hist = loaded.get("/api/sheet/history", params={"sku": "SKU-2", "field": "michaels_sku_number"})
    assert hist.status_code == 200 and "556" in hist.text


def test_unticking_clear_keeps_every_sku_number(loaded):
    apply(loaded, preview(loaded, b"seller_sku,sku_number,price,quantity\nSKU-1,555,30,4\nSKU-2,556,9.99,1\n"), True)
    apply(loaded, preview(loaded, b"seller_sku,sku_number,price,quantity\nSKU-1,555,30,4\n"), False)   # only part of the listing
    assert row(loaded, "SKU-2")["michaels_sku_number"] == "556" and row(loaded, "SKU-2")["michaels_price"] == 9.99


def test_a_number_that_came_only_from_the_listed_sheet_is_cleared_too(loaded):
    # SKU-1's number came from the Listed Sheet import; a download without SKU-1 means it is no longer on Michaels
    assert row(loaded, "SKU-1")["michaels_sku_number"] == "430503183213510657"
    pv = preview(loaded, b"seller_sku,sku_number,price,quantity\nSKU-2,556,9.99,1\n")
    assert pv["sku_numbers_clear"] == 1
    apply(loaded, pv, True)
    assert not row(loaded, "SKU-1")["michaels_sku_number"]
