from decimal import Decimal

import pytest

from app.agents.nodes import verifier_node
from app.services.math_verifier import (
    MathExpressionError,
    apply_math_cross_check,
    cross_check_claim,
    extract_figures,
    safe_decimal_eval,
)
from app.services.verifier import score_claim_entailment


def test_safe_decimal_eval_uses_ast_allow_list_not_eval():
    assert safe_decimal_eval("10 + 20 * 2") == Decimal("50")
    assert safe_decimal_eval("2,00,000 + 1") == Decimal("200001")
    assert safe_decimal_eval("(1.5 + 2.5) / 4") == Decimal("1")

    for unsafe in [
        "__import__('os')",
        "2 ** 8",
        "1 / 0",
        "(1).__class__",
        "abs(-1)",
        "",
        "1; 2",
        "open('x')",
    ]:
        with pytest.raises(MathExpressionError):
            safe_decimal_eval(unsafe)


def test_extract_figures_parses_rupee_dollar_lakh_cr_and_percentages():
    figures = extract_figures(
        "Annual revenue ₹5 Cr, EMD ₹2,00,000, margin 1.8%, $2.5M, and 50 Lakh."
    )
    by_raw = {fig.raw: fig for fig in figures}

    assert by_raw["₹5 Cr"].kind == "currency"
    assert by_raw["₹5 Cr"].value == Decimal("50000000")
    assert by_raw["₹5 Cr"].currency == "INR"
    assert by_raw["₹5 Cr"].unit == "Cr"

    assert by_raw["₹2,00,000"].value == Decimal("200000")
    assert by_raw["1.8%"].kind == "percent"
    assert by_raw["1.8%"].value == Decimal("1.8")
    assert by_raw["$2.5M"].currency == "USD"
    assert by_raw["$2.5M"].value == Decimal("2500000.0")
    assert by_raw["50 Lakh"].currency == "INR"
    assert by_raw["50 Lakh"].value == Decimal("5000000")


def test_percentage_contradiction_overrides_verdict_to_conflicting(monkeypatch):
    claim = "The applicable GST rate is 1.8%."
    evidence = [
        {
            "source_id": "web-1",
            "title": "Tax circular",
            "url": "https://example.gov/circular",
            "excerpt": "The applicable GST rate is 2.4%.",
            "source_type": "web",
        }
    ]

    result = cross_check_claim(claim, evidence)
    assert result["checked"] is True
    assert result["status"] == "MATH_DISCREPANCY"
    assert len(result["discrepancies"]) == 1
    issue = result["discrepancies"][0]
    assert issue["type"] == "MATH_DISCREPANCY"
    assert issue["code"] == "VALUE_CONTRADICTION"
    assert issue["metric"] == "percentage"
    assert "-0.6 percentage points" in issue["breakdown"]
    assert "1.8%" in issue["breakdown"] and "2.4%" in issue["breakdown"]

    verdict = score_claim_entailment(claim, evidence, use_llm=False)
    assert verdict["status"] == "CONFLICTING"
    assert verdict["detail"] == "MATH_DISCREPANCY"
    assert verdict["confidence"] >= 0.97
    assert verdict["math_verification"]["status"] == "MATH_DISCREPANCY"
    assert verdict["math_breakdown"] == result["breakdown"]
    assert verdict["math_discrepancies"] == result["discrepancies"]

    # Even a live LLM saying SUPPORTED must not override deterministic math.
    import app.services.verifier as verifier_module

    def fake_llm(claim_text, _evidence):
        return {
            "text": claim_text,
            "status": "SUPPORTED",
            "evidence_ids": ["web-1"],
            "citations": ["[Tax circular]"],
            "confidence": 0.91,
            "rationale": "Probabilistic adjudication thinks the rate matches.",
            "explanation": "Probabilistic adjudication thinks the rate matches.",
        }

    monkeypatch.setattr(verifier_module, "_llm_adjudicate", fake_llm)
    overridden = score_claim_entailment(claim, evidence, use_llm=True)
    assert overridden["status"] == "CONFLICTING"
    assert overridden["detail"] == "MATH_DISCREPANCY"
    assert overridden["confidence"] == 0.97
    assert "Deterministic math cross-check:" in overridden["rationale"]


