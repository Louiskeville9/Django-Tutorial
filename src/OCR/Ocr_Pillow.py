"""
OCR engine (Pillow-only preprocessing) for a Tesco receipt.

Reads whatever items are actually on the receipt - there is NO hardcoded
product list driving it any more. Light Pillow preprocessing, then
Tesseract, then a line parser that pulls out "<qty> <name> <price>" lines
and checks them against the receipt's own Subtotal / Savings / TOTAL.

It also saves a picture of every preprocessing step (named after the
receipt) and one combined montage, so you can see what the cleanup is
doing to the image before Tesseract reads it.

Usage:
    python3 Ocr_Pillow.py
    python3 Ocr_Pillow.py path/to/other_image.jpg
    python3 Ocr_Pillow.py Reciept2.jpeg --no-steps   # don't save the step images
    python3 Ocr_Pillow.py Reciept2.jpeg --no-show    # save them but don't open a viewer
"""

import re
import sys
from pathlib import Path

from PIL import Image, ImageOps, ImageDraw, ImageFont
import pytesseract

DEFAULT_IMAGE = "Reciept2.jpeg"
SHOW_STEPS = True            # save a picture of each preprocessing step
TARGET_WIDTH = 2200          # Tesseract reads receipts best around this width

# --- price / quantity patterns -------------------------------------------
# A price with a currency symbol in front, anywhere on the line:
# "€1.55", "-€0.60", "£3,99". Group 1 = leading minus-ish sign (= a
# discount), 2 = euros, 3 = cents. Requiring the "€/£/©" in front stops it
# matching noise numbers (a weight like "45g", OCR junk) - the trade-off is
# that a price whose "€" OCR turned into a "6" or "E" gets missed.
PRICE_RE = re.compile(r'([-—–~]+)?\s*[€©£]\s*(\d{1,3})\s?[.,]\s?(\d{2})')
# Quantity at the start of a line, e.g. "2 Coca Cola". OCR reads "1" as i or l.
QTY_START_RE = re.compile(r'^[^A-Za-z0-9]{0,3}([1-9]|[il])\s+(?=\S)')
SUBTOTAL_RE = re.compile(r'sub\s*total', re.IGNORECASE)
MONEY_RE = re.compile(r'(\d{1,3})\s?[.,]\s?(\d{2})(?!\d)')


# ----------------------------------------------------- preprocessing steps
def preprocess(image: Image.Image, recorder=None) -> Image.Image:
    """Light Pillow-only cleanup to help OCR on a receipt photo."""
    image = ImageOps.exif_transpose(image)                 # fix phone rotation
    if recorder:
        recorder.add("Original (rotation fixed)", image)

    image = image.convert("L")                             # grayscale
    if recorder:
        recorder.add("Grayscale", image)

    # Resize to a sensible width. A blind 2x on an already-huge phone photo
    # actually makes OCR worse (and slow); scaling toward TARGET_WIDTH gives
    # Tesseract characters at a height it reads well.
    w, h = image.size
    scale = TARGET_WIDTH / w
    image = image.resize((max(1, int(w * scale)), max(1, int(h * scale))), Image.LANCZOS)
    if recorder:
        recorder.add("Resized to target width", image, note=f"{image.width}x{image.height}px")

    image = ImageOps.autocontrast(image, cutoff=1)         # stretch contrast
    if recorder:
        recorder.add("Autocontrast", image)
    return image


# --------------------------------------------------------- text / parsing
def clean_text(raw_text: str) -> str:
    """Strip trailing whitespace on each line and drop blank-only lines."""
    lines = [line.rstrip() for line in raw_text.splitlines()]
    return "\n".join(line for line in lines if line.strip() != "")


def tidy_name(text: str) -> str:
    """Clean a product name: drop border noise and leading/trailing junk."""
    text = text.replace('|', ' ')
    text = re.sub(r'\s+', ' ', text)
    text = re.sub(r'^[^A-Za-z0-9]+', '', text)
    text = re.sub(r'[^A-Za-z0-9)%.&]+$', '', text)
    return text.strip()


def is_summary_line(low: str) -> bool:
    """First line of the totals section - items stop here."""
    return bool(SUBTOTAL_RE.search(low)) or "savings" in low or low.strip().startswith("total")


def find_amount(lines, is_match):
    """First amount on the first line matching is_match (or on the next line)."""
    for i, line in enumerate(lines):
        if is_match(line.lower()):
            for candidate in lines[i:i + 2]:
                found = MONEY_RE.findall(candidate)
                if found:
                    euros, cents = found[-1]
                    return float(f"{euros}.{cents}")
    return None


