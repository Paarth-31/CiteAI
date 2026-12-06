"""Compare retrievers on a frozen public-corpus question set."""
import argparse
from collections import defaultdict
from hashlib import sha256
import json
from pathlib import Path
from statistics import median, quantiles
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from app import create_app
from app.extensions import model_registry
from app.models import CorpusDocument
from app.services.gemini import configured_models
from app.services.graphrag import answer
from app.services.legal_index import legal_key


def outcomes(question, result):
    wanted = {(row["case_id"], row["page"]) for row in question["evidence"]}
    returned = {(row["case_id"], row["page"]) for row in result["evidence"]}
    used = {id_ for claim in result["claims"] for id_ in claim["evidence_ids"]}
    cited = {(row["case_id"], row["page"]) for row in result["evidence"] if row["id"] in used}
    normalized = f" {legal_key(result['answer'])} "
    if question["category"] == "unanswerable":
        coverage = None
    else:
        coverage = sum(f" {legal_key(item)} " in normalized for item in question["expected"]) / len(question["expected"])
    return {
        "id": question["id"], "category": question["category"], "status": result["status"],
        "evidence_recall": len(wanted & returned) / len(wanted) if wanted else None,
        "source_precision": len(wanted & cited) / len(cited) if wanted and cited else None,
        "expected_phrase_coverage": coverage, "latency_ms": result["latency_ms"],
        "usage": result["usage"], "source_ids": [row["id"] for row in result["evidence"]],
        "model": result["model"],
    }


def summarize(results):
    def average(values):
        values = [value for value in values if value is not None]
        return round(sum(values) / len(values), 4) if values else None

    timings = [row["latency_ms"] for row in results]
    return {
        "questions": len(results),
        "evidence_recall": average(row["evidence_recall"] for row in results),
        "source_precision": average(row["source_precision"] for row in results),
        "expected_phrase_coverage": average(row["expected_phrase_coverage"] for row in results),
        "unanswerable_abstention": average(row["status"] == "insufficient_evidence" for row in results
                                          if row["category"] == "unanswerable"),
        "p50_ms": median(timings),
        "p95_ms": round(quantiles(timings, n=20, method="inclusive")[-1], 1) if len(timings) > 1 else timings[0],
        "reported_input_tokens": sum((row["usage"] or {}).get("input_tokens") or 0 for row in results),
        "reported_output_tokens": sum((row["usage"] or {}).get("output_tokens") or 0 for row in results),
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--questions", type=Path, default=Path(__file__).with_name("questions.jsonl"))
    parser.add_argument("--output", type=Path, default=Path(__file__).with_name("results.local.json"))
    parser.add_argument("--gemini", action="store_true", help="Use Gemini for all modes. Sends public evidence and may incur charges.")
    parser.add_argument("--ablations", action="store_true", help="Also run three retrieval ablations.")
    parser.add_argument("--limit", type=int, help="Use only the first N examples for a diagnostic run.")
    args = parser.parse_args()
    source = args.questions.read_bytes()
    questions = [json.loads(line) for line in source.splitlines() if line.strip()][:args.limit]
    if not questions:
        raise SystemExit("Provide at least one question.")
    variants = [("vector", "vector", 8, 2, True), ("graph", "graph", 8, 2, True),
                ("hybrid", "hybrid", 8, 2, True)]
    if args.ablations:
        variants += [("hybrid-1-hop", "hybrid", 8, 1, True), ("hybrid-top-4", "hybrid", 4, 2, True),
                     ("hybrid-exact-titles", "hybrid", 8, 2, False), ("hybrid-lexical", "hybrid", 8, 2, True)]
    app = create_app()
    model = configured_models()[0] if args.gemini else None
    with app.app_context():
        public = CorpusDocument.query.filter(
            CorpusDocument.source_type == "local_pdf",
            CorpusDocument.metadata_json["superseded_by"].astext.is_(None),
        ).order_by(CorpusDocument.source_id).all()
        missing = {span["case_id"] for question in questions for span in question["evidence"]} - {
            doc.source_id for doc in public
        }
        if missing:
            raise SystemExit(f"Index the bundled corpus before evaluation. Missing {len(missing)} judgments.")
        model_registry.get_sentence_model()
        manifest = {doc.source_id: doc.metadata_json.get("variants") for doc in public}
        report = {"questions_sha256": sha256(source).hexdigest(), "corpus": manifest,
                  "sentence_model": model_registry.sentence_model_name(), "generation_model": model or "local extracts",
                  "runs": {}}
        for label, mode, top_k, hops, aliases in variants:
            metrics = []
            lexical = label == "hybrid-lexical"
            for question in questions:
                result = answer(question["question"], mode, model_registry, owner_id=None, document_id=None,
                                use_gemini=args.gemini, top_k=top_k, hops=hops, resolve_aliases=aliases,
                                model_override=model, lexical=lexical)
                metrics.append(outcomes(question, result))
            groups = defaultdict(list)
            for row in metrics:
                groups[row["category"]].append(row)
            report["runs"][label] = {
                "parameters": {"mode": mode, "top_k": top_k, "hops": hops, "resolve_aliases": aliases, "lexical": lexical},
                "overall": summarize(metrics), "by_category": {key: summarize(value) for key, value in groups.items()},
                "examples": metrics,
            }
            print(label, report["runs"][label]["overall"], flush=True)
        args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n",
                               encoding="utf-8")


if __name__ == "__main__":
    main()
