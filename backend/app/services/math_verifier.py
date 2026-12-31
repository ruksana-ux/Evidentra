"""Deterministic numerical and financial cross-checker for Evidentra.

This module never calls ``eval``. Numeric expressions are parsed with ``ast``
and evaluated with ``decimal.Decimal`` only, using a small allow-list of
arithmetic operators (unary +/- and binary + - * /).
"""

from __future__ import annotations

import ast
import re
from dataclasses import dataclass, field
from decimal import Decimal, DivisionByZero, InvalidOperation
from typing import Any

# ---------------------------------------------------------------------------
# Safe decimal expression evaluator (AST allow-list, never eval)
# ---------------------------------------------------------------------------

_MAX_EXPRESSION_LENGTH = 240
_MAX_AST_NODES = 80

_ALLOWED_BINARY_OPS = (ast.Add, ast.Sub, ast.Mult, ast.Div)


class MathExpressionError(ValueError):
    """Raised when an expression is unsafe, malformed, or non-finite."""


def safe_decimal_eval(expression: str) -> Decimal:
    """Safely evaluate a basic arithmetic expression using AST + Decimal.

    Allowed: integer/decimal numeric literals, parentheses, unary +/-, and
    binary +, -, *, /. Names, function calls, attributes, powers, and all
    other Python syntax are rejected.
    """
    if not isinstance(expression, str):
        raise MathExpressionError("Expression must be a string.")
    stripped = expression.strip()
    if not stripped or len(stripped) > _MAX_EXPRESSION_LENGTH:
        raise MathExpressionError("Expression is empty or too long.")
    # Allow Indian/Western thousands separators (e.g. 2,00,000) in literals.
    stripped = re.sub(r"(?<=\d),(?=\d)", "", stripped)
    try:
        tree = ast.parse(stripped, mode="eval")
    except SyntaxError as exc:
        raise MathExpressionError("Malformed arithmetic expression.") from exc

    node_count = 0

    def _eval(node: ast.AST) -> Decimal:
        nonlocal node_count
        node_count += 1
        if node_count > _MAX_AST_NODES:
            raise MathExpressionError("Expression is too complex.")

        if isinstance(node, ast.Expression):
            return _eval(node.body)

        if isinstance(node, ast.Constant):
            if isinstance(node.value, bool) or not isinstance(node.value, (int, float)):
                raise MathExpressionError("Only numeric literals are allowed.")
            try:
                value = Decimal(str(node.value))
            except InvalidOperation as exc:
                raise MathExpressionError("Invalid numeric literal.") from exc
            if not value.is_finite():
                raise MathExpressionError("Non-finite numeric literal.")
            return value

        if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.UAdd, ast.USub)):
            operand = _eval(node.operand)
            return operand if isinstance(node.op, ast.UAdd) else -operand

        if isinstance(node, ast.BinOp) and isinstance(node.op, _ALLOWED_BINARY_OPS):
            left = _eval(node.left)
            right = _eval(node.right)
            try:
                if isinstance(node.op, ast.Add):
                    result = left + right
                elif isinstance(node.op, ast.Sub):
                    result = left - right
                elif isinstance(node.op, ast.Mult):
                    result = left * right
                else:
                    if right == 0:
                        raise MathExpressionError("Division by zero.")
                    result = left / right
            except (DivisionByZero, InvalidOperation, ZeroDivisionError) as exc:
                raise MathExpressionError("Invalid arithmetic operation.") from exc
            if not result.is_finite():
                raise MathExpressionError("Non-finite arithmetic result.")
            return result

        raise MathExpressionError(
            f"Unsupported expression element: {type(node).__name__}"
        )

    return _eval(tree)


# ---------------------------------------------------------------------------
# Figure extraction: currencies (₹/$ and Cr/Lakh/M/B), percentages
# ---------------------------------------------------------------------------

_NUMBER_RE = r"(?:\d{1,3}(?:,\d{2,3})+(?:\.\d+)?|\d+(?:\.\d+)?)"
_UNIT_RE = (
    r"(?:crores?|crs?|lakhs?|lacs?|millions?|billions?|thousands?|mn|bn|[mbk])\b"
)
_CURRENCY_PREFIX_RE = r"(?:₹|Rs\.?|\$|€|£|(?<![A-Za-z])(?:INR|USD|EUR|GBP)\b)"
_CURRENCY_SUFFIX_RE = r"(?:INR|USD|EUR|GBP|rupees?|dollars?)\b"

_FIGURE_RE = re.compile(
    rf"(?P<pct>{_NUMBER_RE})\s*(?:%|percent\b|pct\b)"
    rf"|(?P<pcur>{_CURRENCY_PREFIX_RE})\s*(?P<pnum>{_NUMBER_RE})"
    rf"(?:\s*(?P<punit>{_UNIT_RE}))?"
    rf"|(?P<snum>{_NUMBER_RE})(?:\s*(?P<sunit>{_UNIT_RE}))?\s*(?P<scur>{_CURRENCY_SUFFIX_RE})"
    rf"|(?P<unum>{_NUMBER_RE})\s*(?P<uunit>{_UNIT_RE})",
    re.IGNORECASE,
)

