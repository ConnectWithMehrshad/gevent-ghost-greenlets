"""Draws the README charts from a demo run, as light and dark SVGs. No dependencies.

Run: python scripts/chart.py [results/latest.json]
"""

import json
import math
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FONT = 'system-ui, -apple-system, "Segoe UI", Helvetica, Arial, sans-serif'

THEMES = {
    "light": {
        "surface": "#ffffff",
        "border": "rgba(11,11,11,0.10)",
        "ink": "#191919",
        "ink_secondary": "#666666",
        "grid": "#e7e7e7",
        "baseline": "#c2c2c2",
        "without_fix": "#f47230",
        "with_fix": "#257de0",
        "no_harm": "#c2c2c2",
    },
    "dark": {
        "surface": "#0d1117",
        "border": "rgba(255,255,255,0.10)",
        "ink": "#efefef",
        "ink_secondary": "#9c9c9c",
        "grid": "#303030",
        "baseline": "#474747",
        "without_fix": "#e76624",
        "with_fix": "#338ced",
        "no_harm": "#5c5c5c",
    },
}


def svg(width: int, height: int, theme: dict, body: list[str], title: str) -> str:
    return "\n".join(
        [
            f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" '
            f'viewBox="0 0 {width} {height}" role="img" aria-label="{title}" font-family=\'{FONT}\'>',
            f"<title>{title}</title>",
            f'<rect x="0.5" y="0.5" width="{width - 1}" height="{height - 1}" rx="8" '
            f'fill="{theme["surface"]}" stroke="{theme["border"]}"/>',
            *body,
            "</svg>",
        ]
    )


def text(
    x: float, y: float, content: str, *, fill: str, size: int = 13, anchor: str = "start", weight: int = 400
) -> str:
    return (
        f'<text x="{x:.1f}" y="{y:.1f}" font-size="{size}" font-weight="{weight}" fill="{fill}" '
        f'text-anchor="{anchor}">{content}</text>'
    )


def header(theme: dict, title: str, subtitle: str) -> list[str]:
    return [
        text(24, 34, title, fill=theme["ink"], size=17, weight=600),
        text(24, 56, subtitle, fill=theme["ink_secondary"]),
    ]


def legend_item(x: float, y: float, color: str, label: str, theme: dict) -> list[str]:
    return [
        f'<line x1="{x}" y1="{y - 4}" x2="{x + 18}" y2="{y - 4}" '
        f'stroke="{color}" stroke-width="2" stroke-linecap="round"/>',
        text(x + 24, y, label, fill=theme["ink_secondary"]),
    ]


