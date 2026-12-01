# OCR Evaluation

This folder tests how accurately Tesseract reads the item section of thermal grocery receipts. It answers the research question: how accurately can Tesseract read and parse items on thermal receipts? It is separate from the web app, but it tests the same OCR pipeline the app uses (`src/OCR/`).

## What it does

Each receipt photo in `test_receipts/` is run through Tesseract twice:

1. **Raw** – the original photo with only the phone rotation fixed
2. **Processed** – the full pre-processing pipeline (`best_ocr` from `src/OCR/receipt_preprocess.py`)

Both runs use the same Tesseract setting (`--psm 6`), so pre-processing is the only difference between them.

Each output is cropped to the item section and compared against a hand-typed ground truth to get:

- **WER** (Word Error Rate) – the share of words read wrong, missing or added
- **CER** (Character Error Rate) – the same at character level

WER can go above 100% when Tesseract adds a lot of extra words that aren't on the receipt.

The script also times the processed run (NFR1), checks the results against the NFR2 targets (CER < 10%, WER < 20%), and checks whether the parsed items add up to the receipt's own TOTAL line.

## Folder layout

```
OCR_Evaluation/
├── evaluate_ocr.py     # the evaluation script
├── test_receipts/      # r01.jpg + r01.txt (ground truth), r02..., etc.
├── ocr_outputs/        # what Tesseract read for each receipt (raw and processed)
└── ocr_results.csv     # results per receipt + an AVERAGE row
```

Each ground truth `.txt` file is the item section typed out exactly as printed, from the line after "VAT Number" down to the TOTAL line.

## How to run

Follow the setup in the main README first, including installing Tesseract. Then, with the project's virtual environment active:

```bash
cd OCR_Evaluation
python evaluate_ocr.py
```

To test a different folder of receipts:

```bash
python evaluate_ocr.py path/to/folder
```

## Test conditions

| Receipt | Conditions |
|---|---|
| r01 | Good light, dark background |
| r02 | Dim light, folded |
| r03 | Dim light, folded |
| r04 | Good light |
| r05 | Good light |
| r06 | Good light |
| r07 | Good light |
| r08 | Good light, creased |
| r09 | Good light |
| r10 | Good light, slight fading |
| r11 | Good light |

## Results

See `ocr_results.csv` for the full table. Averaged across 11 receipts:

| | WER | CER |
|---|---|---|
| Raw | 253.2% | 134.2% |
| Processed | 32.1% | 11.2% |

Pre-processing cut the error rates sharply on every receipt, but neither NFR2 target was met on average (CER 11.2% against a 10% target, WER 32.1% against 20%).
Individually, 9 of the 11 receipts met the CER target and 4 met the WER target.
The two that missed the CER target were r03 (dim light, folded), the worst result overall, and r10 (slight fading), where Tesseract added many extra words to the raw output, which is why its raw WER is over 1000%.
Processing took about 3 seconds per receipt (timings vary slightly between runs).
None of the 11 parsed receipts added up exactly to their TOTAL line, so item parsing still needs work.
The files in `ocr_outputs/` show exactly what Tesseract read for each receipt.