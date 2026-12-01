"""
Receipt image preprocessing for OCR (prototype version).

Pipeline (each step is its own function so it can be tested/tuned alone):
    1. load_image         - read file, fix phone rotation (EXIF)
    2. find_receipt_quad  - find the bright paper strip in the photo (Otsu + RANSAC)
    3. warp_receipt       - perspective-flatten it into a straight rectangle
    4. normalise_scale    - resize so the text is the height Tesseract likes
    5. deskew             - straighten tilted text (whole page + per band)
    6. make_variants      - plain contrast and CLAHE versions
    7. best_ocr           - run Tesseract on each version, keep the best text

Usage from another script:
    from receipt_preprocess import best_ocr
    text = best_ocr("Reciept1.jpeg")
"""

import re

import cv2
import numpy as np
import pytesseract
from PIL import Image, ImageOps

# A capital letter should be roughly this many pixels tall for Tesseract.
TARGET_TEXT_HEIGHT = 32
# If detection finds something smaller than this share of the photo,
# assume it failed and fall back to the whole image.
MIN_RECEIPT_AREA_RATIO = 0.08

# Something that looks like a price, e.g. "€1.55", "-€0.50", "7.00"
PRICE_RE = re.compile(r"[-]?\s*[€$£]?\s*\d{1,3}\s?[.,]\s?\d{2}\b")


# ---------------------------------------------------------------- 1. load
def load_image(path):
    """Read an image as BGR numpy array, applying the EXIF rotation."""
    pil = ImageOps.exif_transpose(Image.open(path)).convert("RGB")
    return cv2.cvtColor(np.array(pil), cv2.COLOR_RGB2BGR)


# ------------------------------------------------------------ 2. find paper
def order_corners(pts):
    """Return 4 points as top-left, top-right, bottom-right, bottom-left."""
    pts = np.asarray(pts, dtype="float32").reshape(4, 2)
    s = pts.sum(axis=1)
    d = np.diff(pts, axis=1).ravel()
    return np.array([pts[np.argmin(s)], pts[np.argmin(d)],
                        pts[np.argmax(s)], pts[np.argmax(d)]], dtype="float32")


def _robust_line(ys, xs, tol=6.0, iters=400, seed=0):
    """
    Fit x = a*y + b with RANSAC: try lots of lines through random pairs of
    edge points and keep the one most points agree with. Rows ruined by a
    shadow, a finger or a neighbouring receipt don't agree with each other,
    so they get ignored. Returns (a, b, inlier_mask).
    """
    rng = np.random.default_rng(seed)
    n = len(ys)
    i = rng.integers(0, n, iters)
    j = rng.integers(0, n, iters)
    dy = ys[j] - ys[i]
    ok = np.abs(dy) > 50                       # pairs must be far apart
    i, j, dy = i[ok], j[ok], dy[ok]
    a = (xs[j] - xs[i]) / dy
    b = xs[i] - a * ys[i]
    # residual of every point against every candidate line
    res = np.abs(xs[None, :] - (a[:, None] * ys[None, :] + b[:, None]))
    counts = (res < tol).sum(axis=1)
    best = int(np.argmax(counts))
    inl = res[best] < tol
    a, b = np.polyfit(ys[inl], xs[inl], 1)     # refine on the inliers
    return a, b, np.abs(xs - (a * ys + b)) < tol


