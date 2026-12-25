"""Reference metadata for the Vietnam-localised Online Retail II benchmark.

Everything in this module is deterministic. Product categories are a
keyword-based approximation built from the cleaned product descriptions;
province assignment is a weighted hash over a customer (or guest invoice)
identifier; holidays cover the transformed 2020-12-01..2022-12-09 window.
"""

from __future__ import annotations

import re
from datetime import date, timedelta

# Fixed conversion rate, chosen once so every monetary value scales by the
# same factor. 1 GBP = 30,000 VND (roughly the 2010-2011 average).
GBP_TO_VND = 30_000

# Shift the whole timeline by 11 calendar years = 4,018 days = 574 weeks.
# Every date maps to the same month/day/time 11 years later, every weekday is
# unchanged, and the leap-day pattern stays the same. The range moves from
# 2009-12-01..2011-12-09 to 2020-12-01..2022-12-09.
DATE_SHIFT_DAYS = 4_018

VND_TIMEZONE = "Asia/Ho_Chi_Minh"

# Stock codes that are fees, postage, manual adjustments, or test entries,
# not physical products. Matching is on upper(trim(stock_code)).
NON_PRODUCT_CODES = frozenset(
    {
        "ADJUST",
        "ADJUST2",
        "AMAZONFEE",
        "B",
        "BANK CHARGES",
        "C2",
        "CRUK",
        "D",
        "DOT",
        "M",
        "PAD",
        "PADS",
        "POST",
        "S",
        "TEST001",
    }
)
NON_PRODUCT_CODE_PREFIXES = ("GIFT_0001_",)

