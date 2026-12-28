"""Run Evidentra's 30-case verification accuracy benchmark.

Usage:
    python evals/run_eval.py                 # offline deterministic verifier
    python evals/run_eval.py --mode live     # live LLM adjudication
    python evals/run_eval.py --live          # alias for --mode live
"""

import argparse
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parent.parent
BACKEND_DIR = ROOT / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.agents.nodes import verifier_node  # noqa: E402

CLASSES = ("SUPPORTED", "CONFLICTING", "UNVERIFIED")


def compute_metrics(predictions: list[tuple[str, str]]) -> dict:
    total = len(predictions)
    correct = sum(1 for exp, pred in predictions if exp == pred)
    overall_accuracy = round(correct / total, 4) if total else 0.0

    per_class = {}
    for cls in CLASSES:
        tp = sum(1 for exp, pred in predictions if exp == cls and pred == cls)
        fp = sum(1 for exp, pred in predictions if exp != cls and pred == cls)
        fn = sum(1 for exp, pred in predictions if exp == cls and pred != cls)
        precision = round(tp / (tp + fp), 4) if (tp + fp) else 0.0
        recall = round(tp / (tp + fn), 4) if (tp + fn) else 0.0
        f1 = round(2 * precision * recall / (precision + recall), 4) if (precision + recall) else 0.0
        per_class[cls] = {
            "precision": precision,
            "recall": recall,
            "f1": f1,
            "support": sum(1 for exp, _ in predictions if exp == cls),
        }

    non_supported = [(exp, pred) for exp, pred in predictions if exp != "SUPPORTED"]
    caught = sum(1 for _, pred in non_supported if pred != "SUPPORTED")
    catch_rate = round(caught / len(non_supported), 4) if non_supported else 0.0

    return {
        "total_cases": total,
        "correct": correct,
        "overall_accuracy": overall_accuracy,
        "unsupported_claim_catch_rate": catch_rate,
        "per_class": per_class,
    }


def evaluate_case(case: dict, use_live: bool = False) -> dict:
    """Execute the real verifier_node for one pre-decomposed atomic claim case."""
    web_evidence: list[dict] = []
    pdf_evidence: list[dict] = []
    for item in case.get("evidence", []):
        if str(item.get("source_type", "")).lower() == "pdf":
            pdf_evidence.append(item)
        else:
            web_evidence.append(item)

    state = {
        "research_id": case["id"],
        "question": case["claim"],
        "scope": "due-diligence",
        "target_claim": case["claim"],
        "web_evidence": web_evidence,
        "pdf_evidence": pdf_evidence,
        "use_llm": use_live,
    }
    output = verifier_node(state)
    claims = output.get("claims") or []
    if claims:
        return claims[0]
    return {
        "text": case["claim"],
        "status": "UNVERIFIED",
        "confidence": 0.0,
        "evidence_ids": [],
        "citations": [],
    }


def run_benchmark(
    mode: str = "offline",
    cases: list[dict] | None = None,
    results_path: Path | None = None,
) -> dict:
    use_live = mode in {"live", "live-llm"}
    if use_live:
        from app.services.llm import get_chat_model

        if get_chat_model() is None:
            raise RuntimeError(
                "Live LLM mode requested, but the configured LLM provider has no API key. "
                "Set LLM_PROVIDER plus OPENAI_API_KEY, GEMINI_API_KEY, or GROQ_API_KEY."
            )

    if cases is None:
        dataset_path = Path(__file__).resolve().parent / "dataset.json"
        cases = json.loads(dataset_path.read_text(encoding="utf-8"))

    verifier_pairs: list[tuple[str, str]] = []
    baseline_pairs: list[tuple[str, str]] = []
    case_details = []

    for case in cases:
        verdict = evaluate_case(case, use_live=use_live)
        expected = case["expected_status"]
        predicted = verdict["status"]
        verifier_pairs.append((expected, predicted))
        # Unverified single-pass baseline naively marks every drafted claim SUPPORTED.
        baseline_pairs.append((expected, "SUPPORTED"))
        case_details.append(
            {
                "id": case["id"],
                "expected": expected,
                "predicted": predicted,
                "confidence": verdict["confidence"],
                "pass": expected == predicted,
            }
        )

    evidentra_metrics = compute_metrics(verifier_pairs)
    baseline_metrics = compute_metrics(baseline_pairs)
    report = {
        "benchmark": "Evidentra 30-Case Claim Verification Accuracy Benchmark",
        "mode": "live-llm" if use_live else "offline-deterministic",
        "verifier": "app.agents.nodes.verifier_node",
        "evidentra_verifier": evidentra_metrics,
        "single_pass_baseline": baseline_metrics,
        "comparison": {
            "overall_accuracy_delta": round(
                evidentra_metrics["overall_accuracy"] - baseline_metrics["overall_accuracy"], 4
            ),
            "unsupported_claim_catch_rate_delta": round(
                evidentra_metrics["unsupported_claim_catch_rate"]
                - baseline_metrics["unsupported_claim_catch_rate"],
                4,
            ),
        },
        "cases": case_details,
    }

    if results_path is not None:
        results_path.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description="Run the Evidentra 30-case verification benchmark.")
    parser.add_argument(
        "--mode",
        choices=("offline", "live"),
        default="offline",
        help="Use offline deterministic scoring (default) or live LLM adjudication.",
    )
    parser.add_argument(
        "--live",
        action="store_true",
        help="Alias for --mode live.",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=Path(__file__).resolve().parent / "results.json",
        help="Path to write the JSON metrics report.",
    )
    args = parser.parse_args()
    mode = "live" if args.live else args.mode

    dataset_path = Path(__file__).resolve().parent / "dataset.json"
    cases = json.loads(dataset_path.read_text(encoding="utf-8"))
    try:
        report = run_benchmark(mode=mode, cases=cases, results_path=args.output)
    except RuntimeError as exc:
        raise SystemExit(str(exc)) from exc

    ev = report["evidentra_verifier"]
    base = report["single_pass_baseline"]
    print(f"Mode: {report['mode']}")
    print(f"Total cases: {ev['total_cases']}")
    print(
        f"Evidentra Overall Accuracy: {ev['overall_accuracy']*100:.1f}% "
        f"(Baseline: {base['overall_accuracy']*100:.1f}%)"
    )
    print(
        f"Unsupported-Claim Catch Rate: {ev['unsupported_claim_catch_rate']*100:.1f}% "
        f"(Baseline: {base['unsupported_claim_catch_rate']*100:.1f}%)"
    )
    for cls, stats in ev["per_class"].items():
        print(
            f"  {cls:12s} P={stats['precision']*100:.1f}% "
            f"R={stats['recall']*100:.1f}% F1={stats['f1']*100:.1f}%"
        )
    print(f"Saved: {args.output}")


if __name__ == "__main__":
    main()
