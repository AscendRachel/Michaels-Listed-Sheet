import pytest

from app import rules
from tests.test_sheet import row
from tests.test_variation import report


@pytest.mark.parametrize("text, want", [
    ("15.7 x 11.8 x 0.05 inches", "15.7 × 11.8 × 0.05 in"),
    ("15.7 × 11.8 × 0.05 in", "15.7 × 11.8 × 0.05 in"),                      # already in the final format
    ("12 x 8 x 3 inches; 1.2 Pounds", "12 × 8 × 3 in"),                       # Amazon often adds the weight after a semicolon
    ("‎9.45 x 7.09 x 1.97 inches", "9.45 × 7.09 × 1.97 in"),            # invisible direction marks Amazon puts in front
    ('12"L x 8"W x 3"H', "12 × 8 × 3 in"),
    ("12 inches L x 8 inches W", "12 × 8 in"),
    ("40 x 30 x 1.2 cm", "15.75 × 11.81 × 0.47 in"),
    ("300 x 200 x 10 millimeters", "11.81 × 7.87 × 0.39 in"),
    ("2 x 1 x 0.5 feet", "24 × 12 × 6 in"),
    ("1,200 mm", "47.24 in"),
    ('3.5"Dia x 4"H', "3.5 × 4 in"),
    ("12 inches", "12 in"),
    ("10 x 5 x 3", "10 x 5 x 3"),                                           # no unit: kept as written, not guessed
    ("Not Applicable", ""),
    ("", ""),
    (None, ""),
    ("x" * 300, ""),
])
def test_dimensions_are_converted_to_inches(text, want):
    assert rules.parse_dimensions(text) == want


def test_the_scraped_size_is_stored_in_inches_next_to_the_weight(loaded):
    assert row(loaded, "SKU-1")["dimensions"] in (None, "")
    report(loaded, dim_product="40 x 30 x 1.2 cm")
    assert row(loaded, "SKU-1")["dimensions"] == "15.75 × 11.81 × 0.47 in"


def test_the_product_size_is_used_and_the_package_size_is_the_fallback(loaded):
    report(loaded, dim_product="10 x 5 x 2 inches", dim_package="12 x 7 x 4 inches")
    assert row(loaded, "SKU-1")["dimensions"] == "10 × 5 × 2 in"
    report(loaded, sku="SKU-2", dim_package="12 x 7 x 4 inches")
    assert row(loaded, "SKU-2")["dimensions"] == "12 × 7 × 4 in"
    report(loaded, sku="SKU-3", dim_product="Not Applicable", dim_package="6 x 6 x 6 inches")
    assert row(loaded, "SKU-3")["dimensions"] == "6 × 6 × 6 in"


def test_a_page_without_a_size_never_blanks_the_stored_one(loaded):
    report(loaded, dim_product="10 x 5 x 2 inches")
    report(loaded)                                                           # no size found (or an older scraper PC)
    assert row(loaded, "SKU-1")["dimensions"] == "10 × 5 × 2 in"
    report(loaded, dim_product="")
    assert row(loaded, "SKU-1")["dimensions"] == "10 × 5 × 2 in"
    report(loaded, dim_product="11 x 6 x 3 inches")                          # a new size replaces the old one
    assert row(loaded, "SKU-1")["dimensions"] == "11 × 6 × 3 in"


def test_the_size_column_can_be_found_with_ctrl_f(loaded):
    report(loaded, sku="SKU-2", dim_product="8 x 8 x 2 inches")
    found = loaded.post("/api/sheet/find", json={"term": "8 × 8", "cols": ["dimensions"]}).json()["matches"]
    assert found == [["SKU-2", ["dimensions"]]]
