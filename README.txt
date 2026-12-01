# Foody — Prototype

Foody is a receipt-to-pantry web app for shared households. A user photographs a grocery receipt, the app reads the items using OCR and adds them to a digital pantry, which is then used to track expiry dates and suggest recipes that reduce food waste.

This prototype is built with Django 5.0 and a Supabase (PostgreSQL) database, with Bootstrap 5 for styling. Receipt OCR uses Tesseract (via pytesseract), with OpenCV and Pillow for image pre-processing.

## Prerequisites

- Python 3.11
- Tesseract OCR installed on the system (this is separate from the Python packages)
  - macOS: `brew install tesseract`
  - Ubuntu/Debian: `sudo apt install tesseract-ocr`
  - Windows: install from https://github.com/UB-Mannheim/tesseract/wiki and add it to PATH
- Access to the Foody Supabase database (credentials go in `.env`, see below)

Check Tesseract is installed with:

```bash
tesseract --version
```

## Setup

1. Create and activate a virtual environment from the project root:

```bash
python3 -m venv venv
source venv/bin/activate        # Windows: venv\Scripts\activate
```

2. Install the Python dependencies:

```bash
pip install -r requirements.txt
```

3. Create a `.env` file in the project root with the following variables:

```
DJANGO_SECRET_KEY=your-secret-key
DJANGO_DEBUG=True
DB_NAME=postgres
DB_USER=your-supabase-user
DB_PASSWORD=your-supabase-password
DB_HOST=your-supabase-session-pooler-host
DB_PORT=5432
```

The database connects through the Supabase session pooler. The `.env` file is not included in the repository for security reasons.

4. Apply migrations and start the server:

```bash
cd src
python manage.py migrate
python manage.py runserver
```

The app runs at http://127.0.0.1:8000/

## Pages

| URL | Page |
|-----|------|
| `/` | Login |
| `/signup/` | Sign up |
| `/hello-world/` | Home |
| `/scan/` | Scan a receipt (upload image → OCR) |
| `/pantry/` | View pantry |
| `/recipes/` | Recipes |
| `/admin/` | Django admin |

## Project Structure

```
├── src/
│   ├── manage.py
│   ├── Foody/            # Project settings, URLs and views
│   ├── pantry/           # Pantry app (models generated from the Supabase schema)
│   ├── visits/           # Early test app from initial Django setup
│   ├── OCR/              # Receipt OCR pipeline used by the scan page
│   │   ├── receipt_preprocess.py   # OpenCV/Pillow pre-processing + Tesseract
│   │   └── Ocr_OpenCV.py           # Parses OCR text into receipt items
│   ├── templates/        # HTML templates (Bootstrap 5)
│   ├── static/           # CSS and images
│   └── media/receipts/   # Uploaded receipt images
├── OCR_Evaluation/       # OCR accuracy testing (not part of the web app)
└── requirements.txt
```

## OCR Evaluation

The `OCR_Evaluation/` folder contains the testing for the research question on how accurately Tesseract can read and parse items from thermal receipts. It runs the same OCR pipeline as the app (`src/OCR/`) over 11 test receipts. See `OCR_Evaluation/README.md` for how to run it and the results.

## Notes

- This is a prototype. Planned features not yet included: AI recipe generation, expiry alerts, household meal voting, and background processing with Celery and Redis.
- If OCR fails with `TesseractNotFoundError`, Tesseract is either not installed or not on PATH.