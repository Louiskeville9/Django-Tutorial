"""
OCR evaluation script for the Foody prototype (Section 6.4).

Runs every receipt photo in test_receipts/ through Tesseract twice:
    1. RAW       - the original photo (EXIF rotation fixed only), straight into Tesseract
    2. PROCESSED - the full pre-processing pipeline (best_ocr from receipt_preprocess.py)

Before scoring, each OCR output is cut down to the item section by matching
it against the first and last lines of the ground truth (see crop_to_truth).

Both outputs are compared to a hand-typed ground truth file to get the
Word Error Rate (WER) and Character Error Rate (CER). Tesseract uses the
same --psm 6 setting in both runs, so pre-processing is the only difference.

Folder layout:
    test_receipts/
        r01.jpg   <- photo of the receipt
        r01.txt   <- the item section typed out exactly as printed,
                    from the line after "VAT Number" down to the TOTAL line
        r02.jpg
        r02.txt
        ...

Usage (with the OCR venv active):
    pip install jiwer
    python evaluate_ocr.py                  # uses ./test_receipts
    python evaluate_ocr.py path/to/folder

Outputs:
    ocr_results.csv     one row per receipt + an AVERAGE row
    ocr_outputs/        the raw and processed OCR text for each receipt,
                        so you can see what Tesseract actually read
"""

import csv
import sys
import time
from difflib import SequenceMatcher
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src" / "OCR"))

import jiwer
import pytesseract
from PIL import Image, ImageOps

from receipt_preprocess import best_ocr
from Ocr_OpenCV import parse_receipt, check_total

IMAGE_TYPES = {".jpg", ".jpeg", ".png"}

# NFR2 targets from Section 3.6.3
CER_TARGET = 0.10
WER_TARGET = 0.20

# How close a line must be to count as the start / end of the item section
MIN_MATCH = 0.6


def similarity(target, line):
    """
    How well `line` contains `target` (0-1). Slides a window the length of
    target along the line so extra noise either side doesn't matter.
    """
    target, line = target.lower(), line.lower()
    if len(line) <= len(target):
        return SequenceMatcher(None, target, line).ratio()
    return max(SequenceMatcher(None, target, line[i:i + len(target)]).ratio()
                for i in range(len(line) - len(target) + 1))


def crop_to_truth(text, truth_lines):
    """
    Cut the OCR output down to the same section as the ground truth.

    The OCR line that best matches the first ground truth line is the start,
    and the line after it that best matches the last ground truth line
    (the TOTAL line) is the end. Matching on the text itself means a
    misread "VAT Number" or "TOTAL" doesn't make the whole receipt get
    compared. Everything between start and end is kept, so any noise or
    misreads inside the item section still count as errors.
    """
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    if not lines:
        return []

    def scores(target, candidates):
        # (window match, whole-line match) - the second breaks ties,
        # e.g. so "Subtotal: €5.52" doesn't win over "TOTAL: €5.07"
        return [(similarity(target, c),
                    SequenceMatcher(None, target.lower(), c.lower()).ratio())
                for c in candidates]

    first, last = truth_lines[0], truth_lines[-1]
    start_scores = scores(first, lines)
    start = max(range(len(lines)), key=start_scores.__getitem__)
    if start_scores[start][0] < MIN_MATCH:
        start = 0

    end_scores = scores(last, lines[start:])
    best_end = max(range(len(end_scores)), key=end_scores.__getitem__)
    end = start + best_end + 1 if end_scores[best_end][0] >= MIN_MATCH else len(lines)

    return lines[start:end]


def normalise(lines):
    """
    Same clean-up for the ground truth and both OCR outputs: lowercase,
    collapse repeated spaces, drop blank lines, join into one string.
    """
    cleaned = [" ".join(line.lower().split()) for line in lines]
    return " ".join(line for line in cleaned if line)


def raw_ocr(path):
    """Baseline: original photo with only the phone rotation fixed."""
    img = ImageOps.exif_transpose(Image.open(path)).convert("RGB")
    return pytesseract.image_to_string(img, config="--psm 6")


def score(reference, hypothesis):
    return jiwer.wer(reference, hypothesis), jiwer.cer(reference, hypothesis)