def wrong_totals_chart(results: dict, theme: dict) -> str:
    width, height = 760, 390
    left, right, top, bottom = 64, 168, 104, 330
    runs_without, runs_with = results["without_fix"], results["with_fix"]
    forks = runs_without[0]["forks"]
    highest = max(run["wrong_totals_after_each_fork"][-1] for run in runs_without)
    y_max = max(10, math.ceil(highest / 10) * 10)

    def x_at(fork: int) -> float:
        return left + (width - right - left) * fork / forks

    def y_at(value: float) -> float:
        return bottom - (bottom - top) * value / y_max

    body = header(
        theme,
        "Every fork is a dice roll",
        f"Orders with a wrong total, over {forks} forks. {len(runs_without)} runs without the fix, "
        f"{len(runs_with)} with it.",
    )
    body += legend_item(24, 84, theme["without_fix"], "Without the fix", theme)
    body += legend_item(164, 84, theme["with_fix"], "With the fix", theme)

    for value in range(0, y_max + 1, 10):
        y = y_at(value)
        line_color = theme["baseline"] if value == 0 else theme["grid"]
        body.append(
            f'<line x1="{left}" y1="{y:.1f}" x2="{width - right}" y2="{y:.1f}" stroke="{line_color}" stroke-width="1"/>'
        )
        body.append(text(left - 10, y + 4, str(value), fill=theme["ink_secondary"], size=12, anchor="end"))
    for fork in range(0, forks + 1, 10):
        body.append(text(x_at(fork), bottom + 20, str(fork), fill=theme["ink_secondary"], size=12, anchor="middle"))
    body.append(
        text(
            (left + width - right) / 2,
            bottom + 44,
            "Forks so far",
            fill=theme["ink_secondary"],
            size=12,
            anchor="middle",
        )
    )

    def staircase(values: list[int]) -> str:
        points = [(x_at(0), y_at(0))]
        previous = 0
        for fork, value in enumerate(values, start=1):
            points.append((x_at(fork), y_at(previous)))
            points.append((x_at(fork), y_at(value)))
            previous = value
        return " ".join(f"{x:.1f},{y:.1f}" for x, y in points)

    # Translucent, so where runs overlap the line gets darker instead of hiding the other run.
    for runs, color in ((runs_with, theme["with_fix"]), (runs_without, theme["without_fix"])):
        for run in runs:
            points = staircase(run["wrong_totals_after_each_fork"])
            body.append(
                f'<polyline points="{points}" fill="none" stroke="{color}" stroke-width="2" '
                f'stroke-opacity="0.8" stroke-linejoin="round"/>'
            )

    finals = sorted(run["wrong_totals_after_each_fork"][-1] for run in runs_without)
    label_x = x_at(forks) + 12
    body.append(text(label_x, y_at(finals[len(finals) // 2]) - 2, "Without the fix", fill=theme["ink"], weight=600))
    body.append(
        text(
            label_x,
            y_at(finals[len(finals) // 2]) + 15,
            f"{finals[0]}–{finals[-1]} per run",
            fill=theme["ink_secondary"],
            size=12,
        )
    )
    body.append(text(label_x, y_at(0) - 6, "With the fix: 0", fill=theme["ink"], weight=600))
    return svg(width, height, theme, body, "Every fork is a dice roll")


def damage_per_fork_chart(results: dict, theme: dict) -> str:
    width, height = 760, 330
    left, right, top, bottom = 64, 24, 96, 270
    damage = Counter()
    for run in results["without_fix"]:
        previous = 0
        for value in run["wrong_totals_after_each_fork"]:
            damage[min(value - previous, 3)] += 1
            previous = value
    total = sum(damage.values())
    harmful = total - damage[0]
    categories = [(0, "No harm"), (1, "1 wrong total"), (2, "2 wrong totals"), (3, "3 or more")]
    y_max = math.ceil(max(damage.values()) / 50) * 50

    body = header(
        theme,
        f"Without the fix, {harmful} of {total} forks corrupted at least one order",
        "Number of forks by what they did, across all runs without the fix",
    )
    slot = (width - left - right) / len(categories)
    bar_width = min(96, slot * 0.5)

    def y_at(value: float) -> float:
        return bottom - (bottom - top) * value / y_max

    for value in range(0, y_max + 1, 50):
        y = y_at(value)
        line_color = theme["baseline"] if value == 0 else theme["grid"]
        body.append(
            f'<line x1="{left}" y1="{y:.1f}" x2="{width - right}" y2="{y:.1f}" stroke="{line_color}" stroke-width="1"/>'
        )
        body.append(text(left - 10, y + 4, str(value), fill=theme["ink_secondary"], size=12, anchor="end"))

    for index, (key, label) in enumerate(categories):
        count = damage[key]
        center = left + slot * (index + 0.5)
        x, y = center - bar_width / 2, y_at(count)
        bar_height = bottom - y
        radius = min(4, bar_height)
        # Rounded only at the data end, square on the baseline.
        body.append(
            f'<path d="M{x:.1f},{bottom} V{y + radius:.1f} Q{x:.1f},{y:.1f} {x + radius:.1f},{y:.1f} '
            f"H{x + bar_width - radius:.1f} Q{x + bar_width:.1f},{y:.1f} {x + bar_width:.1f},{y + radius:.1f} "
            f'V{bottom} Z" fill="{theme["no_harm"] if key == 0 else theme["without_fix"]}"/>'
        )
        body.append(
            text(
                center, y - 8, f"{count} ({count / total:.0%})", fill=theme["ink"], size=13, anchor="middle", weight=600
            )
        )
        body.append(text(center, bottom + 20, label, fill=theme["ink_secondary"], size=12, anchor="middle"))
    return svg(width, height, theme, body, "Damage per fork")


def main() -> None:
    results_file = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "results" / "latest.json"
    results = json.loads(results_file.read_text())
    docs = ROOT / "docs"
    docs.mkdir(exist_ok=True)
    for name, theme in THEMES.items():
        (docs / f"wrong-totals-{name}.svg").write_text(wrong_totals_chart(results, theme) + "\n")
        (docs / f"damage-per-fork-{name}.svg").write_text(damage_per_fork_chart(results, theme) + "\n")
    print(f"Charts written to {docs}")


if __name__ == "__main__":
    main()