def find_receipt_quad(img, debug=None):
    """
    Find the 4 corners of the receipt paper. Works on a small copy for
    speed, then scales the corners back up. Returns None if nothing
    receipt-like is found.

    Steps: bright + low-saturation mask -> biggest blob (filled) -> fit a
    straight line to its left edge and to its right edge using only rows
    that agree -> top/bottom are where those edges are both trustworthy.
    """
    h, w = img.shape[:2]
    scale = 1000 / max(h, w)
    small = cv2.resize(img, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
    H, W = small.shape[:2]
    if debug is not None:
        debug["small"] = small

    # Paper = bright AND low colour saturation. Wood, skin etc. fail one test.
    hsv = cv2.cvtColor(small, cv2.COLOR_BGR2HSV)
    sat, val = hsv[..., 1], hsv[..., 2]
    blur = cv2.GaussianBlur(val, (9, 9), 0)
    otsu, _ = cv2.threshold(blur, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    mask = ((blur > otsu) & (sat < 90)).astype("uint8") * 255

    # Close the gaps made by printed text so the paper is one solid blob.
    k = cv2.getStructuringElement(cv2.MORPH_RECT, (15, 15))
    mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, k)
    mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN,
                            cv2.getStructuringElement(cv2.MORPH_RECT, (9, 9)))

    contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    if not contours:
        return None
    biggest = max(contours, key=cv2.contourArea)
    if cv2.contourArea(biggest) < MIN_RECEIPT_AREA_RATIO * H * W:
        return None
    filled = np.zeros_like(mask)
    cv2.drawContours(filled, [biggest], -1, 255, cv2.FILLED)
    if debug is not None:
        debug["mask"] = filled

    # Left / right edge of the blob on every row.
    rows = np.where(filled.any(axis=1))[0]
    lefts = np.array([np.argmax(filled[y] > 0) for y in rows], dtype=float)
    rights = np.array([W - 1 - np.argmax(filled[y, ::-1] > 0) for y in rows], dtype=float)
    ys = rows.astype(float)
    if len(ys) < 50:
        return None

    la, lb, l_ok = _robust_line(ys, lefts)
    ra, rb, r_ok = _robust_line(ys, rights)
    good = l_ok | r_ok
    if good.sum() < 30:
        return None
    # Top/bottom of the receipt = first/last rows where an edge agrees.
    top, bottom = ys[good].min(), ys[good].max()
    # A receipt cut off by the photo border runs to the border.
    if bottom > H - 25:
        bottom = H - 1
    if top < 25:
        top = 0

    quad = np.array([[la * top + lb, top], [ra * top + rb, top],
                     [ra * bottom + rb, bottom], [la * bottom + lb, bottom]])
    if debug is not None:
        debug["quad_small"] = order_corners(quad)
    return order_corners(quad / scale)


# -------------------------------------------------------------- 3. warp
def warp_receipt(img, quad):
    """Flatten the receipt quad into an upright rectangle."""
    tl, tr, br, bl = quad
    width = int(max(np.linalg.norm(tr - tl), np.linalg.norm(br - bl)))
    height = int(max(np.linalg.norm(bl - tl), np.linalg.norm(br - tr)))
    dst = np.array([[0, 0], [width - 1, 0],
                    [width - 1, height - 1], [0, height - 1]], dtype="float32")
    M = cv2.getPerspectiveTransform(quad, dst)
    out = cv2.warpPerspective(img, M, (width, height), flags=cv2.INTER_CUBIC)
    # Receipts are tall and thin; if we ended up sideways, turn it upright.
    if out.shape[1] > out.shape[0]:
        out = cv2.rotate(out, cv2.ROTATE_90_CLOCKWISE)
    return out


# ------------------------------------------------------------- 4. scale
def estimate_text_height(gray):
    """Median height of the character-sized blobs on the page."""
    bw = cv2.adaptiveThreshold(gray, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C,
                                cv2.THRESH_BINARY_INV, 41, 15)
    n, _, stats, _ = cv2.connectedComponentsWithStats(bw, connectivity=8)
    hs = [stats[i, cv2.CC_STAT_HEIGHT] for i in range(1, n)
            if 6 < stats[i, cv2.CC_STAT_HEIGHT] < 120
            and 3 < stats[i, cv2.CC_STAT_WIDTH] < 120]
    return float(np.median(hs)) if len(hs) > 50 else None


