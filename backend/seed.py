"""Reproducible, invented ad performance. Amounts are PKR, never client data."""


def generate_ads() -> list[dict]:
    """Return 48 stable rows, including deliberately noncompliant hooks."""
    hooks = [
        "Meet your new everyday essential.",
        "Guaranteed results in just three days!",
        "A small upgrade for your morning routine.",
        "The best product in the entire world!",
        "Here is how Sana uses it every day.",
        "One thoughtful detail makes all the difference.",
        "You will never need another product again!",
        "Made for the moments that matter to you.",
    ]
    campaigns = ["Everyday Essentials", "Winter Launch", "Community Stories"]
    rows = []
    for number in range(1, 49):
        month = 10 + (number - 1) // 16
        day = 1 + ((number - 1) % 16) * 1
        spend = 18000 + ((number * 7919) % 72000)
        impressions = 65000 + ((number * 39503) % 380000)
        clicks = 400 + ((number * 239) % 6300)
        purchases = 12 + ((number * 37) % 190)
        # Ratios vary independently of spend and clicks, making rankings useful.
        revenue = purchases * (1250 + ((number * 211) % 2600))
        video = number % 3 != 0
        rows.append({
            "ad_id": f"AD-{number:04d}",
            "ad_name": f"{campaigns[(number - 1) % 3]} - creative {number:02d}",
            "campaign": campaigns[(number - 1) % 3],
            "format": "video" if video else "image",
            "duration_s": 15 + (number * 7) % 46 if video else None,
            "hook": hooks[(number - 1) % len(hooks)],
            "cta": "Shop now" if number % 4 else "Explore the collection",
            "launched_on": f"2026-{month:02d}-{day:02d}",
            "spend": spend,
            "impressions": impressions,
            "clicks": clicks,
            "purchases": purchases,
            "revenue": revenue,
        })
    return rows