_UNIT_INFO: dict[str, tuple[str, Decimal, str | None]] = {
    "crore": ("Cr", Decimal("10000000"), "INR"),
    "crores": ("Cr", Decimal("10000000"), "INR"),
    "cr": ("Cr", Decimal("10000000"), "INR"),
    "crs": ("Cr", Decimal("10000000"), "INR"),
    "lakh": ("Lakh", Decimal("100000"), "INR"),
    "lakhs": ("Lakh", Decimal("100000"), "INR"),
    "lac": ("Lakh", Decimal("100000"), "INR"),
    "lacs": ("Lakh", Decimal("100000"), "INR"),
    "million": ("M", Decimal("1000000"), None),
    "millions": ("M", Decimal("1000000"), None),
    "mn": ("M", Decimal("1000000"), None),
    "m": ("M", Decimal("1000000"), None),
    "billion": ("B", Decimal("1000000000"), None),
    "billions": ("B", Decimal("1000000000"), None),
    "bn": ("B", Decimal("1000000000"), None),
    "b": ("B", Decimal("1000000000"), None),
    "thousand": ("K", Decimal("1000"), None),
    "thousands": ("K", Decimal("1000"), None),
    "k": ("K", Decimal("1000"), None),
}

_CURRENCY_ALIASES: dict[str, str] = {
    "₹": "INR",
    "rs": "INR",
    "rs.": "INR",
    "inr": "INR",
    "rupee": "INR",
    "rupees": "INR",
    "$": "USD",
    "usd": "USD",
    "dollar": "USD",
    "dollars": "USD",
    "€": "EUR",
    "eur": "EUR",
    "£": "GBP",
    "gbp": "GBP",
}


def _normalize_currency(token: str | None) -> str | None:
    if not token:
        return "UNSPECIFIED"
    cleaned = token.strip().lower()
    if cleaned in _CURRENCY_ALIASES:
        return _CURRENCY_ALIASES[cleaned]
    cleaned_no_dot = cleaned.rstrip(".")
    return _CURRENCY_ALIASES.get(cleaned_no_dot, cleaned.upper())


@dataclass(frozen=True)
class Figure:
    raw: str
    kind: str  # "currency" | "percent"
    value: Decimal  # canonical base units (currency) or percentage points
    raw_number: Decimal
    unit: str
    scale: Decimal
    currency: str | None
    start: int
    end: int


def format_decimal(value: Decimal) -> str:
    """Format a Decimal without scientific notation or trailing zeroes."""
    if value == 0:
        return "0"
    text = format(value.normalize(), "f")
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return text or "0"


def _currency_marker(currency: str | None) -> str:
    if currency == "INR":
        return "₹"
    if currency == "USD":
        return "$"
    if currency == "EUR":
        return "€"
    if currency == "GBP":
        return "£"
    return ""


def format_amount(value: Decimal, currency: str | None) -> str:
    """Render a canonical currency value using Cr/Lakh/M/B where appropriate."""
    sign = "-" if value < 0 else ""
    absolute = abs(value)
    marker = _currency_marker(currency)
    if currency == "INR":
        if absolute >= Decimal("10000000"):
            return f"{sign}{marker}{format_decimal(absolute / Decimal('10000000'))} Cr"
        if absolute >= Decimal("100000"):
            return f"{sign}{marker}{format_decimal(absolute / Decimal('100000'))} Lakh"
        if absolute >= Decimal("1000"):
            return f"{sign}{marker}{format_decimal(absolute / Decimal('1000'))} K"
    elif currency in {"USD", "EUR", "GBP", "UNSPECIFIED", None}:
        if absolute >= Decimal("1000000000"):
            return f"{sign}{marker}{format_decimal(absolute / Decimal('1000000000'))}B"
        if absolute >= Decimal("1000000"):
            return f"{sign}{marker}{format_decimal(absolute / Decimal('1000000'))}M"
        if absolute >= Decimal("1000"):
            return f"{sign}{marker}{format_decimal(absolute / Decimal('1000'))}K"
    code = "" if marker or not currency or currency == "UNSPECIFIED" else f"{currency} "
    return f"{sign}{code}{format_decimal(absolute)}"


def format_figure_value(fig: Figure) -> str:
    if fig.kind == "percent":
        return f"{format_decimal(fig.raw_number)}%"
    return format_amount(fig.value, fig.currency)


def _format_like(value: Decimal, reference: Figure) -> str:
    if reference.kind == "percent":
        return f"{format_decimal(value)}%"
    return format_amount(value, reference.currency)


