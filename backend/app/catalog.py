"""Fixed lists shown in the forms."""

CROPS = {
    "paddy": "Paddy (rice)", "wheat": "Wheat", "maize": "Maize", "sugarcane": "Sugarcane", "cotton": "Cotton",
    "banana": "Banana", "groundnut": "Groundnut", "vegetables": "Vegetables",
}
CAUSES = {
    "flood": "Flood", "drought": "Drought", "storm": "Storm or hail", "pest": "Pests or disease",
    "fire": "Fire", "other": "Something else",
}
REASONS = {
    "not_covered": "The policy does not cover this damage",
    "form_error": "There is an error in the form",
    "photos_unclear": "The photos are missing or unclear",
    "damage_not_seen": "The evidence does not show enough damage",
    "duplicate": "This damage was already claimed",
    "other": "Another reason",
}
STATES = [
    "Andhra Pradesh", "Arunachal Pradesh", "Assam", "Bihar", "Chhattisgarh", "Goa", "Gujarat", "Haryana",
    "Himachal Pradesh", "Jharkhand", "Karnataka", "Kerala", "Madhya Pradesh", "Maharashtra", "Manipur",
    "Meghalaya", "Mizoram", "Nagaland", "Odisha", "Punjab", "Rajasthan", "Sikkim", "Tamil Nadu", "Telangana",
    "Tripura", "Uttar Pradesh", "Uttarakhand", "West Bengal", "Other",
]
RUPEE = 100  # paise

# Three made-up policies for the demo. Amounts are per hectare.
PRODUCTS = [
    dict(code="FLOOD-SHIELD", position=1, name="Flood Shield",
         summary="Pays when standing flood water damages the crop.",
         causes=["flood"], crops=["paddy", "wheat", "maize", "sugarcane", "banana", "vegetables"],
         cover_per_hectare=60_000 * RUPEE, premium_per_hectare=1_200 * RUPEE, trigger_bps=2000, duration_days=180),
    dict(code="SEASON-COVER", position=2, name="Season Cover",
         summary="Covers the weather risks of one growing season: flood, drought and storm.",
         causes=["flood", "drought", "storm"], crops=["paddy", "wheat", "maize", "cotton", "groundnut"],
         cover_per_hectare=45_000 * RUPEE, premium_per_hectare=900 * RUPEE, trigger_bps=3000, duration_days=150),
    dict(code="TOTAL-CARE", position=3, name="Total Crop Care",
         summary="The widest cover: weather, pests, disease and fire for a full year.",
         causes=["flood", "drought", "storm", "pest", "fire"],
         crops=["paddy", "wheat", "maize", "sugarcane", "cotton", "banana", "groundnut", "vegetables"],
         cover_per_hectare=75_000 * RUPEE, premium_per_hectare=2_100 * RUPEE, trigger_bps=2500, duration_days=365),
]


def rupees(paise: int) -> str:
    """₹1,50,000 with Indian digit grouping; paise only when there are any."""
    whole, rest = divmod(abs(paise), 100)
    digits = str(whole)
    head, tail = digits[:-3], digits[-3:]
    groups = []
    while len(head) > 2:
        groups.insert(0, head[-2:])
        head = head[:-2]
    if head:
        groups.insert(0, head)
    text = ",".join([*groups, tail])
    return ("-" if paise < 0 else "") + "₹" + text + (f".{rest:02d}" if rest else "")