def test_lakh_and_cr_normalization_equivalence_and_contradiction():
    # 50 Lakh == 0.5 Cr == INR 5,000,000.
    equivalent_evidence = [
        {
            "source_id": "pdf-annual-p3-c0",
            "title": "annual_report.pdf",
            "page_number": 3,
            "citation": "[annual_report.pdf · Page 3]",
            "excerpt": "Annual revenue was INR 0.5 Cr for the financial year.",
            "source_type": "pdf",
        }
    ]
    equivalent = cross_check_claim("Annual revenue was ₹50 Lakh.", equivalent_evidence)
    assert equivalent["status"] == "OK"
    assert equivalent["checked"] is True
    assert equivalent["discrepancies"] == []
    assert any("Numeric match" in line for line in equivalent["breakdown"])

    # 4 Cr == 400 Lakh, which contradicts a source figure of 500 Lakh (5 Cr) by 1 Cr.
    contradiction_evidence = [
        {
            "source_id": "pdf-annual-p3-c0",
            "title": "annual_report.pdf",
            "page_number": 3,
            "citation": "[annual_report.pdf · Page 3]",
            "excerpt": "Annual revenue was INR 500 Lakh for the financial year.",
            "source_type": "pdf",
        }
    ]
    contradiction = cross_check_claim("Annual revenue was ₹4 Cr.", contradiction_evidence)
    assert contradiction["status"] == "MATH_DISCREPANCY"
    issue = contradiction["discrepancies"][0]
    assert issue["code"] == "VALUE_CONTRADICTION"
    assert issue["metric"] == "currency"
    assert issue["claim_canonical"] == "40000000"
    assert issue["source_canonical"] == "50000000"
    assert "₹4 Cr" in issue["breakdown"]
    assert "INR 500 Lakh" in issue["breakdown"]
    assert "-₹1 Cr" in issue["breakdown"]
    assert issue["citations"] == ["[annual_report.pdf · Page 3]"]

    verdict = apply_math_cross_check(
        {
            "text": "Annual revenue was ₹4 Cr.",
            "status": "SUPPORTED",
            "confidence": 0.8,
            "rationale": "Looked fine.",
            "explanation": "Looked fine.",
        },
        "Annual revenue was ₹4 Cr.",
        contradiction_evidence,
    )
    assert verdict["status"] == "CONFLICTING"
    assert verdict["detail"] == "MATH_DISCREPANCY"
    assert verdict["math_discrepancies"]


def test_multi_quarter_sum_reconciliation_with_cr_and_lakh():
    claim = "Q1 revenue ₹1 Cr, Q2 ₹50 Lakh, Q3 ₹2 Cr, Q4 ₹50 Lakh, full-year total ₹5 Cr."
    result = cross_check_claim(claim, [])
    assert result["status"] == "MATH_DISCREPANCY"
    issue = result["discrepancies"][0]
    assert issue["code"] == "SUM_MISMATCH"
    assert issue["metric"] == "quarterly_total"
    assert "= ₹4 Cr (computed)" in issue["breakdown"]
    assert "delta -₹1 Cr" in issue["breakdown"]

    corrected = cross_check_claim(claim.replace("₹5 Cr", "₹4 Cr"), [])
    assert corrected["status"] == "OK"
    assert corrected["discrepancies"] == []
    assert any("Arithmetic reconciled" in line for line in corrected["breakdown"])


