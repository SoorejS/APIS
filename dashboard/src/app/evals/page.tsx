"use client";
import { useState } from "react";
import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { fetchBenchmarkSuites, fetchPrompts, evaluatePromptOnBenchmark, validateBenchmarkCase } from "@/lib/api-client";
import { Button } from "@/components/ui/button";
import { Card, CardHeader, CardContent, CardTitle } from "@/components/ui/card";
import type { BenchmarkCase } from "@/lib/api-types";

function ReviewCase({ item }: { item: BenchmarkCase }) {
  const [assertions, setAssertions] = useState(item.expected_output_criteria);
  const cache = useQueryClient();
  const review = useMutation({ mutationFn: () => validateBenchmarkCase(item.id, JSON.parse(assertions), item.assertion_type),
    onSuccess: () => { cache.invalidateQueries({ queryKey: ["benchmark-suites"] }); cache.invalidateQueries({ queryKey: ["optimizer-suites"] }); } });
  return <div className="rounded border p-3 space-y-2"><p className="font-medium">{item.archetype} — {item.is_validated ? "reviewed" : "draft"}</p><p className="whitespace-pre-wrap">{item.input_prompt}</p>
    <label className="block text-sm">Expected assertions<textarea aria-label={`Expected assertions ${item.id}`} rows={4} className="mt-1 w-full rounded border bg-background p-2 font-mono" value={assertions} onChange={e => setAssertions(e.target.value)} disabled={item.is_validated} /></label>
    {!item.is_validated && <Button variant="outline" disabled={review.isPending} onClick={() => review.mutate()}>Approve assertions</Button>}
    {review.error && <p role="alert" className="text-red-500">{review.error.message}</p>}</div>;
}

export default function LivingEvalsPage() {
  const [demo, setDemo] = useState(false); const [suiteId, setSuiteId] = useState(""); const [promptId, setPromptId] = useState("");
  const suites = useQuery({ queryKey: ["benchmark-suites", demo], queryFn: () => fetchBenchmarkSuites({ demo }) });
  const suite = suites.data?.find(s => s.id === suiteId) || suites.data?.[0];
  const prompts = useQuery({ queryKey: ["eval-prompts", suite?.namespace_id], queryFn: () => fetchPrompts({ namespace_id: suite!.namespace_id }), enabled: !!suite });
  const prompt = prompts.data?.find(p => p.id === promptId) || prompts.data?.find(p => p.status === "active") || prompts.data?.[0];
  const evaluate = useMutation({ mutationFn: () => evaluatePromptOnBenchmark({ namespace_id: suite!.namespace_id, suite_id: suite!.id, prompt_version_id: prompt!.id }) });
  const error = suites.error || prompts.error || evaluate.error;
  return <div className="space-y-6 p-4 md:p-8"><h1 className="text-3xl font-bold">Living Benchmark Suite</h1>
    <p className="text-muted-foreground">Review grounded assertions before executing real model evaluations. Demo cases cannot satisfy production gates.</p>
    <div className="flex flex-wrap gap-3"><Button variant="outline" onClick={() => { setDemo(!demo); setSuiteId(""); setPromptId(""); evaluate.reset(); }}>{demo ? "Demo data — switch to live" : "Live data — view demo"}</Button>
      <select aria-label="Benchmark suite" className="rounded border bg-background p-2" value={suite?.id || ""} onChange={e => { setSuiteId(e.target.value); setPromptId(""); evaluate.reset(); }}><option value="" disabled>Select suite</option>{suites.data?.map(s => <option key={s.id} value={s.id}>{s.namespace_id.slice(0, 8)} — version {s.version_number}</option>)}</select>
      <select aria-label="Prompt version" className="rounded border bg-background p-2" value={prompt?.id || ""} onChange={e => { setPromptId(e.target.value); evaluate.reset(); }}><option value="" disabled>Select prompt</option>{prompts.data?.map(p => <option key={p.id} value={p.id}>{p.version} — {p.status}</option>)}</select>
      <Button disabled={demo || !suite?.cases.length || !prompt || suite.cases.some(c => !c.is_validated) || evaluate.isPending} onClick={() => evaluate.mutate()}>Run Evaluation</Button></div>
    {error && <p role="alert" className="text-red-500">{error.message}</p>}
    {evaluate.isPending && <p role="status">Executing reviewed cases…</p>}
    {evaluate.data && <Card><CardHeader><CardTitle>{evaluate.data.passed_cases}/{evaluate.data.total_cases} cases passed</CardTitle></CardHeader><CardContent>{evaluate.data.case_results.map(c => <div key={c.case_id} className="mb-3 border-l-2 pl-3"><p>{c.passed ? "Passed" : "Failed"}: {c.rationale}</p><p className="whitespace-pre-wrap">{c.actual_output}</p></div>)}</CardContent></Card>}
    {suites.data?.length === 0 && <p>No {demo ? "demo" : "live"} suites. Run failure analysis to generate drafts.</p>}
    {suite && <Card><CardHeader><CardTitle>Suite version {suite.version_number} — {suite.cases.length} cases</CardTitle></CardHeader><CardContent className="space-y-4">{suite.cases.map(c => <ReviewCase key={c.id} item={c} />)}</CardContent></Card>}
  </div>;
}
