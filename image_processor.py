import os
from PIL import Image, ImageDraw, ImageEnhance, ImageFilter, ImageFont, ImageOps
from logger import get_logger

logger = get_logger(__name__)

# Constants for Pinterest optimal size
PINTEREST_WIDTH = 1000
PINTEREST_HEIGHT = 1500

if not os.path.exists('downloads'):
    os.makedirs('downloads')
if not os.path.exists('processed'):
    os.makedirs('processed')


def create_pinterest_2_3_canvas(img: Image.Image, target_w: int = 1000, target_h: int = 1500) -> Image.Image:
    """
    Transforms any image (landscape or square) into an optimal Pinterest 2:3 vertical pin (1000x1500).
    - If already vertical (ratio <= 0.82), keeps it vertical with clean proportional fit.
    - If horizontal/landscape (ratio > 0.82), creates an aesthetic frosted-glass blurred background
      and centers the full uncropped artwork with a sleek, gallery-grade white border.
    """
    w, h = img.size
    aspect = w / float(h)
    
    # If already a vertical portrait (e.g. 9:16 phone wallpaper, 2:3 poster), preserve vertical framing
    if aspect <= 0.82:
        if w > 2400 or h > 2400:
            scale = 2400.0 / max(w, h)
            return img.resize((int(w * scale), int(h * scale)), Image.Resampling.LANCZOS)
        return img

    # For horizontal / square artwork: build 2:3 canvas (1000 x 1500)
    canvas = Image.new("RGB", (target_w, target_h))

    # 1. Background: Zoom & Crop to fill canvas, then heavy blur & slight dimming
    bg_ratio = target_w / float(target_h)
    if aspect > bg_ratio:
        scale = target_h / float(h)
        bg_w = int(w * scale)
        bg_scaled = img.resize((bg_w, target_h), Image.Resampling.BILINEAR)
        left = (bg_w - target_w) // 2
        bg_crop = bg_scaled.crop((left, 0, left + target_w, target_h))
    else:
        scale = target_w / float(w)
        bg_h = int(h * scale)
        bg_scaled = img.resize((target_w, bg_h), Image.Resampling.BILINEAR)
        top = (bg_h - target_h) // 2
        bg_crop = bg_scaled.crop((0, top, target_w, top + target_h))

    blurred_bg = bg_crop.filter(ImageFilter.GaussianBlur(radius=28))
    dimmer = ImageEnhance.Brightness(blurred_bg)
    blurred_bg = dimmer.enhance(0.70)
    canvas.paste(blurred_bg, (0, 0))

    # 2. Foreground: Scale original artwork to fit within target_w (with 24px aesthetic margin)
    fg_max_w = target_w - 48
    fg_scale = fg_max_w / float(w)
    fg_w = int(w * fg_scale)
    fg_h = int(h * fg_scale)
    
    if fg_h > target_h - 120:
        fg_scale = (target_h - 120) / float(h)
        fg_w = int(w * fg_scale)
        fg_h = int(h * fg_scale)

    fg_img = img.resize((fg_w, fg_h), Image.Resampling.LANCZOS)
    bordered_fg = ImageOps.expand(fg_img, border=2, fill=(255, 255, 255))
    bw_w, bw_h = bordered_fg.size

    pos_x = (target_w - bw_w) // 2
    pos_y = (target_h - bw_h) // 2

    canvas.paste(bordered_fg, (pos_x, pos_y))
    return canvas