def _figure_label(fig: Figure) -> str:
    """Show original wording plus canonical value only when it differs."""
    canonical = format_figure_value(fig)
    if canonical.replace(" ", "").lower() == fig.raw.replace(" ", "").lower():
        return fig.raw
    return f"{fig.raw} ({canonical})"


def _signed_delta(value: Decimal, reference: Figure) -> str:
    if reference.kind == "percent":
        sign = "+" if value > 0 else ""
        return f"{sign}{format_decimal(value)} percentage points"
    rendered = _format_like(abs(value), reference)
    if value > 0:
        return f"+{rendered}"
    if value < 0:
        return f"-{rendered.lstrip('-')}"
    return rendered


def extract_figures(text: str) -> list[Figure]:
    """Extract currency and percentage figures from text in deterministic order."""
    figures: list[Figure] = []
    if not text:
        return figures
    for match in _FIGURE_RE.finditer(text):
        raw = " ".join(match.group(0).split())
        try:
            if match.group("pct") is not None:
                num = Decimal(match.group("pct").replace(",", ""))
                figures.append(
                    Figure(
                        raw=raw,
                        kind="percent",
                        value=num,
                        raw_number=num,
                        unit="%",
                        scale=Decimal("1"),
                        currency=None,
                        start=match.start(),
                        end=match.end(),
                    )
                )
                continue

            if match.group("pnum") is not None:
                num_text = match.group("pnum")
                unit_text = match.group("punit")
                currency = _normalize_currency(match.group("pcur"))
            elif match.group("snum") is not None:
                num_text = match.group("snum")
                unit_text = match.group("sunit")
                currency = _normalize_currency(match.group("scur"))
            else:
                num_text = match.group("unum")
                unit_text = match.group("uunit")
                currency = None

            if unit_text:
                normalized_unit, scale, implied_currency = _UNIT_INFO[unit_text.lower()]
            else:
                normalized_unit, scale, implied_currency = "", Decimal("1"), None

            if currency is None:
                currency = implied_currency or "UNSPECIFIED"
            num = Decimal(num_text.replace(",", ""))
            figures.append(
                Figure(
                    raw=raw,
                    kind="currency",
                    value=num * scale,
                    raw_number=num,
                    unit=normalized_unit,
                    scale=scale,
                    currency=currency,
                    start=match.start(),
                    end=match.end(),
                )
            )
        except (InvalidOperation, KeyError):
            continue
    return figures


# ---------------------------------------------------------------------------
# Arithmetic structure extraction: quarters, line items, totals, equations
# ---------------------------------------------------------------------------

_STOPWORDS = {
    "the", "and", "for", "with", "that", "this", "from", "are", "was", "were",
    "have", "has", "had", "not", "but", "into", "onto", "must", "shall", "will",
    "can", "may", "any", "all", "per", "under", "over", "than", "then", "also",
    "its", "their", "was", "were", "been", "being", "has", "have", "had",
    "inr", "rs", "usd", "eur", "gbp", "rupees", "dollar", "dollars", "crore",
    "crores", "cr", "crs", "lakh", "lakhs", "lac", "lacs", "million",
    "millions", "mn", "billion", "billions", "bn", "thousand", "thousands",
    "percent", "percentage", "pct", "value", "amount", "figure", "figures",
}

_QUARTER_LABEL_RE = re.compile(r"\b(?:Q|Quarter\s*)([1-4])(?![0-9])", re.IGNORECASE)
_TOTAL_KEYWORD_RE = re.compile(
    r"\b(?:total|totals|full[- ]year|full[- ]?year|annual|aggregate|aggregated|overall|sum)\b",
    re.IGNORECASE,
)
_LINE_ITEM_HEADER_RE = re.compile(
    r"\b(?:line[- ]?items?|line[- ]?item\s+breakdown|segments?|components?|breakdown)\b",
    re.IGNORECASE,
)


@dataclass
class ArithmeticStructure:
    quarters: dict[int, Figure] = field(default_factory=dict)
    totals: list[Figure] = field(default_factory=list)
    equations: list[tuple[tuple[Figure, ...], Figure]] = field(default_factory=list)
    line_items: list[tuple[tuple[Figure, ...], Figure | None, str]] = field(default_factory=list)
    component_spans: set[tuple[int, int]] = field(default_factory=set)

    @property
    def has_structure(self) -> bool:
        return bool(self.quarters or self.equations or self.line_items or self.totals)


def _figures_in_range(
    figures: list[Figure], start: int, end: int, *, currency_only: bool = False
) -> list[Figure]:
    return [
        f
        for f in figures
        if f.start >= start
        and f.end <= end
        and (not currency_only or f.kind == "currency")
    ]


def _window_end(
    text: str, start: int, max_len: int = 70, *, stop_on_total: bool = True
) -> int:
    window = text[start : start + max_len]
    cuts: list[int] = []
    for pattern in (r"[;\n]", r"(?<!\d)\.(?=\s|$)"):
        match = re.search(pattern, window)
        if match:
            cuts.append(match.start())
    if stop_on_total:
        total_match = _TOTAL_KEYWORD_RE.search(window)
        if total_match:
            cuts.append(total_match.start())
    quarter_match = _QUARTER_LABEL_RE.search(window)
    if quarter_match:
        cuts.append(quarter_match.start())
    return start + (min(cuts) if cuts else len(window))