def main():
    folder = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).parent / "test_receipts"
    out_dir = Path(__file__).parent / "ocr_outputs"
    out_dir.mkdir(exist_ok=True)

    photos = sorted(p for p in folder.iterdir() if p.suffix.lower() in IMAGE_TYPES)
    if not photos:
        sys.exit(f"No receipt photos found in {folder}")

    rows, texts = [], []
    for photo in photos:
        truth_file = photo.with_suffix(".txt")
        if not truth_file.exists():
            print(f"Skipping {photo.name}: no ground truth file ({truth_file.name})")
            continue

        # The ground truth is already just the item section, so it is only normalised
        truth_lines = [l.strip() for l in truth_file.read_text(encoding="utf-8").splitlines() if l.strip()]
        truth = normalise(truth_lines)
        if not truth:
            print(f"Skipping {photo.name}: ground truth file is empty")
            continue

        print(f"\n{photo.name}")

        # Run 1: raw photo
        raw_text = raw_ocr(photo)
        raw_wer, raw_cer = score(truth, normalise(crop_to_truth(raw_text, truth_lines)))

        # Run 2: full pre-processing pipeline (timed for NFR1)
        t0 = time.perf_counter()
        proc_text = best_ocr(str(photo), verbose=False)
        proc_time = time.perf_counter() - t0
        proc_wer, proc_cer = score(truth, normalise(crop_to_truth(proc_text, truth_lines)))

        # Does the parsed receipt add up to its own TOTAL line?
        parsed = parse_receipt(proc_text)
        _, check = check_total(parsed)
        total_match = check.startswith("items add up")

        # Save what Tesseract read, useful for explaining errors in the report
        (out_dir / f"{photo.stem}_raw.txt").write_text(raw_text, encoding="utf-8")
        (out_dir / f"{photo.stem}_processed.txt").write_text(proc_text, encoding="utf-8")

        print(f"  raw:       WER {raw_wer:6.1%}   CER {raw_cer:6.1%}")
        print(f"  processed: WER {proc_wer:6.1%}   CER {proc_cer:6.1%}   ({proc_time:.1f}s)")
        print(f"  total check: {check}")

        texts.append((truth, normalise(crop_to_truth(raw_text, truth_lines)),
                        normalise(crop_to_truth(proc_text, truth_lines))))
        rows.append({
            "receipt": photo.stem,
            "raw_wer": raw_wer,
            "raw_cer": raw_cer,
            "processed_wer": proc_wer,
            "processed_cer": proc_cer,
            "processed_time_s": proc_time,
            "total_matched": total_match,
        })

    if not rows:
        sys.exit("No receipts were scored - check the .txt ground truth files.")

    # Averages
    n = len(rows)
    avg = {key: sum(r[key] for r in rows) / n
            for key in ("raw_wer", "raw_cer", "processed_wer", "processed_cer", "processed_time_s")}
    matched = sum(r["total_matched"] for r in rows)

    # CSV (percentages to 2 d.p., ready to copy into the report table)
    csv_path = Path(__file__).parent / "ocr_results.csv"
    fields = ["receipt", "raw_wer", "raw_cer", "processed_wer",
                "processed_cer", "processed_time_s", "total_matched"]
    with open(csv_path, "w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(["Receipt", "Raw WER %", "Raw CER %", "Processed WER %",
                            "Processed CER %", "Processing time (s)", "Total matched"])
        for r in rows + [{"receipt": "AVERAGE", **avg, "total_matched": f"{matched}/{n}"}]:
            writer.writerow([
                r["receipt"],
                f"{r['raw_wer'] * 100:.2f}",
                f"{r['raw_cer'] * 100:.2f}",
                f"{r['processed_wer'] * 100:.2f}",
                f"{r['processed_cer'] * 100:.2f}",
                f"{r['processed_time_s']:.1f}",
                r["total_matched"] if isinstance(r["total_matched"], str)
                else ("Yes" if r["total_matched"] else "No"),
            ])

    # Summary
    print("\n" + "=" * 60)
    print(f"Receipts tested: {n}")
    print(f"{'':12}{'WER':>10}{'CER':>10}")
    print("Average of each receipt's rate:")
    print(f"{'Raw':12}{avg['raw_wer']:>10.1%}{avg['raw_cer']:>10.1%}")
    print(f"{'Processed':12}{avg['processed_wer']:>10.1%}{avg['processed_cer']:>10.1%}")
    # Overall rates across every receipt (total errors / total words or characters),
    # less affected by one very bad receipt than the average of percentages
    refs = [t[0] for t in texts]
    print("Overall (all receipts pooled):")
    print(f"{'Raw':12}{jiwer.wer(refs, [t[1] for t in texts]):>10.1%}"
            f"{jiwer.cer(refs, [t[1] for t in texts]):>10.1%}")
    print(f"{'Processed':12}{jiwer.wer(refs, [t[2] for t in texts]):>10.1%}"
            f"{jiwer.cer(refs, [t[2] for t in texts]):>10.1%}")
    print(f"\nAverage processing time: {avg['processed_time_s']:.1f}s per receipt")
    print(f"Receipts matching their TOTAL: {matched}/{n}")
    print(f"\nNFR2 targets  -> CER < {CER_TARGET:.0%}: "
            f"{'MET' if avg['processed_cer'] < CER_TARGET else 'NOT MET'},  "
            f"WER < {WER_TARGET:.0%}: "
            f"{'MET' if avg['processed_wer'] < WER_TARGET else 'NOT MET'}")
    print(f"\nSaved {csv_path.name} and OCR text in {out_dir.name}/")


if __name__ == "__main__":
    main()