# Category slugs, Vietnamese display labels, and description patterns.
# Patterns are checked in this exact order; the first match wins.
CATEGORY_PATTERNS: list[tuple[str, str, str]] = [
    (
        "lighting_candles",
        "Đèn & nến",
        r"\b(?:CANDLES?|T-?LIGHTS?|TEA\s*LIGHTS?|LANTERNS?|LAMPS?|LAMPSHADES?"
        r"|NIGHT\s*LIGHTS?|CHANDELIERS?|SCONCES?|STRING\s*LIGHTS?|FAIRY\s*LIGHTS?"
        r"|LED\s*LIGHTS?|OIL\s*BURNERS?|LIGHT\s*BULBS?|LIGHTS?)\b",
    ),
    (
        "kitchen_dining",
        "Nhà bếp & bàn ăn",
        r"\b(?:MUGS?|CUPS?|SAUCERS?|PLATES?|BOWLS?|CUTLERY|SPOONS?|FORKS?|KNIVES"
        r"|KNIFE|TEAPOTS?|COFFEE|TEA|SUGAR|JARS?|TINS?|TRAYS?|BAKING|CAKE\s+CASES?"
        r"|CAKE\s+STANDS?|APRONS?|OVEN\s+GLOVES?|TEA\s+TOWELS?|NAPKINS?"
        r"|PLACEMATS?|COASTERS?|LUNCHBOX(?:ES)?|LUNCH\s+BOX(?:ES)?|KITCHEN|DINNER"
        r"|BREAKFAST|EGG\s+CUPS?|CHOPSTICKS?|STRAWS?|ICE\s+CUBES?"
        r"|BOTTLE\s+OPENERS?|CORKSCREWS?|GRATERS?|MEASURING|WHISKS?|ROLLING\s+PINS?"
        r"|CASSEROLES?|SKILLETS?|PANS?|CANISTERS?|BISCUITS?|COOKIES?|EGG\s+TIMERS?"
        r"|WATER\s+BOTTLES?|DRINK\s+BOTTLES?|MILK\s+BOTTLES?|OIL\s+BOTTLES?|JUGS?"
        r"|PITCHERS?|GLASS(?:ES)?|TUMBLERS?|JAM|HONEY|CHEESE|BUTTER|SALT|PEPPER"
        r"|MORTAR|PESTLE|COLANDER|SIEVE|MIXING\s+BOWLS?|CAKE\s+TINS?"
        r"|COOKIE\s+CUTTERS?|PIZZA|SANDWICH|TOAST|FRUIT\s+BOWLS?|SALAD|SERVING"
        r"|TEA\s+SET|DINNER\s+SET|CUTLERY\s+SET)\b",
    ),
    (
        "textiles",
        "Hàng dệt & nội thất mềm",
        r"\b(?:CUSHIONS?|THROWS?|BLANKETS?|TOWELS?|CURTAINS?|BEDDING|DUVETS?"
        r"|PILLOWS?|RUGS?|MATS?|DOORMATS?|DOOR\s+MATS?|FABRICS?|SHEETS?"
        r"|TAPESTRY|QUILTS?|SEAT\s+PADS?|BATH\s+MATS?|BEACH\s+TOWELS?|COTTON"
        r"|LINEN|TEXTILE)\b",
    ),
    (
        "bath_beauty",
        "Tắm & làm đẹp",
        r"\b(?:SOAPS?|BATH\s+SALTS?|HAND\s+CREAMS?|LIP\s+BALMS?|MASSAGE|BEAUTY"
        r"|COMBS?|HAIR\s+BRUSH(?:ES)?|WASHBAGS?|WASH\s+BAGS?|TOILETRIES"
        r"|PERFUMES?|FRAGRANCES?|MANICURE|PEDICURE|NAIL|COSMETICS?|BATHROOM"
        r"|TOOTHBRUSH|TOOTHPASTE|TISSUES?|VANITY|BODY\s+WASH|SHOWER|DEODORANT"
        r"|MOISTURISER)\b",
    ),
    (
        "stationery_party",
        "Văn phòng phẩm & tiệc",
        r"\b(?:NOTEBOOKS?|NOTE\s*BOOKS?|NOTEPADS?|NOTE\s*PADS?|JOURNALS?|DIARIES"
        r"|DIARY|PENS?|PENCILS?|MARKERS?|CRAYONS?|GIFT\s+WRAPS?|GIFT\s+TAGS?"
        r"|STICKERS?|ENVELOPES?|GREETING\s+CARDS?|CARDS?|PAPER|BUNTING|PARTY"
        r"|BALLOONS?|GARLANDS?|SHARPENERS?|ERASERS?|RULERS?|MAGNETS?|MEMO"
        r"|PHOTO\s+ALBUMS?|CALENDARS?|STAMPS?|CHALKBOARD|BLACKBOARD|STATIONERY"
        r"|POSTCARDS?|INVITATIONS?|PINATA|CONFETTI|STREAMERS?|CAKE\s+TOPPERS?"
        r"|WRAPPING|TISSUE\s+PAPER|PAPER\s+PLATES?|PAPER\s+CUPS?"
        r"|PAPER\s+NAPKINS?|PAPER\s+TABLEWARE|ORIGAMI|CRAFT|COLOURING|DRAWING"
        r"|SKETCH|PENCIL\s+CASES?)\b",
    ),
    (
        "bags_accessories",
        "Túi xách & phụ kiện",
        r"\b(?:BAGS?|HANDBAGS?|TOTES?|POUCHES?|PURSES?|WALLETS?|LUGGAGE"
        r"|SUITCASES?|UMBRELLAS?|PARASOLS?|SCARVES?|SCARF|GLOVES?|HATS?|HAIR"
        r"|JEWELLERY|NECKLACES?|BRACELETS?|EARRINGS?|BROOCH(?:ES)?|KEY\s*RINGS?"
        r"|KEYRINGS?|KEY\s*FOBS?|BELTS?|SHOES?|BOOTS?|SLIPPERS?|SUNGLASSES"
        r"|WATCHES?|WRIST\s*WATCH(?:ES)?|HAMPER(?:S)?)\b",
    ),
    (
        "toys_kids",
        "Đồ chơi & trẻ em",
        r"\b(?:TOYS?|GAMES?|PUZZLES?|DOLLS?|TEDDY|PLAY|KIDS?|CHILD(?:'S|S|REN)?"
        r"|BABY|BIBS?|RATTLES?|SKIPPING|BALLS?|TRAIN\s+SETS?|PLAYHOUSE|STACKING"
        r"|JIGSAWS?|DOMINOES|CHESS|DRAUGHTS|KITE|FRISBEE|WIND\s*UP"
        r"|CRAFT\s+KIT|BUILDING\s+BLOCKS?|WOODEN\s+TOY|EDUCATIONAL|SORTING"
        r"|ABACUS|MARBLES|YO[- ]?YO|SPINNING\s+TOP|ROBOT)\b",
    ),
    (
        "pet_supplies",
        "Đồ dùng thú cưng",
        r"\b(?:DOG|DOGS|CAT|CATS|PUPPY|KITTEN|PET|PETS|COLLARS?|LEADS?"
        r"|LITTER|SCRATCHER|FEEDING\s+(?:BOWL|MAT)|PET\s+SUPPLIES)\b",
    ),
    (
        "garden_outdoor",
        "Sân vườn & ngoài trời",
        r"\b(?:GARDEN|GARDENS?|PLANTS?|PLANTERS?|FLOWER\s+POTS?|WATERING"
        r"|SEEDS?|BIRD\s+(?:HOUSE|FEEDER|BATH|BOX)|OUTDOOR|PICNIC|HAMMOCK"
        r"|BEACH|SPADES?|KNEELING|WIND\s+CHIMES?|WINDMILLS?|GNOMES?|PATIO"
        r"|BARBECUE|BBQ|STEPPING\s+STONE|GREENHOUSE|TROWELS?|RAKES?|CAMPING"
        r"|TORCH(?:ES)?|FLOWER)\b",
    ),
    (
        "home_decor_storage",
        "Trang trí nhà & lưu trữ",
        r"\b(?:FRAMES?|MIRRORS?|CLOCKS?|VASES?|ORNAMENTS?|DECORATIONS?"
        r"|DECORATIVE|SIGNS?|HOOKS?|SHELVES?|SHELVING|STORAGE|BOXES?|BOX"
        r"|BASKETS?|TRINKETS?|FIGURES?|STATUES?|WALL\s+ART|PLAQUES?"
        r"|PHOTO\s+FRAMES?|DOOR\s+STOPS?|DOORSTOPS?|DRAWERS?|HANGERS?"
        r"|COAT\s+RACKS?|CANDLE\s+HOLDERS?|INCENSE|DIFFUSERS?|POTPOURRI"
        r"|T-?LIGHT\s+HOLDERS?|MONEY\s+BANK|PIGGY\s+BANK|MONEYBOX|MONEY\s+BOX"
        r"|MAGNETIC|WALL|HANGING|HOLDER|CADDY|ORGANISER|ORGANIZER|DISPENSER"
        r"|TISSUE\s+BOX|PHONE|KEY\s+BOX|JEWELLERY\s+BOX|TRINKET\s+BOX"
        r"|SEWING\s+BOX)\b",
    ),
]

