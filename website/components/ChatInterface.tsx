"use client";

import { useEffect, useState, type FormEvent } from 'react';
import Image from 'next/image';
import { ArrowRight, FileText, GitCompare, Loader2, Send } from 'lucide-react';
import { apiFetch } from '@/lib/api';

const modes = { hybrid: 'Hybrid', vector: 'Vector only', graph: 'Graph only' } as const;
type Mode = keyof typeof modes;

interface Evidence {
  id: string;
  title: string;
  text: string;
  page: number | null;
  paragraph: number | null;
  url: string | null;
  preview_url: string | null;
}

interface Answer {
  answer: string;
  claims: { text: string; evidence_ids: string[] }[];
  evidence: Evidence[];
  relationships: { source: string; target: string; type: string; depth: number; evidence_id: string; path: string[] }[];
  status: string;
  retrieval_mode: Mode;
  latency_ms: number;
  model: string;
  usage: { input_tokens: number | null; output_tokens: number | null } | null;
}

type Turn = { question: string; answers: Answer[] };

export default function ChatInterface({ documentId }: { documentId: string }) {
  const [question, setQuestion] = useState('');
  const [mode, setMode] = useState<Mode>('hybrid');
  const [combine, setCombine] = useState(false);
  const [gemini, setGemini] = useState(false);
  const [lexical, setLexical] = useState(false);
  const [court, setCourt] = useState('');
  const [yearFrom, setYearFrom] = useState('');
  const [yearTo, setYearTo] = useState('');
  const [turns, setTurns] = useState<Turn[]>([]);
  const [selected, setSelected] = useState<Evidence | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');
  const [requestController, setRequestController] = useState<AbortController>();

  useEffect(() => () => requestController?.abort(), [requestController]);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const value = question.trim();
    if (!value || loading) return;
    const history = turns.slice(-3).map((turn) => ({ role: 'user', content: turn.question }));
    const controller = new AbortController();
    setRequestController(controller);
    setLoading(true);
    setError('');
    try {
      const askedModes: Mode[] = combine ? ['vector', 'hybrid'] : [mode];
      const answers = await Promise.all(askedModes.map((retrievalMode) => apiFetch<Answer>(
        '/api/ocr/query/' + encodeURIComponent(documentId),
        {
          method: 'POST', signal: controller.signal,
          body: JSON.stringify({
            query: value, mode: retrievalMode, history, use_gemini: gemini, consent: gemini,
            lexical: retrievalMode === 'hybrid' && lexical, court,
            year_from: yearFrom ? Number(yearFrom) : undefined, year_to: yearTo ? Number(yearTo) : undefined,
          }),
        },
      )));
      setTurns((previous) => [...previous, { question: value, answers }]);
      setSelected(answers.at(-1)?.evidence[0] ?? null);
      setQuestion('');
    } catch (reason) {
      if (!controller.signal.aborted) setError(reason instanceof Error ? reason.message : 'Question failed.');
    } finally {
      if (!controller.signal.aborted) setLoading(false);
    }
  }

  return (
    <div className="rounded-2xl border border-[#283548] bg-[#111927] text-[#e9f0fa]">
      <div className="flex flex-wrap items-center justify-between gap-4 border-b border-[#283548] px-5 py-4">
        <div>
          <h2 className="text-base font-semibold">Research chat</h2>
          <p className="text-sm text-[#9aaec4]">Ask across the indexed judgments and your documents.</p>
        </div>
        <button type="button" aria-pressed={combine} onClick={() => setCombine(!combine)}
          className="inline-flex items-center gap-2 rounded-lg border border-[#364964] px-3 py-2 text-sm aria-pressed:bg-[#203954]">
          <GitCompare size={16} /> Compare vector and hybrid
        </button>
      </div>

      <div className="grid gap-0 xl:grid-cols-[minmax(0,1.45fr)_minmax(0,1fr)]">
        <div className="min-w-0">
          <ol aria-live="polite" className="max-h-[34rem] space-y-4 overflow-auto px-5 py-4">
            {turns.map((turn, index) => (
              <li key={index}>
                <p className="mb-2 font-medium text-[#c5e8ff]">{turn.question}</p>
                <div className={turn.answers.length > 1 ? 'grid gap-2 md:grid-cols-2' : ''}>
                  {turn.answers.map((answer) => (
                    <article key={answer.retrieval_mode} className="rounded-xl border border-[#283548] bg-[#151f30] p-4">
                      <div className="mb-3 flex flex-wrap items-center justify-between gap-1 text-xs text-[#a9c4dc]">
                        <h3 className="font-semibold text-[#d1eaff]">{modes[answer.retrieval_mode]}</h3>
                        <span>{answer.latency_ms} ms{answer.usage ? ' · ' + (answer.usage.input_tokens ?? '—') + ' in / ' + (answer.usage.output_tokens ?? '—') + ' out' : ''}</span>
                      </div>
                      {answer.status === 'retrieved_passages' && <p className="mb-2 text-xs text-[#9aaec4]">Extracts from local retrieval</p>}
                      <div className="space-y-3 text-sm leading-relaxed">
                        {answer.claims.length ? answer.claims.map((claim, claimIndex) => (
                          <div key={claimIndex}>
                            <p className="whitespace-pre-line">{claim.text}</p>
                            <div className="mt-1 flex flex-wrap gap-2">
                              {claim.evidence_ids.map((id) => {
                                const evidence = answer.evidence.find((item) => item.id === id);
                                return evidence && <button type="button" key={id} aria-pressed={selected?.id === id}
                                  onClick={() => setSelected(evidence)}
                                  className="rounded border border-[#3c5873] px-2 py-1 text-xs text-[#b1e8ff] aria-pressed:bg-[#20425a]">
                                  {evidence.title}{evidence.page ? ' · p. ' + evidence.page : ''}
                                </button>;
                              })}
                            </div>
                          </div>
                        )) : <p>{answer.answer}</p>}
                      </div>
                      {answer.relationships.length > 0 && (
                        <details className="mt-3 border-t border-[#283548] pt-2 text-sm">
                          <summary className="cursor-pointer text-[#b1e8ff]">Traversed case relationships</summary>
                          <ul className="mt-2 space-y-2">
                            {answer.relationships.map((edge, i) => (
                              <li key={i}>
                                <button type="button" className="flex flex-wrap items-center gap-1 text-left text-xs text-[#c5d5e7]"
                                  onClick={() => setSelected(answer.evidence.find((p) => p.id === edge.evidence_id) ?? null)}>
                                  {edge.path.join(' → ')} <ArrowRight size={12} /> {edge.type} evidence
                                </button>
                              </li>
                            ))}
                          </ul>
                        </details>
                      )}
                    </article>
                  ))}
                </div>
              </li>
            ))}
          </ol>
          <form onSubmit={submit} className="space-y-3 px-5 pb-5">
            <div className="flex flex-wrap items-center gap-4 text-sm">
              <label className="flex items-center gap-2">
                Retrieval
                <select value={mode} disabled={combine} onChange={(event) => setMode(event.target.value as Mode)}
                  className="rounded-lg border border-[#364964] bg-[#111927] px-2 py-1">
                  {Object.entries(modes).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
                </select>
              </label>
              <label className="flex items-center gap-2 text-[#bacadc]">
                <input type="checkbox" checked={gemini} onChange={(event) => setGemini(event.target.checked)} />
                Send my question and selected excerpts to Google Gemini
              </label>
            </div>
            <details className="text-sm text-[#bacadc]">
              <summary className="cursor-pointer">Retrieval filters</summary>
              <div className="mt-2 grid gap-2 sm:grid-cols-3">
                <label className="space-y-1">Court
                  <input value={court} onChange={(event) => setCourt(event.target.value)} maxLength={120}
                    placeholder="e.g. Supreme Court" className="w-full rounded border border-[#364964] bg-[#0e1624] p-1.5" />
                </label>
                <label className="space-y-1">From year
                  <input type="number" value={yearFrom} onChange={(event) => setYearFrom(event.target.value)}
                    min={1800} max={2200} className="w-full rounded border border-[#364964] bg-[#0e1624] p-1.5" />
                </label>
                <label className="space-y-1">Through year
                  <input type="number" value={yearTo} onChange={(event) => setYearTo(event.target.value)}
                    min={1800} max={2200} className="w-full rounded border border-[#364964] bg-[#0e1624] p-1.5" />
                </label>
              </div>
              <label className="mt-2 flex items-center gap-2">
                <input type="checkbox" checked={lexical} onChange={(event) => setLexical(event.target.checked)} />
                Include keyword matches in hybrid retrieval
              </label>
            </details>
            <label className="sr-only" htmlFor="research-question">Legal research question</label>
            <div className="flex gap-2">
              <input id="research-question" value={question} onChange={(event) => setQuestion(event.target.value)}
                maxLength={2000} placeholder="Ask about a case, provision, or citation"
                className="min-w-0 flex-1 rounded-lg border border-[#364964] bg-[#0e1624] px-3 py-2 text-sm" />
              <button type="submit" disabled={loading || !question.trim()}
                className="inline-flex items-center gap-2 rounded-lg bg-[#93dafb] px-3 py-2 text-sm font-semibold text-[#0a2536] disabled:opacity-50">
                {loading ? <Loader2 size={16} className="animate-spin" /> : <Send size={16} />} Ask
              </button>
            </div>
            {error && <p role="alert" className="text-sm text-[#ffb4ac]">{error}</p>}
          </form>
        </div>

        {selected && (
          <aside className="min-w-0 border-t border-[#283548] p-5 xl:border-l xl:border-t-0" aria-label="Selected source evidence">
            <h3 className="flex items-center gap-2 font-semibold"><FileText size={17} /> {selected.title}</h3>
            <p className="mt-1 text-xs text-[#a9c4dc]">
              {[selected.page && 'PDF page ' + selected.page, selected.paragraph && 'Paragraph ' + selected.paragraph].filter(Boolean).join(' · ')}
            </p>
            <blockquote className="my-3 max-h-48 overflow-auto border-l-2 border-[#5396bc] pl-3 text-sm leading-relaxed text-[#bed0e3]">{selected.text}</blockquote>
            {selected.url && (
              <>
                <a href={selected.url} target="_blank" rel="noreferrer" className="text-sm text-[#b1e8ff] underline">Open source PDF</a>
                {selected.preview_url && (
                  <div className="mt-3 max-h-96 overflow-auto rounded-lg border border-[#283548]">
                    <Image src={selected.preview_url} width={900} height={1200} unoptimized
                      alt={'PDF page ' + selected.page + ' of ' + selected.title} className="h-auto w-full" />
                  </div>
                )}
              </>
            )}
          </aside>
        )}
      </div>
    </div>
  );
}
