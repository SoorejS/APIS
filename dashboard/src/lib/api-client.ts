import type { ActivityEvent, AnalysisJob, BenchmarkSuite, Comparison, Dataset, Deployment, DriftMetrics, EvaluationResult,
  Experiment, FailurePattern, Namespace, Overview, PromptTimeline, RuntimeMetrics, BenchmarkCase } from "./api-types";

const API_BASE_URL = "/api/backend/v1";
type Filters = Record<string, string | boolean | undefined>;
function search(params: Filters = {}) {
  const query = new URLSearchParams();
  Object.entries(params).forEach(([key, value]) => { if (value !== undefined && value !== "all" && value !== "") query.set(key, String(value)); });
  return query.toString();
}
async function request<T>(path: string, init?: RequestInit, version: "v1" | "v2" = "v1"): Promise<T> {
  const base = version === "v1" ? API_BASE_URL : "/api/backend/v2";
  const response = await fetch(`${base}${path}`, { ...init, headers: { "Content-Type": "application/json", ...init?.headers }, cache: "no-store" });
  if (!response.ok) {
    const body: { detail?: unknown } = await response.json().catch(() => ({}));
    throw new Error(typeof body.detail === "string" ? body.detail : `Request failed (${response.status})`);
  }
  return response.json() as Promise<T>;
}
const post = <T>(path: string, body: unknown) => request<T>(path, { method: "POST", body: JSON.stringify(body), headers: { "Idempotency-Key": crypto.randomUUID() } });

export const fetchOverviewMetrics = () => request<Overview>("/dashboard/overview");
export const fetchRecentActivity = () => request<ActivityEvent[]>("/dashboard/activity");
export const fetchNamespaces = () => request<Namespace[]>("/namespaces");
export const fetchRuntimeMetrics = (params: Filters) => request<RuntimeMetrics>(`/dashboard/runtime?${search(params)}`);
export const fetchPrompts = (params: Filters) => request<PromptTimeline[]>(`/dashboard/prompts?${search(params)}`);
export const fetchCanary = (params: Filters) => request<Deployment[]>(`/dashboard/canary?${search(params)}`);
export const fetchDrift = (params: Filters) => request<DriftMetrics>(`/dashboard/drift?${search(params)}`);
export const fetchFailurePatterns = (params: Filters = {}) => request<FailurePattern[]>(`/failures/patterns?${search({ demo: false, ...params })}`);
export const fetchBenchmarkSuites = (params: Filters = {}) => request<BenchmarkSuite[]>(`/failures/benchmarks?${search({ demo: false, ...params })}`);
export const triggerFailureAnalysis = (namespace_id: string) => post<AnalysisJob>("/failures/analyze", { namespace_id, window_days: 14, min_failures: 5, is_demo: false });
export const pollAnalysisJob = (id: string) => request<AnalysisJob>(`/failures/jobs/${id}`);
export const evaluatePromptOnBenchmark = (payload: { namespace_id: string; prompt_version_id: string; suite_id: string }) => post<EvaluationResult>("/failures/benchmarks/evaluate", payload);
export const validateBenchmarkCase = (id: string, expected: unknown, assertion_type: string) => request<BenchmarkCase>(`/failures/benchmarks/cases/${id}/validate`, { method: "PATCH", body: JSON.stringify({ expected, assertion_type }) });

async function v2<T>(path: string, init?: RequestInit) {
  return request<T>(path, init, "v2");
}
export const triggerAutonomousOptimization = (payload: { namespace_id: string; parent_configuration_id: string; benchmark_suite_id: string; candidate_count?: number; holdout_version: string }) =>
  v2<Experiment>("/optimize", { method: "POST", body: JSON.stringify({ ...payload, ranking_policy: "hierarchical_quality_first" }), headers: { "Idempotency-Key": crypto.randomUUID() } });
export const fetchOptimizationExperiment = (id: string) => v2<Experiment>(`/optimize/${id}`);
export const fetchOptimizationComparison = (id: string) => v2<Comparison>(`/optimize/${id}/comparison`);
export const fetchExperiments = () => v2<Experiment[]>("/optimize");
export const fetchDatasets = (namespace: string) => v2<Dataset[]>(`/optimize/datasets/list/${namespace}`);
export const registerDataset = (namespace_id: string, version: string, cases: unknown) => v2<Dataset>("/optimize/datasets/register", { method: "POST", body: JSON.stringify({ namespace_id, version, cases }) });
export const createNamespace = (payload: {name: string; constraints: {must_preserve: string[]}; iteration_policy: {provider: string; autonomous_enabled: boolean}}) => post<Namespace>("/namespaces",payload);
export const createPrompt = (namespace: string, version_string: string, content: string) => post<{id: string; status: string}>(`/namespaces/${namespace}/versions`,{version_string,content});
export const activateInitialPrompt = (id: string) => post<{id: string; status: string}>(`/prompts/${id}/activate`,{});