def _extract_quarters(text: str, figures: list[Figure]) -> dict[int, Figure]:
    quarters: dict[int, Figure] = {}
    labels = list(_QUARTER_LABEL_RE.finditer(text))
    for idx, label in enumerate(labels):
        quarter = int(label.group(1))
        if quarter in quarters:
            continue
        start = label.end()
        hard_end = labels[idx + 1].start() if idx + 1 < len(labels) else len(text)
        end = min(_window_end(text, start), hard_end)
        candidates = _figures_in_range(figures, start, end)
        if candidates:
            quarters[quarter] = candidates[0]
    return quarters


def _extract_totals(text: str, figures: list[Figure]) -> list[Figure]:
    totals: list[Figure] = []
    seen_spans: set[tuple[int, int]] = set()
    for match in _TOTAL_KEYWORD_RE.finditer(text):
        start = match.end()
        end = _window_end(text, start, max_len=55, stop_on_total=False)
        candidates = _figures_in_range(figures, start, end, currency_only=True)
        if not candidates:
            continue
        chosen = candidates[0]
        key = (chosen.start, chosen.end)
        if key not in seen_spans:
            seen_spans.add(key)
            totals.append(chosen)
    return totals


def _extract_equations(
    text: str, figures: list[Figure]
) -> list[tuple[tuple[Figure, ...], Figure]]:
    equations: list[tuple[tuple[Figure, ...], Figure]] = []
    for eq in re.finditer(r"(?<![<>=!])=(?!=)", text):
        eq_pos = eq.start()
        rhs = [f for f in figures if eq_pos < f.start <= eq_pos + 45]
        if not rhs:
            continue
        result = rhs[0]
        lhs = [f for f in figures if f.end <= eq_pos and eq_pos - f.end <= 240]
        if len(lhs) < 2:
            continue
        chain: list[Figure] = [lhs[-1]]
        for prev in reversed(lhs[:-1]):
            between = text[prev.end : chain[0].start]
            if "+" in between and not re.search(r"[;\n]|(?<!\d)\.(?!\d)", between):
                chain.insert(0, prev)
            else:
                break
        if len(chain) < 2:
            continue
        if not _all_compatible([*chain, result]):
            continue
        equations.append((tuple(chain), result))
    return equations


def _extract_line_items(
    text: str, figures: list[Figure]
) -> list[tuple[tuple[Figure, ...], Figure | None, str]]:
    if not _LINE_ITEM_HEADER_RE.search(text):
        return []
    clauses: list[tuple[int, int]] = []
    start = 0
    for sep in re.finditer(r"[;\n]+|,(?=\s*[A-Za-z])", text):
        clauses.append((start, sep.start()))
        start = sep.end()
    clauses.append((start, len(text)))

    components: list[tuple[Figure, int, int]] = []
    total_fig: Figure | None = None
    total_span: tuple[int, int] | None = None
    for clause_start, clause_end in clauses:
        clause_figs = _figures_in_range(figures, clause_start, clause_end, currency_only=True)
        if not clause_figs:
            continue
        chosen = clause_figs[0]
        prefix = text[clause_start : chosen.start]
        if _TOTAL_KEYWORD_RE.search(prefix) and total_fig is None:
            total_fig = chosen
            total_span = (chosen.start, chosen.end)
        else:
            components.append((chosen, clause_start, clause_end))
    if len(components) < 2:
        return []

    comp_tuple = tuple(item[0] for item in components)
    if total_fig is not None and not _all_compatible([*comp_tuple, total_fig]):
        return []
    label = text[clauses[0][0] : clauses[0][1]].strip()
    return [
        (
            comp_tuple,
            total_fig,
            label,
        )
    ]


def extract_arithmetic_structure(text: str, figures: list[Figure]) -> ArithmeticStructure:
    structure = ArithmeticStructure()
    if not text or not figures:
        return structure
    structure.quarters = _extract_quarters(text, figures)
    structure.totals = _extract_totals(text, figures)
    structure.equations = _extract_equations(text, figures)
    structure.line_items = _extract_line_items(text, figures)

    for fig in structure.quarters.values():
        structure.component_spans.add((fig.start, fig.end))
    for components, _result in structure.equations:
        for fig in components:
            structure.component_spans.add((fig.start, fig.end))
    for components, _total, _label in structure.line_items:
        for fig in components:
            structure.component_spans.add((fig.start, fig.end))
    return structure


# ---------------------------------------------------------------------------
# Comparison and reconciliation helpers
# ---------------------------------------------------------------------------

