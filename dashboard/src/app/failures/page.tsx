"use client";
import { Suspense, useState } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import { useQuery, useMutation } from "@tanstack/react-query";
import { fetchNamespaces, fetchFailurePatterns, triggerFailureAnalysis, pollAnalysisJob } from "@/lib/api-client";
import { Card, CardHeader, CardContent, CardTitle } from "@/components/ui/card";
import { Button } from "@/components/ui/button";

function FailuresContent() {
  const router = useRouter();
  const search = useSearchParams();
  const [namespace, setNamespace] = useState("");
  const [demo, setDemo] = useState(false);
  const jobId = search.get("job") || "";
  const namespaces = useQuery({ queryKey: ["namespaces"], queryFn: fetchNamespaces });
  const ns = namespaces.data?.find(n => n.id === (namespace || search.get("namespace")))?.id || namespaces.data?.[0]?.id || "";
  const patterns = useQuery({ queryKey: ["failure-patterns", ns, demo], queryFn: () => fetchFailurePatterns({ namespace_id: ns, demo }), enabled: !!ns });
  const run = useMutation({ mutationFn: () => triggerFailureAnalysis(ns), onSuccess: job => router.replace(`/failures?namespace=${ns}&job=${job.id}`) });
  const job = useQuery({ queryKey: ["analysis-job", jobId], queryFn: () => pollAnalysisJob(jobId), enabled: !!jobId,
    refetchInterval: q => ["completed", "failed"].includes(q.state.data?.status || "") ? false : 2000 });
  const error = namespaces.error || patterns.error || run.error || job.error;
  return <div className="space-y-6 p-4 md:p-8"><h1 className="text-3xl font-bold">Failure Intelligence</h1>
    <div className="flex flex-wrap gap-3"><select aria-label="Namespace" className="rounded border bg-background p-2" value={ns} onChange={e => { setNamespace(e.target.value); router.replace(`/failures?namespace=${e.target.value}`); }}>
      <option value="" disabled>Select namespace</option>{namespaces.data?.map(n => <option key={n.id} value={n.id}>{n.name}</option>)}</select>
      <Button variant="outline" onClick={() => { setDemo(!demo); router.replace(`/failures?namespace=${ns}`); }}>{demo ? "Demo data — switch to live" : "Live data — view demo"}</Button>
      <Button disabled={!ns || demo || run.isPending || (!!job.data && !["completed", "failed"].includes(job.data.status))} onClick={() => run.mutate()}>Run Analysis</Button></div>
    {error && <p role="alert" className="text-red-500">{error.message}</p>}
    {job.data && <p role="status">Analysis {job.data.status}: {Math.round(job.data.progress * 100)}%. {job.data.tests_generated} draft tests generated. {job.data.error_message}</p>}
    <p className="text-sm text-muted-foreground">Analysis uses trusted negative feedback from the last 14 days. Clusters use reproducible lexical text features. Generated benchmark cases require review before evaluation.</p>
    {patterns.isPending && ns && <p>Loading patterns…</p>}
    {patterns.data?.length === 0 && <p>No {demo ? "demo" : "live"} failure patterns in this namespace.</p>}
    {patterns.data?.map(pattern => <Card key={pattern.id}><CardHeader><CardTitle>{pattern.title}</CardTitle></CardHeader><CardContent className="space-y-2"><p>{pattern.diagnosis}</p>
      <p>{pattern.severity} · {pattern.interaction_count} observed interactions · recurrence {(pattern.recurrence_rate * 100).toFixed(1)}%</p>
      <p className="text-sm text-muted-foreground">Cluster cohesion {pattern.cluster_cohesion.toFixed(2)}; diagnosis confidence {pattern.diagnosis_confidence.toFixed(2)} (model judgment).</p></CardContent></Card>)}
  </div>;
}

export default function FailuresPage() {
  return <Suspense fallback={<p className="p-4">Loading analysis…</p>}><FailuresContent /></Suspense>;
}
