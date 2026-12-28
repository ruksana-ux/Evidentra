import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parent.parent
BACKEND_DIR = ROOT / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.services.verifier import score_claim_entailment  # noqa: E402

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


def main() -> None:
    dataset_path = Path(__file__).resolve().parent / "dataset.json"
    results_path = Path(__file__).resolve().parent / "results.json"

    cases = json.loads(dataset_path.read_text(encoding="utf-8"))
    verifier_pairs: list[tuple[str, str]] = []
    baseline_pairs: list[tuple[str, str]] = []
    case_details = []

    for case in cases:
        verdict = score_claim_entailment(case["claim"], case["evidence"])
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

    report = {
        "benchmark": "Evidentra 30-Case Claim Verification Accuracy Benchmark",
        "mode": "offline-deterministic",
        "evidentra_verifier": compute_metrics(verifier_pairs),
        "single_pass_baseline": compute_metrics(baseline_pairs),
        "cases": case_details,
    }

    results_path.write_text(json.dumps(report, indent=2), encoding="utf-8")

    ev = report["evidentra_verifier"]
    base = report["single_pass_baseline"]
    print(f"Total cases: {ev['total_cases']}")
    print(f"Evidentra Overall Accuracy: {ev['overall_accuracy']*100:.1f}% (Baseline: {base['overall_accuracy']*100:.1f}%)")
    print(
        f"Unsupported-Claim Catch Rate: {ev['unsupported_claim_catch_rate']*100:.1f}% "
        f"(Baseline: {base['unsupported_claim_catch_rate']*100:.1f}%)"
    )
    for cls, stats in ev["per_class"].items():
        print(f"  {cls:12s} P={stats['precision']*100:.1f}% R={stats['recall']*100:.1f}% F1={stats['f1']*100:.1f}%")


if __name__ == "__main__":
    main()