def _all_compatible(figures: list[Figure] | tuple[Figure, ...]) -> bool:
    if not figures:
        return False
    first = figures[0]
    if any(f.kind != first.kind for f in figures[1:]):
        return False
    if first.kind == "percent":
        return True
    explicit = {f.currency for f in figures if f.currency != "UNSPECIFIED"}
    return len(explicit) <= 1


def _compatible(a: Figure, b: Figure) -> bool:
    if a.kind != b.kind:
        return False
    if a.kind == "percent":
        return True
    if a.currency == b.currency:
        return True
    return "UNSPECIFIED" in {a.currency, b.currency}


def _primary_currency(figures: list[Figure] | tuple[Figure, ...]) -> str | None:
    if not figures or figures[0].kind == "percent":
        return None
    explicit = [f.currency for f in figures if f.currency != "UNSPECIFIED"]
    return explicit[0] if explicit else "UNSPECIFIED"


def _decimal_sum(figures: list[Figure] | tuple[Figure, ...]) -> Decimal:
    expression = " + ".join(format_decimal(f.value) for f in figures)
    return safe_decimal_eval(expression)


def _citation_for(item: dict[str, Any]) -> str:
    if item.get("citation"):
        return str(item["citation"])
    if item.get("source_type") == "pdf" or item.get("page_number") or item.get("page"):
        page = item.get("page_number") or item.get("page") or 1
        return f"[{item.get('title') or 'document.pdf'} · Page {page}]"
    if item.get("url"):
        return f"[{item['url']}]"
    return f"[{item.get('title') or item.get('source_id', 'source')}]"


def _context_tokens(text: str) -> set[str]:
    tokens = set()
    for token in re.findall(r"[a-z0-9]+", text.lower()):
        if len(token) <= 2 or token.isdigit() or token in _STOPWORDS:
            continue
        tokens.add(token)
    return tokens


def _matched_evidence(claim_text: str, evidence: list[dict[str, Any]]) -> list[dict[str, Any]]:
    claim_tokens = _context_tokens(claim_text)
    if not claim_tokens:
        return []
    matched: list[dict[str, Any]] = []
    for item in evidence:
        excerpt = str(item.get("excerpt", ""))
        if not excerpt or "Demo mode:" in excerpt:
            continue
        item_tokens = _context_tokens(excerpt)
        overlap = len(claim_tokens & item_tokens) / len(claim_tokens)
        if overlap >= 0.35 or claim_text.strip().lower() in excerpt.lower():
            matched.append(item)
    return matched


def _sum_groups(
    structure: ArithmeticStructure,
) -> list[dict[str, Any]]:
    groups: list[dict[str, Any]] = []
    if set(structure.quarters) == {1, 2, 3, 4}:
        components = [structure.quarters[q] for q in (1, 2, 3, 4)]
        groups.append(
            {
                "metric": "quarterly_total",
                "labels": [f"Q{q}" for q in (1, 2, 3, 4)],
                "components": components,
                "sum": _decimal_sum(components),
            }
        )
    for idx, (components, _total, label) in enumerate(structure.line_items, start=1):
        groups.append(
            {
                "metric": "line_item_total",
                "labels": [f"Item {i}" for i in range(1, len(components) + 1)],
                "components": list(components),
                "sum": _decimal_sum(components),
                "label": label or f"Line items {idx}",
            }
        )
    return groups


def _generic_figures(figures: list[Figure], structure: ArithmeticStructure) -> list[Figure]:
    return [f for f in figures if (f.start, f.end) not in structure.component_spans]


def _total_candidates(
    figures: list[Figure], structure: ArithmeticStructure
) -> list[Figure]:
    if structure.totals:
        return list(structure.totals)
    if _sum_groups(structure):
        return []
    generic_currency = [
        f for f in _generic_figures(figures, structure) if f.kind == "currency"
    ]
    return generic_currency if len(generic_currency) == 1 else []


def _sum_breakdown(
    group: dict[str, Any],
    total_fig: Figure,
    source_citation: str | None,
) -> tuple[bool, str, str]:
    components: list[Figure] = group["components"]
    labels: list[str] = group["labels"]
    computed = group["sum"]
    reference = components[0]
    lhs = " + ".join(
        f"{label} ({fig.raw})" for label, fig in zip(labels, components)
    )
    computed_text = _format_like(computed, reference)
    reported_text = _format_like(total_fig.value, total_fig)
    delta = computed - total_fig.value
    source_note = f" in {source_citation}" if source_citation else ""
    matches = computed == total_fig.value
    if matches:
        breakdown = (
            f"Arithmetic reconciled{source_note}: {lhs} = {computed_text} "
            f"(matches reported total {_figure_label(total_fig)})."
        )
        return True, breakdown, breakdown
    breakdown = (
        f"Arithmetic discrepancy{source_note}: {lhs} = {computed_text} (computed), "
        f"but reported total is {_figure_label(total_fig)}; "
        f"delta {_signed_delta(delta, total_fig)}."
    )
    return False, breakdown, f"{group['metric']}:{computed}:{total_fig.value}:{source_citation or ''}"