NON_PRODUCT_CATEGORY = ("non_product", "Dịch vụ & phi sản phẩm")
OTHER_CATEGORY = ("other_giftware", "Quà tặng khác")

SEASONAL_PATTERN = re.compile(
    r"\b(?:CHRISTMAS|XMAS|SANTA|REINDEER|ADVENT|SNOWMAN|SNOWFLAKE|HOLLY"
    r"|MISTLETOE|NOEL|EASTER|HALLOWEEN|VALENTINE|MOTHER'?S\s+DAY"
    r"|FATHER'?S\s+DAY|ST\s+PATRICK|4TH\s+JULY)\b"
)

_COMPILED_CATEGORIES = [
    (slug, label, re.compile(pattern)) for slug, label, pattern in CATEGORY_PATTERNS
]


def normalize_stock_code(value: str | None) -> str:
    """Canonical stock code: trimmed and upper-cased."""
    return (value or "").strip().upper()


def is_non_product_code(stock_code: str) -> bool:
    return stock_code in NON_PRODUCT_CODES or stock_code.startswith(
        NON_PRODUCT_CODE_PREFIXES
    )


def classify_product(stock_code: str, description: str | None) -> dict[str, object]:
    """Return category metadata for a normalized stock code and description."""
    if is_non_product_code(stock_code):
        slug, label = NON_PRODUCT_CATEGORY
        return {
            "product_category": slug,
            "product_category_vi": label,
            "is_non_product": True,
            "is_seasonal": False,
        }

    text = (description or "").upper()
    slug, label = OTHER_CATEGORY
    for candidate_slug, candidate_label, pattern in _COMPILED_CATEGORIES:
        if pattern.search(text):
            slug, label = candidate_slug, candidate_label
            break

    return {
        "product_category": slug,
        "product_category_vi": label,
        "is_non_product": False,
        "is_seasonal": bool(SEASONAL_PATTERN.search(text)),
    }