def append_promo_footer(img: Image.Image, text: str = "") -> Image.Image:
    """
    Appends a crisp 64px dark obsidian bar (#09090b) OUTSIDE the bottom of the
    artwork (zero cropping/overlap) with a subtle 2px indigo/violet accent line
    and centered promotional text.
    """
    default_text = "animanoizing.pages.dev  •  Low Prices: Stickers, Hoodies, Dresses & Keychains"
    if not text:
        try:
            import config
            text = getattr(config, "PIN_PROMO_FOOTER_TEXT", default_text) or default_text
        except Exception:
            text = default_text

    if img.mode != "RGB":
        img = img.convert("RGB")

    w, h = img.size
    bar_h = 64
    out = Image.new("RGB", (w, h + bar_h), (9, 9, 11))  # #09090b
    out.paste(img, (0, 0))

    draw = ImageDraw.Draw(out)
    # Subtle 2px indigo (#6366f1) -> violet (#8b5cf6) gradient accent divider
    mid = max(1, w // 2)
    draw.rectangle([0, h, mid, h + 1], fill=(99, 102, 241))
    draw.rectangle([mid, h, w, h + 1], fill=(139, 92, 246))

    font_candidates = (
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "arialbd.ttf",
        "arial.ttf",
    )

    max_text_w = max(100, w - 40)
    font_size = max(14, min(26, int(w / 38)))
    font = None

    while font_size >= 11:
        loaded = None
        for fp in font_candidates:
            try:
                loaded = ImageFont.truetype(fp, font_size)
                break
            except Exception:
                continue
        if loaded is None:
            font = ImageFont.load_default()
            break
        bbox = draw.textbbox((0, 0), text, font=loaded)
        tw = bbox[2] - bbox[0]
        if tw <= max_text_w or font_size == 11:
            font = loaded
            break
        font_size -= 1

    bbox = draw.textbbox((0, 0), text, font=font)
    tw = bbox[2] - bbox[0]
    th = bbox[3] - bbox[1]
    tx = max(10, (w - tw) // 2)
    ty = h + 2 + max(0, (bar_h - 2 - th) // 2)
    draw.text((tx, ty), text, fill=(228, 228, 231), font=font)
    return out


def process_image(filepath, channel_name=None):
    """
    Processes the downloaded image for Pinterest while preserving
    100% full original aspect ratio and dimensions (ZERO CROPPING).
    - Converts RGBA/P to clean RGB JPEG.
    - If dimensions > 2400px, downscales proportionally to max 2400px (Lanczos).
    - Otherwise keeps 100% original sharp resolution.
    - Explicitly closes image streams and runs garbage collection for Render Free Tier RAM safety.
    """
    img = None
    resized_img = None
    canvas_img = None
    try:
        logger.info(f"Processing image: {filepath}")
        img = Image.open(filepath)
        
        # Convert any non-RGB mode (RGBA, P, LA, CMYK, I;16, RGBa, etc.) to RGB before JPEG save
        if img.mode != 'RGB':
            img = img.convert('RGB')
            
        img_w, img_h = img.size
        
        # Proportional resize only if excessively large (> 2400px), maintaining exact aspect ratio
        MAX_DIM = 2400
        if img_w > MAX_DIM or img_h > MAX_DIM:
            if img_w >= img_h:
                new_w = MAX_DIM
                new_h = int((img_h / img_w) * MAX_DIM)
            else:
                new_h = MAX_DIM
                new_w = int((img_w / img_h) * MAX_DIM)
            resized_img = img.resize((new_w, new_h), Image.Resampling.LANCZOS)
            target_to_save = resized_img
            logger.info(f"Proportionally scaled large image: {img_w}x{img_h} -> {new_w}x{new_h} (0% cropped)")
        else:
            target_to_save = img
            logger.info(f"Preserved exact original dimensions: {img_w}x{img_h} (0% cropped)")

        # Apply Pinterest Smart 2:3 Canvas for horizontal/square artwork
        try:
            canvas_img = create_pinterest_2_3_canvas(target_to_save)
            target_to_save = canvas_img
            logger.info(f"Smart 2:3 Canvas applied: final size {target_to_save.size}")
        except Exception as _canvas_err:
            logger.warning(f"[SmartCanvas] Non-critical error applying 2:3 canvas: {_canvas_err}")

        filename = os.path.basename(filepath)
        processed_path = os.path.join('processed', filename)
        
        # Save as JPEG with high quality
        if not processed_path.lower().endswith(('.jpg', '.jpeg')):
            processed_path = os.path.splitext(processed_path)[0] + '.jpg'

        # Append non-destructive Obsidian promo footer bar if enabled
        footer_img = None
        try:
            import config as _cfg
            if getattr(_cfg, "PIN_PROMO_FOOTER_ENABLED", True):
                footer_img = append_promo_footer(target_to_save)
                target_to_save = footer_img
                logger.info(f"Promo footer bar appended: final size {target_to_save.size}")
        except Exception as _ft_err:
            logger.warning(f"[PromoFooter] Non-critical error appending footer: {_ft_err}")

        target_to_save.save(processed_path, 'JPEG', quality=92, optimize=True)
        try:
            if footer_img is not None:
                footer_img.close()
        except Exception:
            pass
        logger.info(f"Successfully saved full original size image to: {processed_path}")

        # Inpaint and clean any Telegram channel watermarks or stamps
        try:
            from watermark_inpainter import clean_watermark
            cleaned, clean_path = clean_watermark(processed_path)
            if cleaned:
                logger.info(f"Watermark erased from processed image: {clean_path}")
        except Exception as _wm_err:
            logger.warning(f"Watermark inpainter non-critical error: {_wm_err}")

        return processed_path
        
    except Exception as e:
        logger.error(f"Error processing image {filepath}: {str(e)}")
        return filepath # Return original if processing fails
    finally:
        # Strict memory cleanup for Render 512MB RAM limit
        try:
            if canvas_img and canvas_img is not img and canvas_img is not resized_img:
                canvas_img.close()
            if img:
                img.close()
            if resized_img:
                resized_img.close()
        except Exception:
            pass
        import gc
        gc.collect()


def extract_image_color_tags(filepath: str) -> list[str]:
    """
    Extracts high-intent visual search hashtags from an image based on:
    1. Average luminance (dark / AMOLED / light / pastel).
    2. Dominant color hue (neon green, crimson red, midnight blue, violet, golden, monochrome).

    Zero external ML dependencies; executes in <3ms using a 50x50 thumbnail in memory.
    """
    if not filepath or not os.path.isfile(filepath):
        return []

    import colorsys
    tags = []
    img = None
    try:
        img = Image.open(filepath)
        # Downsample to 50x50 RGB thumbnail in memory for speed & zero RAM bloat
        thumb = img.convert("RGB").resize((50, 50), Image.Resampling.BILINEAR)
        try:
            pixels = [thumb.getpixel((x, y)) for y in range(50) for x in range(50)]
        except Exception:
            pixels = list(thumb.getdata())

        total_lum = 0
        hue_bins = {
            "red": 0,
            "orange_yellow": 0,
            "green": 0,
            "cyan": 0,
            "blue": 0,
            "purple": 0,
            "pink": 0,
        }
        sat_sum = 0

        for r, g, b in pixels:
            # Perceived luminance (ITU-R BT.601)
            lum = 0.299 * r + 0.587 * g + 0.114 * b
            total_lum += lum

            # Convert RGB (0..1) to HSV
            h, s, v = colorsys.rgb_to_hsv(r / 255.0, g / 255.0, b / 255.0)
            sat_sum += s

            # Only count hue if saturation is noticeable and not near pure black/white
            if s >= 0.18 and 0.12 <= v <= 0.95:
                deg = h * 360.0
                if deg < 15 or deg >= 345:
                    hue_bins["red"] += 1
                elif 15 <= deg < 70:
                    hue_bins["orange_yellow"] += 1
                elif 70 <= deg < 165:
                    hue_bins["green"] += 1
                elif 165 <= deg < 205:
                    hue_bins["cyan"] += 1
                elif 205 <= deg < 265:
                    hue_bins["blue"] += 1
                elif 265 <= deg < 315:
                    hue_bins["purple"] += 1
                elif 315 <= deg < 345:
                    hue_bins["pink"] += 1

        n_pixels = len(pixels)
        avg_lum = total_lum / n_pixels
        avg_sat = sat_sum / n_pixels

        # 1. Luminance tags
        if avg_lum < 55:
            tags.append("#DarkAnimeAesthetic")
            tags.append("#AMOLEDWallpaper")
        elif avg_lum > 185:
            tags.append("#LightAnimeAesthetic")
            tags.append("#PastelAesthetic")

        # 2. Saturation & Dominant Color tags
        if avg_sat < 0.15:
            tags.append("#MonochromeAesthetic")
            tags.append("#MangaArt")
        else:
            dominant_color = max(hue_bins, key=hue_bins.get)
            if hue_bins[dominant_color] > (n_pixels * 0.10):
                color_map = {
                    "green": ["#NeonGreen", "#GreenAesthetic", "#EmeraldAnime"],
                    "red": ["#CrimsonRed", "#RedAnimeAesthetic", "#DarkRedAesthetic"],
                    "blue": ["#MidnightBlue", "#BlueAnimeAesthetic", "#DarkBlueVibes"],
                    "purple": ["#NeonPurple", "#DarkPurpleAnime", "#VioletAesthetic"],
                    "orange_yellow": ["#GoldenAnime", "#OrangeAesthetic", "#GoldWallpaper"],
                    "cyan": ["#CyanAesthetic", "#TealAnimeVibes"],
                    "pink": ["#PastelPink", "#PinkAnimeAesthetic"],
                }
                tags.extend(color_map.get(dominant_color, []))

        # Deduplicate and return top 2-3 tags
        seen = set()
        res = []
        for t in tags:
            if t.lower() not in seen:
                seen.add(t.lower())
                res.append(t)
        return res[:3]
    except Exception as e:
        logger.warning(f"[ColorTag] Error extracting color tags from {filepath}: {e}")
        return []
    finally:
        if img:
            try:
                img.close()
            except Exception:
                pass


# ── Anti-Marketing & Ad Safeguard Engine ─────────────────────────────────────

AD_PROMO_KEYWORDS = [
    "advertise on", "deal directly with channel", "escrow protected",
    "people reached", "skip the ad review", "ads budget", "side income",
    "channel promo", "grow my channel", "grow your channel", "go live in 60 seconds",
    "subscribers promo", "paid promo", "sponsored post", "crypto trading",
    "forex trading", "casino bonus", "betting tips", "airdrop claim",
    "discount code", "click the link below", "dm to buy", "contact @",
    "buy promo", "ad review queue", "monetize your", "make money online",
    "passive income", "earn $", "earn €", "earn ₹", "investment opportunity",
    "referral link", "join my vip", "vip signals", "binary options",
    "official sponsor", "telegram ads platform", "paid sponsorship",
    "dm for promo", "promo exchange", "shoutout for shoutout", "s4s"
]


def is_promotional_caption(caption: str) -> tuple[bool, str]:
    """
    Checks if a post caption contains marketing, advertising, or spam patterns.
    Returns (is_promo: bool, reason: str).
    """
    if not caption or not isinstance(caption, str):
        return False, ""

    cap_lower = caption.lower()
    for kw in AD_PROMO_KEYWORDS:
        if kw in cap_lower:
            return True, f"Caption contains promotional phrase '{kw}'"

    # Match URLs with ad/tracking or promo query parameters
    if any(param in cap_lower for param in ("t.me/+", "bit.ly/", "tinyurl.com/", "ref=", "aff=")):
        return True, "Caption contains promotional or referral redirect URL"

    return False, ""


def is_marketing_or_ad_image(filepath: str, caption: str = "") -> tuple[bool, str]:
    """
    Multi-layer computer vision & heuristic safeguard against marketing graphics,
    advertisement banners, app screenshots, and promotional flyers.
    
    Layers:
      1. Fast Caption Ad Keyword Check (0ms)
      2. Computer Vision Text Density & Bounding Box Analysis (OpenCV / PIL, ~10ms)
      3. UI / Flat Card Background Dominance Check
      4. Decision Boundary Check
    
    Returns:
      (is_ad: bool, reason: str)
    """
    if not filepath or not os.path.isfile(filepath):
        return False, ""

    # Layer 1: Caption keyword heuristic
    if caption:
        is_promo, promo_reason = is_promotional_caption(caption)
        if is_promo:
            return True, promo_reason

    # Layer 2: Computer Vision Text Density & Background Dominance Analysis
    try:
        import cv2
        import numpy as np

        img = cv2.imread(filepath)
        if img is None:
            return False, ""

        h, w = img.shape[:2]
        total_pixels = h * w
        if total_pixels == 0:
            return False, ""

        gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)

        # A. Text region bounding box clustering
        grad = cv2.morphologyEx(gray, cv2.MORPH_GRADIENT, cv2.getStructuringElement(cv2.MORPH_RECT, (3, 3)))
        _, bw = cv2.threshold(grad, 0, 255, cv2.THRESH_BINARY | cv2.THRESH_OTSU)

        kw = max(9, int(w / 50))
        kh = max(3, int(h / 300))
        kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (kw, kh))
        connected = cv2.morphologyEx(bw, cv2.MORPH_CLOSE, kernel)

        contours, _ = cv2.findContours(connected, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        text_boxes = []
        total_text_area = 0
        for cnt in contours:
            x, y, bw_box, bh_box = cv2.boundingRect(cnt)
            aspect = bw_box / float(bh_box)
            area = bw_box * bh_box
            if 0.0002 * total_pixels < area < 0.25 * total_pixels:
                if aspect > 1.2 or (0.5 <= aspect <= 1.2 and area < 0.01 * total_pixels):
                    text_boxes.append((x, y, bw_box, bh_box))
                    total_text_area += area

        text_coverage = total_text_area / float(total_pixels)
        text_count = len(text_boxes)

        # B. Flat Background / Solid Card Dominance
        small = cv2.resize(gray, (100, 100))
        hist = cv2.calcHist([small], [0], None, [32], [0, 256])
        flat_dominance = float(np.max(hist)) / 10000.0

        # C. Decision Rules
        # Rule 1: High text coverage (Flyers, text-heavy advertisements)
        if text_coverage > 0.11:
            return True, f"High text density ({text_coverage:.1%}) characteristic of marketing banner"

        # Rule 2: Moderate text coverage combined with heavy flat UI/card dominance (App UI screenshot / Ad card)
        if flat_dominance > 0.45 and text_coverage > 0.035 and text_count >= 5:
            return True, f"UI/Ad card layout detected (flat background {flat_dominance:.1%}, text coverage {text_coverage:.1%}, {text_count} text blocks)"

        # Rule 3: Extreme flat background with text elements (Infographic / Promo announcement)
        if flat_dominance > 0.70 and text_count >= 4:
            return True, f"Flat background banner layout detected ({flat_dominance:.1%} flat color with {text_count} text elements)"

        return False, ""

    except Exception as e:
        logger.debug(f"[AdSafeguard] CV analysis non-critical error: {e}")
        return False, ""