def _check_structures(
    text_label: str,
    figures: list[Figure],
    structure: ArithmeticStructure,
    citation: str | None,
    evidence_item: dict[str, Any] | None,
    *,
    include_plain_total_checks: bool = True,
) -> tuple[list[dict[str, Any]], list[str], bool]:
    """Check internal equations, line items, and Q1-Q4 totals for one text."""
    issues: list[dict[str, Any]] = []
    breakdowns: list[str] = []
    checked = False
    source_note = citation or text_label
    context = {
        "source_ids": [str(evidence_item["source_id"])] if evidence_item and evidence_item.get("source_id") else [],
        "citations": [citation] if citation else [],
    }

    # Explicit a + b = c equations evaluated with safe AST/Decimal arithmetic.
    for components, result in structure.equations:
        if not _all_compatible([*components, result]):
            continue
        checked = True
        computed = _decimal_sum(components)
        lhs = " + ".join(fig.raw for fig in components)
        if computed == result.value:
            breakdowns.append(
                f"Arithmetic reconciled in {source_note}: {lhs} = {_format_like(computed, result)} "
                f"(matches reported result {_figure_label(result)})."
            )
        else:
            delta = computed - result.value
            breakdown = (
                f"Arithmetic discrepancy in {source_note}: {lhs} = {_format_like(computed, result)} "
                f"(computed), but reported result is {_figure_label(result)}; "
                f"delta {_signed_delta(delta, result)}."
            )
            breakdowns.append(breakdown)
            issues.append(
                {
                    "type": "MATH_DISCREPANCY",
                    "code": "ARITHMETIC_EXPRESSION_MISMATCH",
                    "metric": "explicit_equation",
                    "expression": lhs,
                    "computed": str(computed),
                    "reported": str(result.value),
                    "delta": str(delta),
                    "detail": breakdown,
                    "breakdown": breakdown,
                    **context,
                }
            )

    groups = _sum_groups(structure)
    totals = structure.totals
    for group in groups:
        compatible_totals = [t for t in totals if _compatible(group["components"][0], t)]
        for total_fig in compatible_totals:
            checked = True
            matched, breakdown, key = _sum_breakdown(
                group,
                total_fig,
                citation if citation else None,
            )
            breakdowns.append(breakdown)
            if not matched:
                delta = group["sum"] - total_fig.value
                issues.append(
                    {
                        "type": "MATH_DISCREPANCY",
                        "code": "SUM_MISMATCH",
                        "metric": group["metric"],
                        "expression": " + ".join(
                            f"{label} ({fig.raw})"
                            for label, fig in zip(group["labels"], group["components"])
                        ),
                        "computed": str(group["sum"]),
                        "reported": str(total_fig.value),
                        "delta": str(delta),
                        "detail": breakdown,
                        "breakdown": breakdown,
                        **context,
                    }
                )

    # For line items parsed without an explicit "total" clause, check against a
    # plain single-figure total candidate in the same sentence when present.
    if include_plain_total_checks and structure.line_items and not totals:
        for group in groups:
            if group["metric"] != "line_item_total":
                continue
            candidates = [
                f
                for f in figures
                if f.kind == "currency"
                and (f.start, f.end) not in structure.component_spans
                and _compatible(f, group["components"][0])
            ]
            # A separate single total figure is required; line-item components
            # are already excluded via component_spans.
            if len(candidates) != 1:
                continue
            total_fig = candidates[0]
            checked = True
            matched, breakdown, _key = _sum_breakdown(group, total_fig, citation)
            breakdowns.append(breakdown)
            if not matched:
                delta = group["sum"] - total_fig.value
                issues.append(
                    {
                        "type": "MATH_DISCREPANCY",
                        "code": "SUM_MISMATCH",
                        "metric": group["metric"],
                        "expression": " + ".join(
                            f"{label} ({fig.raw})"
                            for label, fig in zip(group["labels"], group["components"])
                        ),
                        "computed": str(group["sum"]),
                        "reported": str(total_fig.value),
                        "delta": str(delta),
                        "detail": breakdown,
                        "breakdown": breakdown,
                        **context,
                    }
                )
    return issues, breakdowns, checked


def _canonical_pair(claim_fig: Figure, source_fig: Figure) -> tuple[str, str]:
    return str(claim_fig.value), str(source_fig.value)