def parse_receipt(text: str):
    """
    Read the real items off the receipt. Returns a dict of items (each:
    qty, name, price, discount) plus the receipt's own subtotal / savings /
    total.
    """
    lines = text.splitlines()
    items = []

    # Skip the shop header: it ends at the "VAT Number: ..." line.
    start = 0
    for i, line in enumerate(lines[:14]):
        if re.search(r'vat\s*n|number\s*:|store.?locator', line, re.IGNORECASE):
            start = i + 1

    for line in lines[start:]:
        low = line.lower()
        if is_summary_line(low):
            break

        prices = list(PRICE_RE.finditer(line))     # every "€x.xx" on the line
        is_deal = "meal" in low and "deal" in low
        negatives = [m for m in prices if m.group(1)]
        last = items[-1] if items else None

        # --- discount line ("Meal Deal -€0.60", or any negative amount)
        if is_deal or negatives:
            if last is not None and prices:
                m = (negatives or prices)[-1]
                last["discount"] += float(f"{m.group(2)}.{m.group(3)}")
            continue

        # --- line with a price on it: the rightmost "€x.xx" is the line total,
        #     and the text before it is the product name.
        if prices:
            m = prices[-1]
            price = float(f"{m.group(2)}.{m.group(3)}")
            name_src = line[:m.start()]
            qty_m = QTY_START_RE.match(name_src)
            qty = 1
            if qty_m:
                g = qty_m.group(1)
                qty = 1 if g in ("i", "l") else int(g)
                name_src = name_src[qty_m.end():]
            name = tidy_name(name_src)
            if not re.search(r'[A-Za-z]{3}', name):
                # a price on its own line belongs to the item above it
                if last is not None and last["price"] is None:
                    last["price"] = price
                continue
            items.append({"qty": qty, "name": name, "price": price, "discount": 0.0})
            continue

        # --- quantity line with the price missing/unreadable
        qty_m = QTY_START_RE.match(line)
        if qty_m and re.search(r'[A-Za-z]{3}', line[qty_m.end():]):
            g = qty_m.group(1)
            qty = 1 if g in ("i", "l") else int(g)
            items.append({"qty": qty, "name": tidy_name(line[qty_m.end():]),
                          "price": None, "discount": 0.0})
            continue

        # --- wrapped description line ("Assorted", "Potato Crisps 45g")
        if last is not None and re.search(r'[A-Za-z]{3}', line):
            last["name"] = tidy_name(last["name"] + " " + line)

    return {
        "items": items,
        "subtotal": find_amount(lines, lambda l: bool(SUBTOTAL_RE.search(l))),
        "savings": find_amount(lines, lambda l: "savings" in l),
        "total": find_amount(lines, lambda l: l.strip().startswith("total")
                             and not SUBTOTAL_RE.search(l)),
    }


def repair(parsed):
    """
    If exactly one item's price was unreadable and we know the Subtotal,
    the missing price must be Subtotal minus the others. Returns notes.
    """
    notes = []
    items, subtotal = parsed["items"], parsed["subtotal"]
    missing = [it for it in items if it["price"] is None]
    if len(missing) == 1 and subtotal is not None:
        others = sum(it["price"] for it in items if it["price"] is not None)
        fixed = round(subtotal - others, 2)
        if fixed > 0:
            missing[0]["price"] = fixed
            notes.append(f"price of '{missing[0]['name']}' filled in from the "
                         f"Subtotal line (€{fixed:.2f})")
    return notes


def report(parsed, notes):
    """Print the items and reconcile the totals against the receipt's own."""
    items = parsed["items"]

    print("Items:")
    for it in items:
        price = f"€{it['price']:.2f}" if it["price"] is not None else "price not read"
        extra = f"  (discount -€{it['discount']:.2f})" if it["discount"] else ""
        print(f"  {it['qty']} x {it['name']}  {price}{extra}")

    gross = sum(it["price"] for it in items if it["price"] is not None)
    discounts = sum(it["discount"] for it in items)
    computed_total = gross - discounts

    print(f"\nSubtotal (before discounts): €{gross:.2f}", end="")
    if parsed["subtotal"] is not None:
        ok = abs(gross - parsed["subtotal"]) < 0.01
        print(f"   receipt says €{parsed['subtotal']:.2f} {'OK' if ok else 'MISMATCH'}")
    else:
        print()
    if discounts:
        print(f"Discounts (Meal Deal / promotions): -€{discounts:.2f}", end="")
        if parsed["savings"] is not None:
            ok = abs(discounts - parsed["savings"]) < 0.01
            print(f"   receipt says -€{parsed['savings']:.2f} {'OK' if ok else 'MISMATCH'}")
        else:
            print()
    print(f"Total spent: €{computed_total:.2f}", end="")
    if parsed["total"] is not None:
        ok = abs(computed_total - parsed["total"]) < 0.01
        print(f"   receipt TOTAL €{parsed['total']:.2f} {'OK' if ok else 'MISMATCH'}")
    else:
        print("   (receipt TOTAL line not read)")
    for note in notes:
        print(f"Note: {note}")
    print()


