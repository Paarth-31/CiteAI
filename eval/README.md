# Legal GraphRAG evaluation

The reproducible pilot contains 111 questions with labeled evidence. It covers 76 single-hop case metadata questions, four two-hop citation questions, one three-hop citation question, 11 multi-source questions, nine counts, and ten synthetic unanswerable questions. The evidence pages for the citation chains were checked directly in the bundled PDFs. The corpus contains 23 canonical documents and 24 PDF files because one judgment has two editions.

```bash
cd backend
uv sync --locked --extra models
uv run --locked --extra models python precompute_corpus.py --pdf-dir ../corpus/legal_pdfs
uv run --locked --extra models python ../eval/build_questions.py
uv run --locked --extra models python ../eval/run_eval.py --ablations --output ../eval/results.local.json
```

The runner records the corpus hashes, question hash, embedding model, generation mode, retrieval configuration, and per-question outcomes. An optional `--gemini` flag sends public evidence to the configured Gemini primary model and can incur charges. All variants then use the same model ID, context policy, and prompt. Run the benchmark on the same machine when comparing p50 and p95 latency.

## Pilot results

The following numbers are from local extract mode at `k=8` using `all-MiniLM-L6-v2`. There were no Gemini calls.

- **Vector only** retrieved 63.2% of labeled evidence pages overall and 37.5% on the four two-hop cases. p95 latency was 96 ms.
- **Graph only** retrieved 11.9% overall and 50.0% on the two-hop cases. p95 latency was 28 ms.
- **Hybrid** retrieved 48.2% overall and 50.0% on the two-hop cases. It found two of the three labeled pages on the one three-hop question. p95 latency was 119 ms.
- **Hybrid with PostgreSQL keyword ranking** retrieved 66.7% overall at 660 ms p95. The UI offers this as an opt-in option.
- **Unanswerable questions** triggered abstention in five of ten cases for vector and hybrid, and eight of ten for graph-only.

See [results-pilot.json](results-pilot.json) for categories, ablations, and examples to inspect. Expected-phrase coverage and source-page precision are automatic proxies. The dataset is a development pilot dominated by case metadata, and its five citation chains are too few for a general multi-hop accuracy claim. Generative correctness and citation entailment need an independently reviewed holdout with more legal citation chains and a live Gemini run.

Corpus files are referenced in the manifest by edition and hash. Their redistribution terms have not been verified.
