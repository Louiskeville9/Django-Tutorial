"""
OCR engine (prototype) for a Tesco receipt.

1. receipt_preprocess.best_ocr() cleans the photo with OpenCV and runs Tesseract on it.
2. parse_receipt() turns the text into items: "<qty> <name> <price>" lines,
   with the "Meal Deal -€x.xx" line underneath counted as a discount on the item above.
3. The items are added up and checked against the receipt's own TOTAL line.

Usage:
    python Ocr_OpenCV.py
    python Ocr_OpenCV.py path/to/other_image.jpg
"""

import re
import sys
from pathlib import Path

try:
    from .receipt_preprocess import best_ocr      # when imported by Django
except ImportError:
    from receipt_preprocess import best_ocr       # when run on its own

# A price at the END of a line, e.g. "€1.55" or "-€0.50".
# Group 1 = minus sign (a discount), 2 = euros, 3 = cents.
# OCR sometimes reads "€" as "©", so both are accepted.
PRICE_END_RE = re.compile(r'(-)?\s*[€©]?\s*(\d{1,3})\s?[.,]\s?(\d{2})\s*$')
# Quantity at the start of a line, e.g. "1 Doritos ..."
QTY_START_RE = re.compile(r'^\s*(\d+)\s+')
# Any amount on a line, used for the Subtotal / Savings / TOTAL lines
MONEY_RE = re.compile(r'(\d{1,3})\s?[.,]\s?(\d{2})')


def tidy_name(text):
    """Remove OCR noise like '|' or '~' from the start and end of a name."""
    text = text.replace('|', ' ')                  # border noise from the photo
    text = re.sub(r'^[^A-Za-z0-9]+', '', text)
    text = re.sub(r'[^A-Za-z0-9)%.&]+$', '', text)
    return re.sub(r'\s+', ' ', text).strip()


def find_amount(lines, word):
    """Amount on the first line that starts with `word` (e.g. 'total')."""
    for line in lines:
        if line.lower().strip().startswith(word):
            found = MONEY_RE.findall(line)
            if found:
                euros, cents = found[-1]
                return float(f"{euros}.{cents}")
    return None


def parse_receipt(text):
    """
    Returns a dict with the items (qty, name, price, discount), any
    deposits charged, and the receipt's own subtotal / savings / total.
    """
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    items, fees = [], []

    # Skip the shop header: items start after the "VAT Number" line.
    start = 0
    for i, line in enumerate(lines):
        if "vat" in line.lower():
            start = i + 1
            break

    for line in lines[start:]:
        low = line.lower()
        if low.startswith("subtotal") or low.startswith("total"):
            break                                   # end of the item list

        price_m = PRICE_END_RE.search(line)
        price = float(f"{price_m.group(2)}.{price_m.group(3)}") if price_m else None
        last = items[-1] if items else None

        # Discount line, e.g. "Meal Deal -€0.50" -> belongs to the item above
        if price_m and price_m.group(1):
            if last:
                last["discount"] += price
            continue

        # Deposit line, e.g. "Deposit charged €0.15"
        if "deposit" in low and price is not None:
            fees.append({"name": "Deposit", "price": price})
            continue

        name = PRICE_END_RE.sub("", line) if price_m else line
        qty_m = QTY_START_RE.match(name)

        # New item, e.g. "1 Doritos Tangy Cheese Grab Bag €1.50"
        if qty_m:
            items.append({"qty": int(qty_m.group(1)),
                            "name": tidy_name(name[qty_m.end():]),
                            "price": price,
                            "discount": 0.0})
        # Second line of a long name, e.g. "Crisps 44g" or "330ml"
        elif last and re.search(r'[A-Za-z]', name):
            last["name"] = tidy_name(last["name"] + " " + name)
            if last["price"] is None:
                last["price"] = price

    return {
        "items": items,
        "fees": fees,
        "subtotal": find_amount(lines, "subtotal"),
        "savings": find_amount(lines, "savings"),
        "total": find_amount(lines, "total"),
    }


def check_total(parsed):
    """Add up the items and compare with the TOTAL printed on the receipt."""
    prices = sum(it["price"] for it in parsed["items"] if it["price"] is not None)
    discounts = sum(it["discount"] for it in parsed["items"])
    deposits = sum(f["price"] for f in parsed["fees"])
    calculated = round(prices - discounts + deposits, 2)

    if parsed["total"] is None:
        return calculated, "TOTAL line not read"
    if abs(calculated - parsed["total"]) < 0.01:
        return calculated, "items add up to the receipt TOTAL"
    return calculated, f"MISMATCH: items add up to €{calculated:.2f} but receipt says €{parsed['total']:.2f}"


def scan_receipt(image_path):
    """Called by the Django scan page: photo in, structured result out."""
    raw_text = best_ocr(str(image_path))
    parsed = parse_receipt(raw_text)
    parsed["calculated_total"], check = check_total(parsed)
    parsed["notes"] = [check]
    return parsed


def report(parsed):
    """Print the result in a readable way when run from the terminal."""
    print("\nItems:")
    for it in parsed["items"]:
        price = f"€{it['price']:.2f}" if it["price"] is not None else "price not read"
        deal = f"  (Meal Deal -€{it['discount']:.2f})" if it["discount"] else ""
        print(f"  {it['qty']} x {it['name']}  {price}{deal}")
    for fee in parsed["fees"]:
        print(f"  {fee['name']}  €{fee['price']:.2f}")
    print(f"\nCalculated total: €{parsed['calculated_total']:.2f}")
    for note in parsed["notes"]:
        print(f"Note: {note}")


if __name__ == "__main__":
    img = sys.argv[1] if len(sys.argv) > 1 else Path(__file__).parent / "Reciept1.jpeg"
    report(scan_receipt(img))