def normalise_scale(img):
    """Resize so characters are ~TARGET_TEXT_HEIGHT px tall."""
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    # Estimate on a copy capped to a sane size so huge photos stay fast.
    probe_scale = min(1.0, 2000 / max(gray.shape))
    probe = cv2.resize(gray, None, fx=probe_scale, fy=probe_scale,
                    interpolation=cv2.INTER_AREA) if probe_scale < 1 else gray
    th = estimate_text_height(probe)
    if th:
        factor = TARGET_TEXT_HEIGHT / (th / probe_scale)
    else:                                  # fallback: fixed receipt width
        factor = 1800 / img.shape[1]
    factor = float(np.clip(factor, 0.2, 3.0))
    interp = cv2.INTER_AREA if factor < 1 else cv2.INTER_CUBIC
    return cv2.resize(img, None, fx=factor, fy=factor, interpolation=interp)


# ------------------------------------------------------------ 5. deskew
# Straightens tilted text
def shear_rows(gray, angles_deg):
    """
    Level the text by sliding each pixel up/down by (x - centre) * tan(angle),
    where the angle can be different for every row. angles_deg has one value
    per row of the image.
    """
    # Height and width (Grey Scale)
    h, w = gray.shape

    # meshgrid() creates two arrays holding every pixels (x, y)
    X, Y = np.meshgrid(np.arange(w, dtype=np.float32), np.arange(h, dtype=np.float32))
    tilt = np.tan(np.deg2rad(angles_deg)).astype(np.float32)[:, None]

    # source is y + (x - centre) . tan(angle)
    return cv2.remap(gray, X, Y + (X - w / 2) * tilt, cv2.INTER_CUBIC,
                    borderMode=cv2.BORDER_REPLICATE)

# Bad angle (projection profile)
def _band_angle(bw_band, max_angle):
    """Best tilt for one horizontal band, and how much sharper it gets."""
    h = bw_band.shape[0]

    def sharpness(angle):
        out = shear_rows(bw_band, np.full(h, angle, np.float32))
        return float(np.var(out.sum(axis=1, dtype=np.float64)))

    coarse = np.arange(-max_angle, max_angle + 0.01, 1.0)
    best = coarse[int(np.argmax([sharpness(a) for a in coarse]))]
    fine = np.arange(best - 1.0, best + 1.01, 0.25)
    scores = [sharpness(a) for a in fine]
    return fine[int(np.argmax(scores))], max(scores) / (sharpness(0.0) + 1e-9)


