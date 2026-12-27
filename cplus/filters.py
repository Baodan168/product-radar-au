import json,re
from pathlib import Path
CONFIG=json.loads((Path(__file__).resolve().parents[1]/"config.json").read_text())
def is_forbidden(name, category=""):
    """Check if product matches forbidden categories."""
    text = (name + " " + category).lower()

    # --- Shared keyword sets ---
    PET_KEYWORDS = {'cat', 'dog', 'pet', 'kitten', 'puppy', 'ferret', 'rabbit', 'hamster', 'catnip', 'silvervine'}
    PARTY_KEYWORDS = {'party', 'decoration', 'costume', 'pirate', 'halloween', 'christmas', 'birthday', 'fancy dress', 'bachelorette', 'wedding'}
    PARTY_EXEMPT_KW = {'kids', 'dress', 'shirt', 'children', 'trousers'}  # clothing keywords exempted when party context

    # 2026-08-26 语境豁免：某些禁选词在特定容器/配件语境下是安全的
    # 数据驱动：rejected 数据命中 'cat'(2次)、'plug'(2次)、'light'(13次)
    # 其中 cat bowls/harness buckles 是容器/配件，不应被 'cat'/'buckle' 拦截
    # 注意：豁免表 key 必须与 CONFIG["forbidden_keywords"] 中的实际条目匹配
    CONTEXT_EXEMPTIONS = {
        # (禁选词, 豁免语境词) → 含豁免语境时跳过该禁选词
        'cat food': ('bowl', 'feeder', 'litter', 'tree', 'nip', 'collar', 'harness'),  # 猫用品≠猫粮
        'plug in': ('night', 'sensor', 'hook', 'adapter'),  # 墙面插件夜灯≠电源线
        'lighting': ('bulb', 'projector', 'switch', 'strand', 'night', 'outdoor'),  # LED灯泡/串灯/夜灯/户外灯≠灯具整机
        'light': ('bulb', 'projector', 'switch', 'strand', 'night', 'outdoor'),  # 同上
        'sensor': ('night', 'light', 'motion'),  # 感应夜灯≠安防设备
        'usb powered': ('hub', 'adapter', 'cable'),  # USB集线器≠电子产品
    }

    has_party = any(kw in text for kw in PARTY_KEYWORDS)

    # --- Special handling: "toy" ---
    has_toy = bool(re.search(r'(?<![a-z])toy(?:s)?(?![a-z])', text))
    if has_toy:
        has_pet = any(re.search(r'(?<![a-z])' + re.escape(kw) + r'(?![a-z])', text) for kw in PET_KEYWORDS)
        if not has_pet and not has_party:
            return True, "toy (非宠物/节日)"

    # --- Oversized bathroom products (too large for FBA small standard) ---
    OVERSIZE_HINTS = {'large capacity', 'extra large', '6 slot', '6 slots', '7 slot', '7 slots',
                      '8 slot', '8 slots', '9 slot', '9 slots', '10 slot', '10 slots',
                      'extra tall', 'super large', 'jumbo'}
    BATHROOM_HINTS = {'toothbrush', 'bathroom', 'shower', 'holder', 'organiser', 'organizer'}
    is_oversize_bathroom = (
        any(kw in text for kw in OVERSIZE_HINTS) and
        any(kw in text for kw in BATHROOM_HINTS)
    )

    # --- Main keyword loop ---
    for kw in CONFIG["forbidden_keywords"]:
        if kw == "toy":
            continue
        # Party exemption: skip clothing keywords for party/costume items
        if kw in PARTY_EXEMPT_KW and has_party:
            continue
        # Context exemption (2026-08-26): 检查是否在安全语境中
        exempt = False
        if kw in CONTEXT_EXEMPTIONS:
            for ctx in CONTEXT_EXEMPTIONS[kw]:
                if ctx in text:
                    exempt = True
                    break
        if exempt:
            continue
        # Oversize bathroom filter
        if kw == "electric" and is_oversize_bathroom:
            return True, f"oversize: {kw} + 体积过大"
        # Word-boundary matching
        pattern = r'(?<![a-z])' + re.escape(kw.strip()) + r'(?![a-z])' if kw.strip().isalpha() else re.escape(kw)
        if re.search(pattern, text):
            return True, kw

    # --- Volume/weight detection ---
    max_ml = 0
    max_l = 0
    max_weight_g = CONFIG.get("max_weight_g", 200)
    max_kg = max_weight_g / 1000
    CONTAINER_KEYWORDS = {'bottle', 'flask', 'tumbler', 'jug', 'carafe', 'pitcher', 'thermos', 'canteen', 'watering can'}
    is_container = any(kw in text for kw in CONTAINER_KEYWORDS)

    # Unfolded title dimensions are not package evidence.
    # --- OVERSIZE HINTS (products likely too large for small standard) ---
    OVERSIZE_KEYWORDS = {
        'large capacity', 'extra large', 'super large', 'jumbo', 'x-large', 'xxl',
        'giant', 'massive', 'oversized', '6 slot', '6 slots', '7 slot', '7 slots',
        '8 slot', '8 slots', '9 slot', '9 slots', '10 slot', '10 slots',
    }
    if any(kw in text for kw in OVERSIZE_KEYWORDS):
        return True, f"oversize: 关键词标记为超大体积"

    if not is_container:
        vol_match = re.search(r'(\d+(?:\.\d+)?)\s*(?:l\b|litre|litres|liter|liters)', text)
        if vol_match and float(vol_match.group(1)) > max_l:
            return True, f"体积 {vol_match.group(0)} (>{max_l*1000:.0f}ml)"
        ml_match = re.search(r'(\d+)\s*ml', text)
        if ml_match and int(ml_match.group(1)) > max_ml:
            return True, f"体积 {ml_match.group(0)} (>{max_ml}ml)"

    kg_match = re.search(r'(\d+(?:\.\d+)?)\s*kg', text)
    if kg_match and float(kg_match.group(1)) > max_kg:
        return True, f"重量 {kg_match.group(0)} (>{max_kg*1000:.0f}g)"
    g_match = re.search(r'(\d+)\s*(?:g\b|grams?)', text)
    if g_match and int(g_match.group(1)) > max_weight_g:
        return True, f"重量 {g_match.group(0)} (>{max_weight_g}g)"

    # 统一返回元组 (forbidden, reason)，调用方无需再做 isinstance 判断
    return False, ""