def cross_check_claim(
    claim_text: str,
    evidence: list[dict[str, Any]],
    discrepancy_threshold_inr: float = 1000000.0,
) -> dict[str, Any]:
    """Deterministically cross-check a claim's numbers against its evidence.

    Returns a JSON-serialisable dictionary with ``checked``, ``status``,
    ``breakdown`` (human-readable deterministic calculations), and
    ``discrepancies``. Arithmetic mismatches and source figure contradictions
    are recorded as ``MATH_DISCREPANCY`` entries. Each discrepancy is graded
    against the organization's ₹ threshold: deltas above the threshold are
    marked ``severity="high"`` / ``high_severity=True``.
    """
    try:
        threshold = Decimal(str(discrepancy_threshold_inr))
    except (InvalidOperation, TypeError, ValueError):
        threshold = Decimal("1000000")
    if threshold < 0:
        threshold = Decimal("0")

    claim_figures = extract_figures(claim_text)
    claim_struct = extract_arithmetic_structure(claim_text, claim_figures)
    matched = _matched_evidence(claim_text, evidence)

    discrepancies: list[dict[str, Any]] = []
    breakdowns: list[str] = []
    breakdown_seen: set[str] = set()
    discrepancy_keys: set[str] = set()
    checked = False

    def add_breakdown(text: str) -> None:
        if text and text not in breakdown_seen:
            breakdown_seen.add(text)
            breakdowns.append(text)

    def add_issue(issue: dict[str, Any]) -> None:
        key = "|".join(
            [
                str(issue.get("code", "")),
                str(issue.get("metric", "")),
                str(issue.get("computed", "")),
                str(issue.get("reported", "")),
                ",".join(issue.get("citations", []) or []),
                str(issue.get("detail", "")),
            ]
        )
        if key in discrepancy_keys:
            return
        discrepancy_keys.add(key)
        discrepancies.append(issue)
        add_breakdown(str(issue.get("breakdown", "")))

    # 1) Internal reconciliation of the claim itself.
    claim_issues, claim_breaks, claim_checked = _check_structures(
        "claim", claim_figures, claim_struct, None, None
    )
    checked = checked or claim_checked
    for issue in claim_issues:
        add_issue(issue)
    for text in claim_breaks:
        add_breakdown(text)

    # 2) Per matched evidence snippet: internal arithmetic + claim-source checks.
    for item in matched:
        excerpt = str(item.get("excerpt", ""))
        citation = _citation_for(item)
        ev_figures = extract_figures(excerpt)
        ev_struct = extract_arithmetic_structure(excerpt, ev_figures)

        ev_issues, ev_breaks, ev_checked = _check_structures(
            "source", ev_figures, ev_struct, citation, item
        )
        checked = checked or ev_checked
        for issue in ev_issues:
            add_issue(issue)
        for text in ev_breaks:
            add_breakdown(text)

        if not claim_figures and not ev_figures:
            continue

        # 2a) Cross-source sum reconciliation: claim sum groups vs source totals.
        claim_groups = _sum_groups(claim_struct)
        source_totals = _total_candidates(ev_figures, ev_struct)
        for group in claim_groups:
            for total_fig in source_totals:
                if not _compatible(group["components"][0], total_fig):
                    continue
                checked = True
                matched_sum, breakdown, _key = _sum_breakdown(group, total_fig, citation)
                add_breakdown(breakdown)
                if not matched_sum:
                    delta = group["sum"] - total_fig.value
                    add_issue(
                        {
                            "type": "MATH_DISCREPANCY",
                            "code": "SUM_MISMATCH",
                            "metric": f"cross_{group['metric']}",
                            "expression": " + ".join(
                                f"{label} ({fig.raw})"
                                for label, fig in zip(group["labels"], group["components"])
                            ),
                            "computed": str(group["sum"]),
                            "reported": str(total_fig.value),
                            "delta": str(delta),
                            "detail": breakdown,
                            "breakdown": breakdown,
                            "source_ids": [str(item.get("source_id", "source"))],
                            "citations": [citation],
                        }
                    )

        # 2b) Cross-source sum reconciliation: source sum groups vs claim totals.
        source_groups = _sum_groups(ev_struct)
        claim_totals = _total_candidates(claim_figures, claim_struct)
        for group in source_groups:
            for total_fig in claim_totals:
                if not _compatible(group["components"][0], total_fig):
                    continue
                checked = True
                matched_sum, breakdown, _key = _sum_breakdown(group, total_fig, citation)
                add_breakdown(breakdown)
                if not matched_sum:
                    delta = group["sum"] - total_fig.value
                    add_issue(
                        {
                            "type": "MATH_DISCREPANCY",
                            "code": "SUM_MISMATCH",
                            "metric": f"cross_{group['metric']}",
                            "expression": " + ".join(
                                f"{label} ({fig.raw})"
                                for label, fig in zip(group["labels"], group["components"])
                            ),
                            "computed": str(group["sum"]),
                            "reported": str(total_fig.value),
                            "delta": str(delta),
                            "detail": breakdown,
                            "breakdown": breakdown,
                            "source_ids": [str(item.get("source_id", "source"))],
                            "citations": [citation],
                        }
                    )

        # 2c) Direct figure contradictions (excluding structural components).
        claim_generic = _generic_figures(claim_figures, claim_struct)
        ev_generic = _generic_figures(ev_figures, ev_struct)
        for claim_fig in claim_generic:
            comparable = [ef for ef in ev_generic if _compatible(claim_fig, ef)]
            if not comparable:
                continue
            checked = True
            exact = [ef for ef in comparable if ef.value == claim_fig.value]
            if exact:
                add_breakdown(
                    f"Numeric match: claim {_figure_label(claim_fig)} "
                    f"is consistent with {citation} {_figure_label(exact[0])}."
                )
                continue
            nearest = min(comparable, key=lambda ef: abs(ef.value - claim_fig.value))
            claim_canonical, source_canonical = _canonical_pair(claim_fig, nearest)
            delta = claim_fig.value - nearest.value
            metric = "percentage" if claim_fig.kind == "percent" else "currency"
            claim_display = format_figure_value(claim_fig)
            source_display = format_figure_value(nearest)
            breakdown = (
                f"Numeric contradiction in {citation}: claim states {_figure_label(claim_fig)} "
                f"but source reports {_figure_label(nearest)}; canonical "
                f"{claim_display} vs {source_display}, "
                f"difference {_signed_delta(delta, claim_fig)}."
            )
            add_issue(
                {
                    "type": "MATH_DISCREPANCY",
                    "code": "VALUE_CONTRADICTION",
                    "metric": metric,
                    "claim_value": claim_fig.raw,
                    "source_value": nearest.raw,
                    "claim_canonical": claim_canonical,
                    "source_canonical": source_canonical,
                    "delta": str(delta),
                    "detail": breakdown,
                    "breakdown": breakdown,
                    "source_ids": [str(item.get("source_id", "source"))],
                    "citations": [citation],
                }
            )

    # Grade every discrepancy against the organization's ₹ threshold.
    high_severity = False
    for issue in discrepancies:
        magnitude: Decimal | None = None
        raw_delta = issue.get("delta")
        if raw_delta is not None:
            try:
                magnitude = abs(Decimal(str(raw_delta)))
            except (InvalidOperation, TypeError, ValueError):
                magnitude = None
        severe = magnitude is not None and magnitude > threshold
        issue["severity"] = "high" if severe else "standard"
        issue["high_severity"] = severe
        if severe:
            high_severity = True

    status = "MATH_DISCREPANCY" if discrepancies else ("OK" if breakdowns else "NO_NUMERIC_CLAIMS")
    return {
        "checked": checked or bool(breakdowns),
        "status": status,
        "breakdown": breakdowns,
        "discrepancies": discrepancies,
        "discrepancy_threshold_inr": float(threshold),
        "high_severity": high_severity,
    }