# ------------------------------------------------------- step recorder
class StepRecorder:
    """
    Keeps a copy of the image after each preprocessing step, then saves
    them as numbered PNGs plus one combined montage so the whole process
    can be seen at a glance.
    """

    def __init__(self, folder=".", prefix=""):
        self.folder = Path(folder)
        self.prefix = f"{prefix}_" if prefix else ""     # e.g. "Reciept2_"
        self.steps = []                                  # list of (title, RGB image)

    def add(self, title, img, note=None):
        n = len(self.steps) + 1
        print(f"  Step {n}: {title}" + (f"  ({note})" if note else ""))
        im = img.convert("RGB")
        max_side = 1400                                  # keep memory/file size sane
        if max(im.size) > max_side:
            s = max_side / max(im.size)
            im = im.resize((int(im.width * s), int(im.height * s)), Image.LANCZOS)
        self.steps.append((title, im))

    def _font(self, size=20):
        for name in ("/System/Library/Fonts/Supplemental/Arial.ttf",
                     "/System/Library/Fonts/Helvetica.ttc",
                     "/Library/Fonts/Arial.ttf", "DejaVuSans.ttf", "Arial.ttf"):
            try:
                return ImageFont.truetype(name, size)
            except OSError:
                continue
        try:
            return ImageFont.load_default(size)
        except TypeError:                                # older Pillow
            return ImageFont.load_default()

    def _panel(self, idx, title, img, panel_h=620):
        """One image scaled to a fixed height with a dark title bar on top."""
        s = panel_h / img.height
        body = img.resize((max(1, int(img.width * s)), panel_h), Image.LANCZOS)
        bar_h = 40
        width = max(body.width, 300)                     # min width so the title fits
        panel = Image.new("RGB", (width, bar_h + panel_h), (40, 40, 40))
        panel.paste(body, ((width - body.width) // 2, bar_h))
        draw = ImageDraw.Draw(panel)
        draw.text((8, 9), f"{idx}. {title}"[:40], fill=(255, 255, 255), font=self._font())
        draw.rectangle([0, 0, width - 1, bar_h + panel_h - 1], outline=(90, 90, 90), width=3)
        return panel

    def montage(self, per_row=4):
        """All steps in order, left to right then top to bottom."""
        panels = [self._panel(i, t, im) for i, (t, im) in enumerate(self.steps, 1)]
        pad = 8
        rows = []
        for r in range(0, len(panels), per_row):
            group = panels[r:r + per_row]
            row_w = sum(p.width for p in group) + pad * (len(group) + 1)
            row_h = max(p.height for p in group) + pad * 2
            row = Image.new("RGB", (row_w, row_h), (60, 60, 60))
            x = pad
            for p in group:
                row.paste(p, (x, pad))
                x += p.width + pad
            rows.append(row)
        width = max(r.width for r in rows)
        canvas = Image.new("RGB", (width, sum(r.height for r in rows)), (60, 60, 60))
        y = 0
        for r in rows:
            canvas.paste(r, (0, y))
            y += r.height
        return canvas

    def save(self, name="process"):
        self.folder.mkdir(parents=True, exist_ok=True)
        for i, (title, img) in enumerate(self.steps, 1):
            slug = re.sub(r"[^a-z0-9]+", "_", title.lower()).strip("_")
            img.save(self.folder / f"{self.prefix}{i:02d}_{slug}.png")
        path = self.folder / f"{name}.png"
        self.montage().save(path)
        return path

    def show(self, name="process", open_viewer=True):
        path = self.save(name)
        print(f"\n  Saved {len(self.steps)} step images + {path}")
        if open_viewer:
            try:
                Image.open(path).show()
            except Exception as exc:                      # no viewer available
                print(f"  (could not open a viewer: {exc}; open {path} yourself)")
        return path


# ---------------------------------------------------------------- main
def main():
    flags = [a for a in sys.argv[1:] if a.startswith("--")]
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    show_steps = SHOW_STEPS and "--no-steps" not in flags
    open_viewer = "--no-show" not in flags

    image_path = Path(args[0]) if args else Path(DEFAULT_IMAGE)
    if not image_path.exists():
        print(f"Could not find image: {image_path}")
        sys.exit(1)

    print(f"Reading: {image_path}")
    recorder = (StepRecorder(Path(__file__).resolve().parent, prefix=image_path.stem)
                if show_steps else None)

    image = Image.open(image_path)
    processed = preprocess(image, recorder)

    raw_text = pytesseract.image_to_string(processed, config="--psm 6")
    formatted_text = clean_text(raw_text)

    print("\n" + "=" * 40)
    print(" RAW OCR TEXT")
    print("=" * 40 + "\n")
    print(formatted_text)

    parsed = parse_receipt(formatted_text)
    notes = repair(parsed)

    print("\n" + "=" * 40)
    print(" PARSED ITEMS")
    print("=" * 40 + "\n")
    report(parsed, notes)

    if recorder:
        recorder.show(name=f"{image_path.stem}_pillow_preprocessing", open_viewer=open_viewer)


if __name__ == "__main__":
    main()
