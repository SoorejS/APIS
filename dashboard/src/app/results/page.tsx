"use client";
import { useQuery } from "@tanstack/react-query";
import { fetchExperiments } from "@/lib/api-client";
import { Card, CardHeader, CardContent, CardTitle } from "@/components/ui/card";

export default function ResultsPage() {
  const { data, error, isPending } = useQuery({ queryKey: ["experiments"], queryFn: fetchExperiments });
  return <div className="space-y-6 p-4 md:p-8"><h1 className="text-3xl font-bold">Controlled Evaluation Results</h1>
    <p className="text-muted-foreground">Persisted application experiments. Historical simulation artifacts are excluded from these results. Holdouts used for selection are validation evidence, not an independent final test.</p>
    {error && <p role="alert" className="text-red-500">{error.message}</p>}
    {isPending && <p>Loading results…</p>}
    {data?.length === 0 && <p>No experiments recorded. Start an experiment from Optimize.</p>}
    {data?.map(exp => <Card key={exp.id}><CardHeader><CardTitle>Experiment {exp.id.slice(0, 8)} — {exp.status}</CardTitle></CardHeader><CardContent className="space-y-3">
      <p>Baseline benchmark: {exp.baseline_benchmark_passed}/{exp.baseline_benchmark_total}. Holdout: {exp.baseline_holdout_passed}/{exp.baseline_holdout_total}.</p>
      {exp.error_message && <p role="alert">{exp.error_message}</p>}
      {exp.candidates.map(c => <div key={c.id} className="border-l-2 pl-3"><p className="font-medium">{c.hypothesis} — {c.status}</p><p>Benchmark {c.benchmark_passed}/{c.benchmark_total}; holdout {c.holdout_passed ?? "unavailable"}/{c.holdout_total ?? "unavailable"}.</p>{c.rejection_reason && <p>{c.rejection_reason}</p>}</div>)}
    </CardContent></Card>)}
  </div>;
}
