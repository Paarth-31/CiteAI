"""Build PDF-anchored questions independently of the extracted graph."""
from datetime import datetime
import json
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

import pdfplumber
from app.services.legal_index import case_snapshot, legal_key

PDF_DIR = ROOT / "corpus" / "legal_pdfs"


def main():
    cases = [row for row in case_snapshot(PDF_DIR) if row["kind"] == "judgment"]
    by_prefix = {case["case_id"].split("-vs-", 1)[0]: case for case in cases}
    questions = []
    pages: dict[str, dict[int, str]] = {}

    def page(case, number):
        source = pages.setdefault(case["file_name"], {})
        if number not in source:
            with pdfplumber.open(PDF_DIR / case["file_name"]) as pdf:
                source[number] = pdf.pages[number - 1].extract_text() or ""
        return source[number]

    def add(category, question, expected, sources=()):
        questions.append({
            "id": f"legal-{len(questions) + 1:03d}", "category": category, "question": question,
            "expected": list(expected), "evidence": [
                {"case_id": case["case_id"], "pdf": case["file_name"], "page": number}
                for case, number in sources
            ],
        })

    for case in cases:
        title, date = case["title"], case["date_label"]
        before, _, after = title.partition(" vs ")
        normalized = legal_key(page(case, 1))
        year = date.split()[-1]
        if year not in normalized:
            raise ValueError(f"Decision year missing on the first page of {case['file_name']}")
        add("single_hop", f"What year did the court decide {title}?", [year], [(case, 1)])
        add("single_hop", f"Which month was the ruling in {title} issued?", [date.split()[1]], [(case, 1)])
        if legal_key(before) in normalized:
            add("single_hop", f"In the judgment against {after} dated {date}, who is the party named first?",
                [before], [(case, 1)])
        if legal_key(after) in normalized:
            add("single_hop", f"Who is the opposing party in the caption of the {before} judgment dated {date}?",
                [after], [(case, 1)])

    # The selected pages are read from the PDF files directly. Each named
    # citation hop is verified in the source page, independent of the graph.
    babu = by_prefix["babu"]
    goa = by_prefix["state-of-goa"]
    satish = by_prefix["state-of-u-p"]
    sharad = by_prefix["sharad-birdhichand-sarda"]
    papayya = by_prefix["a-v-papayya-sastry-ors"]
    naidu = by_prefix["s-p-chengalvaraya-naidu-dead-by"]

    for origin, number, expected in [
        (babu, 4, "sanjay thakran"), (goa, 6, "sharad"),
        (goa, 14, "satish"), (satish, 5, "sharad"),
        (papayya, 7, "chengalvaraya"),
    ]:
        if expected not in legal_key(page(origin, number)):
            raise ValueError(f"Curated citation missing on {origin['file_name']} page {number}.")

    add("multi_hop", "Babu v State of Kerala cites Sanjay Thakran. Which earlier Maharashtra case did the Goa court cite on circumstantial evidence?",
        ["Sharad"], [(babu, 4), (goa, 6)])
    add("multi_hop", "Follow the citation from Babu v State of Kerala to the Goa case. Which Satish case does the second judgment cite?",
        ["Satish"], [(babu, 4), (goa, 14)])
    add("three_hop", "Starting with Babu v Kerala, follow Sanjay Thakran to Satish. Which Maharashtra judgment did Satish cite?",
        ["Sharad"], [(babu, 4), (goa, 14), (satish, 5)])
    add("multi_hop", "Which case did Papayya Sastry cite when discussing fraud and what year is printed on that cited judgment?",
        ["Chengalvaraya", "1993"], [(papayya, 7), (naidu, 1)])
    add("multi_hop", "Sanjay Thakran cites the Sharad Sarda case. In what year was the cited case decided?",
        ["1984"], [(goa, 6), (sharad, 1)])

    for i in range(12):
        first = cases[i]
        second = cases[-(i + 1)]
        if first is second:
            continue
        years = [first["date_label"].split()[-1], second["date_label"].split()[-1]]
        add("multi_source", f"What are the decision years of {first['title']} and {second['title']}?",
            sorted(set(years)), [(first, 1), (second, 1)])

    for i in range(9):
        selected = [cases[i], cases[i + 5], cases[-(i + 1)]]
        if len({case["case_id"] for case in selected}) != 3:
            continue
        boundary = 2000 + (i % 3) * 5
        count = sum(datetime.strptime(case["date_label"], "%d %B %Y").year < boundary for case in selected)
        titles = "; ".join(case["title"] for case in selected)
        add("aggregation", f"Among these three judgments, how many were decided before {boundary}? {titles}",
            [str(count)], [(case, 1) for case in selected])

    for question in (
        "What private phone number did the clerk record for the court stenographer in Babu v State of Kerala?",
        "Which judgment in this corpus decides the copyright status of a 2026 lunar vehicle simulator?",
        "Which Kolkata airport terminal parking space was assigned to the judge in the Satish case?",
        "What source-code repository URL did the court publish in Sharad Birdhichand Sarda?",
        "What was the court Wi-Fi password at the hearing in State of Goa v Sanjay Thakran?",
        "What airline booking reference was assigned to the court clerk in Vishaka?",
        "What are the court stenographer's private bank login details in the judgment of Papayya Sastry?",
        "Which case in this collection gives the serial number of a Mars rover's onboard camera?",
        "Which judge reported the live temperature of the lunar surface during the 1984 Sharad judgment?",
        "What was the serial number of the lift's control board in the hearing in Anda v State of Rajasthan?",
    ):
        add("unanswerable", question, [])

    if not 100 <= len(questions) <= 150:
        raise ValueError(f"Expected 100–150 questions, got {len(questions)}")
    path = ROOT / "eval" / "questions.jsonl"
    path.write_text("".join(json.dumps(question, ensure_ascii=False) + "\n" for question in questions), encoding="utf-8")
    print(f"Wrote {len(questions)} PDF-anchored questions to {path.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