def deskew_local(gray, max_angle=12.0, band=360, step=180):
    """
    Straighten tilted text lines, allowing the tilt to change down the page.

    A curled or bent receipt is not tilted by one angle: in Receipt 1 the top
    lines slope about 5 degrees while the bottom ones are level. So the page
    is cut into overlapping horizontal bands, the best tilt is found for each
    band (the angle that makes the text rows line up into the sharpest
    stripes), odd bands are smoothed out, and every row is then levelled by
    its own angle.
    """
    scale = min(1.0, 900 / gray.shape[1])
    small = cv2.resize(gray, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
    bw = cv2.adaptiveThreshold(small, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C,
                            cv2.THRESH_BINARY_INV, 31, 12)
    band_px, step_px = int(band * scale), int(step * scale)
    centres, angles, gains = [], [], []
    for y0 in range(0, max(1, bw.shape[0] - band_px + 1), step_px):
        angle, gain = _band_angle(bw[y0:y0 + band_px], max_angle)
        centres.append((y0 + band_px / 2) / scale)
        angles.append(angle)
        gains.append(gain)
    centres, angles, gains = map(np.array, (centres, angles, gains))

    # Trust bands with a clear gain that are not stuck at the search limit
    # (a big logo or barcode can give a silly answer); others borrow from
    # their neighbours.
    ok = (gains > 1.05) & (np.abs(angles) < max_angle - 0.5)
    if ok.sum() == 0:
        return gray
    angles = np.interp(centres, centres[ok], angles[ok])
    padded = np.pad(angles, 2, mode="edge")                      # median of 5
    angles = np.array([np.median(padded[i:i + 5]) for i in range(len(angles))])
    angles = np.convolve(np.pad(angles, 1, mode="edge"), np.ones(3) / 3, "valid")
    per_row = np.interp(np.arange(gray.shape[0]), centres, angles).astype(np.float32)
    if np.abs(per_row).max() < 0.3:
        return gray
    return shear_rows(gray, per_row)


def deskew_global(gray, max_angle=10.0):
    """
    Straighten tilted text lines. Try small rotation angles and keep the one
    where the dark pixels line up into the sharpest horizontal bands (when
    lines are level, the row-by-row ink totals swing between high and low
    the most). Done on a small copy for speed.
    """
    scale = min(1.0, 800 / max(gray.shape))
    small = cv2.resize(gray, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
    bw = cv2.adaptiveThreshold(small, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C,
                               cv2.THRESH_BINARY_INV, 31, 12)
    h, w = bw.shape

    def sharpness(angle):
        M = cv2.getRotationMatrix2D((w / 2, h / 2), angle, 1.0)
        rot = cv2.warpAffine(bw, M, (w, h), flags=cv2.INTER_LINEAR)
        return float(np.var(rot.sum(axis=1, dtype=np.float64)))

    coarse = np.arange(-max_angle, max_angle + 0.01, 1.0)
    best = max(coarse, key=sharpness)
    fine = np.arange(best - 1.0, best + 1.01, 0.25)
    best = max(fine, key=sharpness)
    if abs(best) < 0.3:
        return gray
    H, W = gray.shape
    M = cv2.getRotationMatrix2D((W / 2, H / 2), best, 1.0)
    return cv2.warpAffine(gray, M, (W, H), flags=cv2.INTER_CUBIC,
                            borderMode=cv2.BORDER_REPLICATE)


# ----------------------------------------------------- 6. lighting variants
def make_variants(gray):
    """
    Different cleaned-up versions of the same receipt; the best one is
    chosen later by OCR score. Plain autocontrast usually wins on clean
    photos, CLAHE (local contrast) helps when there is a strong shadow.
    """
    plain = cv2.normalize(gray, None, 0, 255, cv2.NORM_MINMAX)
    clahe = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8)).apply(gray)
    return {"plain": plain, "clahe": clahe}


# ------------------------------------------------------------- 7. OCR
def prepare(path):
    """
    Run steps 1-5. Returns two cleaned grayscale versions of the receipt:
    one straightened per band (fixes curled paper) and one with a single
    rotation for the whole page (safer on flat receipts).
    """
    img = load_image(path)
    quad = find_receipt_quad(img)
    if quad is not None:
        img = warp_receipt(img, quad)
    else:
        print("  (receipt not detected - using the whole photo)")
    img = normalise_scale(img)
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    return {"local": deskew_local(gray), "global": deskew_global(gray)}


def run_tesseract(img):
    """
    Plain Tesseract call. --psm 6 tells it to treat the image as one block
    of text, which suits a receipt (one column of lines).
    """
    return pytesseract.image_to_string(img, config="--psm 6")


def best_ocr(path, verbose=True):
    """
    Full pipeline. Tesseract reads each cleaned version of the receipt
    (2 deskew versions x 2 contrast versions = 4 reads) and the text with
    the most price-like strings is kept, since that is the read that
    picked up the most item lines.
    """
    best_text, best_count = "", -1
    for geo_name, gray in prepare(path).items():
        for var_name, variant in make_variants(gray).items():
            text = run_tesseract(variant)
            count = len(PRICE_RE.findall(text))
            if verbose:
                print(f"  {geo_name}/{var_name}: {count} prices found")
            if count > best_count:
                best_text, best_count = text, count
    return best_text


if __name__ == "__main__":
    import sys
    print(best_ocr(sys.argv[1]))