def apply_math_cross_check(
    verdict: dict[str, Any],
    claim_text: str,
    evidence: list[dict[str, Any]],
    discrepancy_threshold_inr: float = 1000000.0,
    min_sources_per_claim: int = 1,
) -> dict[str, Any]:
    """Attach deterministic math results to a verifier verdict.

    Any arithmetic mismatch or source figure contradiction overrides the
    verdict to ``CONFLICTING`` with a ``MATH_DISCREPANCY`` detail. When a
    discrepancy delta exceeds the organization's ``discrepancy_threshold_inr``
    the claim and discrepancy are flagged as high severity.
    """
    result = cross_check_claim(
        claim_text, evidence, discrepancy_threshold_inr=discrepancy_threshold_inr
    )
    updated = dict(verdict)
    updated["math_verification"] = result
    if result["breakdown"]:
        updated["math_breakdown"] = list(result["breakdown"])
    if result["discrepancies"]:
        updated["status"] = "CONFLICTING"
        updated["confidence"] = max(float(updated.get("confidence", 0.0)), 0.97)
        updated["detail"] = "MATH_DISCREPANCY"
        updated["math_discrepancies"] = list(result["discrepancies"])
        high_severity = bool(result.get("high_severity"))
        if high_severity:
            try:
                threshold_label = format_decimal(
                    Decimal(str(result.get("discrepancy_threshold_inr", discrepancy_threshold_inr)))
                )
            except (InvalidOperation, TypeError, ValueError):
                threshold_label = "1000000"
            prefix = (
                "High-severity deterministic math cross-check "
                f"(discrepancy exceeds ₹{threshold_label} threshold)"
            )
            updated["severity"] = "high"
            updated["math_severity"] = "high"
            updated["high_severity"] = True
        else:
            prefix = "Deterministic math cross-check"
            updated["math_severity"] = "standard"
            updated["high_severity"] = False
        math_summary = " ".join(
            str(item.get("detail") or item.get("breakdown") or "")
            for item in result["discrepancies"]
        ).strip()
        existing = str(updated.get("rationale") or updated.get("explanation") or "").strip()
        combined = f"{prefix}: {math_summary}"
        if existing:
            combined = f"{combined} {existing}"
        updated["rationale"] = combined
        updated["explanation"] = combined
    elif result["checked"] and not updated.get("detail"):
        updated["detail"] = "MATH_VERIFIED"
    return updated
