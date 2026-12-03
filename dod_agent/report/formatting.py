"""Number, currency and markdown formatting shared by every report section."""

from __future__ import annotations

from typing import Dict, List

from dod_agent.models import Verdict

VERDICT_EMOJI = {
    Verdict.STRONG_CANDIDATE: "🟢",
    Verdict.RESEARCH_FURTHER: "🟡",
    Verdict.POTENTIALLY_ATTRACTIVE: "🟡",
    Verdict.WATCHLIST: "🔵",
    Verdict.HIGH_QUALITY_BUT_EXPENSIVE: "🟠",
    Verdict.LOW_CONVICTION: "⚪",
    Verdict.IGNORE: "🔴",
}


SCORE_BAR_CHARS = 20


def fmt_usd(x) -> str:
    """Dollar amount for prices / per-share values: cents below $10 ($0.84, $7.25), whole dollars above;
    the sign goes before the $ (-$2.58)."""
    if x is None:
        return "—"
    body = f"${abs(x):,.2f}" if abs(x) < 10 else f"${abs(x):,.0f}"
    return f"-{body}" if x < 0 else body


def _moat_label(rating) -> str:
    """"None" is a real rating (no moat), not a missing value."""
    if not rating:
        return "—"
    return "No moat" if str(rating).strip() == "None" else str(rating)


def fmt_pct(x) -> str:
    """Signed whole percent; values that round to zero read "+0%" (never "-0%")."""
    if x is None:
        return "—"
    return "+0%" if abs(x) < 0.5 else f"{x:+.0f}%"


def _bar(score: float, max_score: float = 100, width: int = 20) -> str:
    filled = int(round(score / max_score * width))
    return "█" * filled + "░" * (width - filled)


def _fmt_millions(v: float) -> str:
    if v >= 1000:
        return f"${v/1000:.1f}B"
    return f"${v:.0f}M"


def _score_table_row(label: str, score: float, weight_pct: int) -> str:
    return f"| {label:<30} | {score:>6.1f}/100 | {weight_pct:>4}% | {_bar(score)} |"


def _fmt_implied_growth(d, decimals: int = 0) -> str:
    """Reverse-DCF growth, marked ≥/≤ when the solver hit its search bound."""
    g = getattr(d, "implied_growth_rate", None) if d else None
    if g is None:
        return "—"
    bound = getattr(d, "implied_growth_bound", "")
    prefix = "≥" if bound == "upper" else ("≤" if bound == "lower" else "")
    return f"{prefix}{g:.{decimals}f}%/yr"


def _shorten(text: str, limit: int = 160) -> str:
    """Trim to `limit` chars at a word boundary, with an ellipsis."""
    text = " ".join(text.split())
    if len(text) <= limit:
        return text
    return text[:limit].rsplit(" ", 1)[0].rstrip(",;:—-") + "…"


_COLLAPSE_ROWS = 25  # tables longer than this render inside a collapsible <details> block


def _open_collapsible(n_rows: int, what: str) -> List[str]:
    if n_rows <= _COLLAPSE_ROWS:
        return []
    # The blank line after <summary> is required for markdown tables to render inside.
    return [f"<details><summary>Show all {n_rows} {what}</summary>", ""]


def _close_collapsible(n_rows: int) -> List[str]:
    return ["", "</details>"] if n_rows > _COLLAPSE_ROWS else []


def _slug(heading: str, seen: Dict[str, int]) -> str:
    """GitHub/VS Code-style heading anchor (github-slugger rules, incl. -1/-2 dedup)."""
    import re
    slug = re.sub(r"[^\w\- ]", "", heading.strip().lower()).replace(" ", "-")
    n = seen.get(slug, 0)
    seen[slug] = n + 1
    return slug if n == 0 else f"{slug}-{n}"


def _insert_toc(lines: List[str]) -> List[str]:
    """
    Insert a linked table of contents (all `##` sections, plus a jump list of the
    company deep dives) just above the first section of the report.
    """
    seen: Dict[str, int] = {}
    sections, deep_dives = [], []
    in_deep_dives = False
    for line in lines:
        if line.startswith("## "):
            title = line[3:]
            sections.append((title, _slug(title, seen)))
            in_deep_dives = title.startswith("7. Company Deep Dives")
        elif line.startswith("### ") or line.startswith("#### ") or line.startswith("# "):
            title = line.lstrip("#").strip()
            anchor = _slug(title, seen)
            if in_deep_dives and line.startswith("### "):
                ticker = title.split(" — ", 1)[0].split(" ")[-1]
                deep_dives.append((ticker, anchor))
    if not sections:
        return lines

    toc = ["## Contents", ""]
    for title, anchor in sections:
        toc.append(f"- [{title}](#{anchor})")
        if title.startswith("7. Company Deep Dives") and deep_dives:
            toc.append("  - " + " · ".join(f"[{t}](#{a})" for t, a in deep_dives))
    toc += ["", "---", ""]

    first = next(i for i, l in enumerate(lines) if l.startswith("## "))
    return lines[:first] + toc + lines[first:]
