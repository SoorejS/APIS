"use client";
import { Suspense, useState } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { fetchNamespaces, fetchPrompts, fetchBenchmarkSuites, fetchDatasets, fetchOptimizationExperiment, registerDataset, triggerAutonomousOptimization } from "@/lib/api-client";

const field = "w-full rounded border bg-background p-2 text-sm";
function OptimizeContent() {
  const router = useRouter();
  const search = useSearchParams();
  const cache = useQueryClient();
  const [namespace, setNamespace] = useState("");
  const [suiteId, setSuiteId] = useState("");
  const [holdout, setHoldout] = useState("");
  const [count, setCount] = useState(3);
  const experimentId = search.get("experiment") || "";
  const [datasetVersion, setDatasetVersion] = useState("");
  const [datasetJson, setDatasetJson] = useState("");
  const namespaces = useQuery({ queryKey: ["namespaces"], queryFn: fetchNamespaces });
  const ns = namespaces.data?.find(n => n.id === (namespace || search.get("namespace")))?.id || namespaces.data?.[0]?.id || "";
  const prompts = useQuery({ queryKey: ["optimizer-prompts", ns], queryFn: () => fetchPrompts({ namespace_id: ns }), enabled: !!ns });
  const suites = useQuery({ queryKey: ["optimizer-suites", ns], queryFn: () => fetchBenchmarkSuites({ namespace_id: ns }), enabled: !!ns });
  const datasets = useQuery({ queryKey: ["datasets", ns], queryFn: () => fetchDatasets(ns), enabled: !!ns });
  const selectedSuite = suites.data?.find(s => s.id === suiteId) || suites.data?.[0];
  const version = datasets.data?.find(d => d.version === holdout)?.version || datasets.data?.[0]?.version || "";
  const parent = prompts.data?.find(p => p.status === "active");
  const experiment = useQuery({ queryKey: ["experiment", experimentId], queryFn: () => fetchOptimizationExperiment(experimentId), enabled: !!experimentId,
    refetchInterval: q => ["completed", "failed"].includes(q.state.data?.status || "") ? false : 2000 });
  const run = useMutation({ mutationFn: () => triggerAutonomousOptimization({ namespace_id: ns, parent_configuration_id: parent!.id,
    benchmark_suite_id: selectedSuite!.id, candidate_count: count, holdout_version: version }), onSuccess: data => router.replace(`/optimize?namespace=${ns}&experiment=${data.id}`) });
  const registration = useMutation({ mutationFn: () => registerDataset(ns, datasetVersion, JSON.parse(datasetJson)),
    onSuccess: () => { cache.invalidateQueries({ queryKey: ["datasets", ns] }); setDatasetJson(""); } });
  const ready = Number.isInteger(count) && count>=1 && count<=5 && !!parent && !!version && !!selectedSuite?.cases.length && selectedSuite.cases.every(c => c.is_validated);
  const error = namespaces.error || prompts.error || suites.error || datasets.error || run.error || registration.error || experiment.error;
  return <div className="space-y-6 p-4 md:p-8">
    <h1 className="text-3xl font-bold">Autonomous Configuration Optimizer</h1>
    <p className="text-muted-foreground">Candidates are evaluated against reviewed benchmarks and a registered holdout. A selected candidate enters observed canary rollout.</p>
    {error && <p role="alert" className="text-red-500">{error.message}</p>}
    <Card><CardHeader><CardTitle>Run an experiment</CardTitle></CardHeader><CardContent className="space-y-4">
      <label className="block">Namespace<select aria-label="Namespace" className={field} value={ns} onChange={e => { setNamespace(e.target.value); setSuiteId(""); setHoldout(""); router.replace(`/optimize?namespace=${e.target.value}`); }}>
        <option value="" disabled>Select namespace</option>{namespaces.data?.map(n => <option key={n.id} value={n.id}>{n.name}</option>)}</select></label>
      <p>Active prompt: {parent?.version || "Create and activate an initial prompt first."}</p>
      <label className="block">Benchmark suite<select aria-label="Benchmark suite" className={field} value={selectedSuite?.id || ""} onChange={e => setSuiteId(e.target.value)}>
        <option value="" disabled>Select suite</option>{suites.data?.map(s => <option key={s.id} value={s.id}>Version {s.version_number} — {s.cases.filter(c => c.is_validated).length}/{s.cases.length} reviewed</option>)}</select></label>
      <label className="block">Holdout<select aria-label="Holdout" className={field} value={version} onChange={e => setHoldout(e.target.value)}>
        <option value="" disabled>Register a holdout below</option>{datasets.data?.map(d => <option key={d.version} value={d.version}>{d.version} — {d.case_count} cases</option>)}</select></label>
      <label className="block">Candidates<input aria-label="Candidates" type="number" className={field} min={1} max={5} value={count} onChange={e => setCount(Number(e.target.value))} /></label>
      <Button onClick={() => run.mutate()} disabled={!ready || run.isPending || (!!experiment.data && !["completed", "failed"].includes(experiment.data.status))}>Run Optimization Cycle</Button>
      {!ready && <p className="text-sm text-muted-foreground">An active prompt, fully reviewed benchmark and registered holdout are required.</p>}
    </CardContent></Card>
    {experiment.data && <Card><CardHeader><CardTitle>Experiment {experiment.data.status}</CardTitle></CardHeader><CardContent className="space-y-3">
      <p>Baseline: {experiment.data.baseline_benchmark_passed}/{experiment.data.baseline_benchmark_total} benchmark; {experiment.data.baseline_holdout_passed}/{experiment.data.baseline_holdout_total} holdout.</p>
      {experiment.data.error_message && <p role="alert">Evaluation unavailable: {experiment.data.error_message}</p>}
      {experiment.data.candidates.map(c => <div key={c.id} className="rounded border p-3"><p className="font-medium">{c.hypothesis}</p><p>{c.status} — benchmark {c.benchmark_passed}/{c.benchmark_total}; holdout {c.holdout_passed ?? "pending"}/{c.holdout_total ?? "pending"}</p>{c.rejection_reason && <p>{c.rejection_reason}</p>}</div>)}
    </CardContent></Card>}
    <Card><CardHeader><CardTitle>Register an immutable holdout</CardTitle></CardHeader><CardContent className="space-y-3">
      <p className="text-sm text-muted-foreground">Supply reviewed, unique test queries with explicit expected assertions. Use fresh data independent of candidate generation. Registered versions cannot be edited.</p>
      <input aria-label="Dataset version" placeholder="Version name" className={field} value={datasetVersion} onChange={e => setDatasetVersion(e.target.value)} />
      <textarea aria-label="Holdout cases" rows={7} className={field} placeholder='[{"query":"...", "assertion_type":"exact_match", "expected":{"text":"..."}}]' value={datasetJson} onChange={e => setDatasetJson(e.target.value)} />
      <Button variant="outline" disabled={!ns || !datasetVersion || !datasetJson || registration.isPending} onClick={() => registration.mutate()}>Register holdout</Button>
      {registration.isSuccess && <p>Holdout registered.</p>}
    </CardContent></Card>
  </div>;
}

export default function OptimizePage() {
  return <Suspense fallback={<p className="p-4">Loading optimizer…</p>}><OptimizeContent /></Suspense>;
}