def test_line_item_sum_and_explicit_equation_mismatches():
    line_items = cross_check_claim(
        "Line items: A ₹10 Cr; B ₹20 Cr; C ₹30 Cr; Total ₹70 Cr.", []
    )
    assert line_items["status"] == "MATH_DISCREPANCY"
    issue = line_items["discrepancies"][0]
    assert issue["code"] == "SUM_MISMATCH"
    assert issue["metric"] == "line_item_total"
    assert "= ₹60 Cr (computed)" in issue["breakdown"]
    assert "delta -₹10 Cr" in issue["breakdown"]

    equation = cross_check_claim("₹10 Cr + ₹20 Cr + ₹30 Cr = ₹50 Cr.", [])
    assert equation["status"] == "MATH_DISCREPANCY"
    eq_issue = equation["discrepancies"][0]
    assert eq_issue["code"] == "ARITHMETIC_EXPRESSION_MISMATCH"
    assert "= ₹60 Cr (computed)" in eq_issue["breakdown"]
    assert "+₹10 Cr" in eq_issue["breakdown"]

    reconciled = cross_check_claim("₹10 Cr + ₹20 Cr + ₹30 Cr = ₹60 Cr.", [])
    assert reconciled["status"] == "OK"
    assert reconciled["discrepancies"] == []


def test_claim_quarters_contradict_source_reported_total():
    claim = "Q1 revenue ₹10 Cr, Q2 ₹20 Cr, Q3 ₹30 Cr, Q4 ₹40 Cr."
    evidence = [
        {
            "source_id": "web-investor-1",
            "title": "Investor update",
            "url": "https://example.com/investor-update",
            "excerpt": "Full-year total revenue was ₹120 Cr for FY26.",
            "source_type": "web",
        }
    ]
    result = cross_check_claim(claim, evidence)
    assert result["status"] == "MATH_DISCREPANCY"
    assert any(
        "= ₹100 Cr (computed)" in line and "₹120 Cr" in line
        for line in result["breakdown"]
    )


def test_verifier_node_attaches_math_discrepancy_metadata(monkeypatch):
    import app.services.verifier as verifier_module

    def fake_llm(claim_text, _evidence):
        return {
            "text": claim_text,
            "status": "SUPPORTED",
            "evidence_ids": ["web-1"],
            "citations": ["[Tender guidelines]"],
            "confidence": 0.9,
            "rationale": "LLM says supported.",
            "explanation": "LLM says supported.",
        }

    monkeypatch.setattr(verifier_module, "_llm_adjudicate", fake_llm)
    out = verifier_node(
        {
            "target_claim": "The performance bank guarantee is 5 percent of contract value.",
            "web_evidence": [
                {
                    "source_id": "web-1",
                    "title": "Tender guidelines",
                    "url": "https://example.gov/guidelines",
                    "excerpt": "The performance bank guarantee is 10 percent of contract value.",
                    "source_type": "web",
                }
            ],
            "pdf_evidence": [],
            "use_llm": True,
        }
    )
    verdict = out["claims"][0]
    assert verdict["status"] == "CONFLICTING"
    assert verdict["detail"] == "MATH_DISCREPANCY"
    assert verdict["confidence"] == 0.97
    assert verdict["math_verification"]["status"] == "MATH_DISCREPANCY"
    assert verdict["math_discrepancies"]
    assert "5 percent" in verdict["rationale"]
    assert "10 percent" in verdict["rationale"]


def test_no_numeric_claims_leave_non_numeric_verdict_untouched():
    verdict = {
        "text": "Disputes shall be resolved by arbitration seated in New Delhi.",
        "status": "SUPPORTED",
        "confidence": 0.85,
        "rationale": "Directly entailed.",
        "explanation": "Directly entailed.",
    }
    updated = apply_math_cross_check(
        verdict,
        verdict["text"],
        [
            {
                "source_id": "pdf-1",
                "title": "contract.pdf",
                "page_number": 4,
                "excerpt": "All disputes shall be resolved by arbitration seated in New Delhi.",
                "source_type": "pdf",
            }
        ],
    )
    assert updated["status"] == "SUPPORTED"
    assert updated["math_verification"]["status"] == "NO_NUMERIC_CLAIMS"
    assert updated["confidence"] == 0.85
