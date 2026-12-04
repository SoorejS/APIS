export interface Namespace { id: string; name: string; description?: string; }
export interface PromptChange { before: string; after: string; }
export interface PromptTimeline {
  id: string; namespace_id: string; namespace: string; version: string; status: string; date: string | null;
  rationale: string; prompt: string;
  diff: { added: string[]; removed: string[]; modified: (string | PromptChange)[] };
  deltas: { label: string; value: string; trend: string }[];
  deployment: { percentage: number; outcome: string | null; rollbackReason: string | null };
}
export type SeriesPoint = Record<string, string | number | null>;
export interface Overview {
  observedAt: string;
  metrics: { totalRequests: number; recentRequests: number; activeNamespaces: number; activePromptVersions: number;
    avgLatency: number | null; activeCanaryRollouts: number; driftAlerts: number; providerFallbacks: number };
  charts: { requestsOverTime: SeriesPoint[]; providerDistribution: { name: string; usage: number }[] };
}
export interface RuntimeMetrics {
  observedAt: string; period: { start: string; end: string };
  metrics: { totalRequests: number; successRate: number | null; failureRate: number | null; thumbsUp: number;
    thumbsDown: number; avgLatency: number | null; totalTokens: number | null; tokenCoverage: number | null };
  charts: { requestsOverTime: SeriesPoint[]; latencyTrend: SeriesPoint[]; feedbackTrend: SeriesPoint[];
    providerDistribution: { name: string; usage: number }[]; categoryBreakdown: { name: string; value: number }[] };
}
export interface ActivityEvent { id: string; time: string; action: string; description: string; initials: string; status: string; }
export interface Deployment {
  id: string; namespace: string; version: string; status: string; stage: string; traffic: number; duration: string;
  startedAt: string; rollbackReason: string | null;
  metrics: { name: string; baseline: string; current: string; delta: string; status: string }[];
}
export interface DriftAlert { id: string; namespace: string; category: string; metric: string; severity: string;
  recommendation: string; status: string; timestamp: string; }
export interface DriftMetrics { observedAt: string; alerts: DriftAlert[]; charts: { latency: SeriesPoint[]; hallucination: SeriesPoint[]; thumbsDown: SeriesPoint[] }; }
export interface FailurePattern { id: string; namespace_id: string; title: string; diagnosis: string; category: string;
  severity: string; interaction_count: number; recurrence_rate: number; recurrence_trend: number; cluster_confidence: number;
  cluster_cohesion: number; diagnosis_confidence: number; exemplar_interaction_ids: string[]; is_demo: boolean; }
export interface BenchmarkCase { id: string; archetype: string; input_prompt: string; expected_output_criteria: string;
  negative_constraint: string | null; assertion_type: string; is_validated: boolean; validation_confidence: number; }
export interface BenchmarkSuite { id: string; namespace_id: string; version_number: number; case_count: number; is_demo: boolean; cases: BenchmarkCase[]; }
export interface AnalysisJob { id: string; status: string; progress: number; tests_generated: number; error_message: string | null; }
export interface EvaluationResult { suite_version: number; total_cases: number; passed_cases: number; overall_pass_rate: number;
  case_results: { case_id: string; archetype: string; passed: boolean; actual_output: string; rationale: string }[]; }
export interface Candidate { id: string; status: string; hypothesis: string; prompt_content: string; proposed_change: string; expected_effect: string;
  potential_risk: string; benchmark_passed: number; benchmark_total: number; holdout_passed: number | null; holdout_total: number | null;
  rejection_stage: string | null; rejection_reason: string | null; ranking_score: number; }
export interface Experiment { id: string; namespace_id: string; status: string; selected_candidate_id: string | null; candidate_count: number;
  baseline_benchmark_passed: number; baseline_benchmark_total: number; baseline_holdout_passed: number; baseline_holdout_total: number;
  improvement_delta: number; candidates: Candidate[]; error_message?: string | null; }
export interface Comparison { experiment_id: string; baseline: { score: number; benchmark_passed: number; benchmark_total: number;
  holdout_passed: number; holdout_total: number }; candidates: Candidate[]; selected_candidate: Candidate | null; decision_rationale: string; }
export interface Dataset { version: string; sha256: string; case_count: number; }