# Weighted synthetic province assignment (per 1,000 customers). Weights are a
# benchmark assumption, not an official population or sales distribution.
PROVINCES: list[tuple[str, str, int]] = [
    ("Ho Chi Minh City", "Mien Nam", 288),
    ("Ha Noi", "Mien Bac", 230),
    ("Hai Phong", "Mien Bac", 52),
    ("Da Nang", "Mien Trung", 46),
    ("Can Tho", "Mien Nam", 35),
    ("Dong Nai", "Mien Nam", 46),
    ("Binh Duong", "Mien Nam", 46),
    ("Ba Ria - Vung Tau", "Mien Nam", 23),
    ("Khanh Hoa", "Mien Trung", 23),
    ("Lam Dong", "Mien Trung", 21),
    ("Quang Ninh", "Mien Bac", 21),
    ("Thanh Hoa", "Mien Bac", 25),
    ("Nghe An", "Mien Bac", 25),
    ("Bac Ninh", "Mien Bac", 25),
    ("Thua Thien Hue", "Mien Trung", 17),
    ("Quang Nam", "Mien Trung", 17),
    ("Binh Dinh", "Mien Trung", 17),
    ("Ha Tinh", "Mien Bac", 14),
    ("Quang Ngai", "Mien Trung", 14),
    ("Thai Nguyen", "Mien Bac", 15),
]
assert sum(weight for _, _, weight in PROVINCES) == 1_000


def province_for_bucket(bucket: int) -> tuple[str, str]:
    """Map an integer bucket in [0, 999] to (province, region)."""
    if not 0 <= bucket < 1000:
        raise ValueError(f"bucket out of range: {bucket}")
    running = 0
    for province, region, weight in PROVINCES:
        running += weight
        if bucket < running:
            return province, region
    raise AssertionError("province weights do not cover bucket range")


# --- Vietnamese calendar metadata -----------------------------------------

# Public holidays that have fixed Gregorian dates, plus lunar-based holidays
# listed explicitly for the years covered by the shifted dataset. Observed
# compensatory days are not modelled; these are the core statutory dates.
FIXED_PUBLIC_HOLIDAYS: dict[tuple[int, int], str] = {
    (1, 1): "New Year's Day",
    (4, 30): "Reunification Day",
    (5, 1): "International Labour Day",
    (9, 2): "National Day",
}

# Tet (Lunar New Year) dates and the broad shopping window around them.
TET_DATES: dict[int, date] = {
    2021: date(2021, 2, 12),
    2022: date(2022, 2, 1),
}

# Hung Kings' Commemoration (10th day of the 3rd lunar month).
HUNG_KINGS_DAYS: dict[int, date] = {
    2021: date(2021, 4, 21),
    2022: date(2022, 4, 10),
}

HOLIDAY_YEARS = (2021, 2022)


def vn_holiday_for(day: date) -> tuple[bool, str | None, bool]:
    """Return (is_public_holiday, holiday_name, is_tet_period) for a date.

    The Tet period spans 7 days before through 7 days after Tet day so that
    leading-up-to-Tet shopping and post-Tet activity can be compared without
    claiming an official day off.
    """
    tet_period = False
    tet_day = TET_DATES.get(day.year)
    if tet_day and abs((day - tet_day).days) <= 7:
        tet_period = True

    if day.month == 1 and day.day == 1 and day.year in HOLIDAY_YEARS:
        return True, "New Year's Day", tet_period
    if day == HUNG_KINGS_DAYS.get(day.year):
        return True, "Hung Kings' Commemoration Day", tet_period
    for holiday_year in HOLIDAY_YEARS:
        tet_day = TET_DATES[holiday_year]
        # Core Tet days: Tet Eve, Tet day, and the two following days.
        if (
            tet_day - timedelta(days=1)
            <= day
            <= tet_day + timedelta(days=2)
        ):
            return True, "Tet Holiday", tet_period
    fixed_name = FIXED_PUBLIC_HOLIDAYS.get((day.month, day.day))
    if fixed_name and day.year in HOLIDAY_YEARS:
        return True, fixed_name, tet_period
    return False, None, tet_period
