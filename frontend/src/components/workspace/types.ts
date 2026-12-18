export type Job = {
  id: number;
  title: string;
  description: string;
  required_skills: string[];
  required_qualifications: string[];
  minimum_experience: number;
  location: string | null;
  employment_type: string;
  salary_min: number | null;
  salary_max: number | null;
  salary_currency: string;
  salary_period: string;
  total_positions: number;
  allocated_positions: number;
  available_positions: number;
  ats_min_score: number;
  assessment_pass_score: number;
  assessment_question_count: number;
  assessment_duration_minutes: number;
  assessment_max_violations: number;
  offer_terms: Record<string, string | number | boolean | null> | null;
  offer_validity_days: number;
  is_active: boolean;
  created_at: string;
  updated_at: string | null;
};

export type GmailHealth = {
  connected: boolean;
  gmail_address: string | null;
  connected_at: string | null;
  can_send: boolean;
  activation_cutoff: string | null;
  last_sync_started_at: string | null;
  last_sync_completed_at: string | null;
  last_sync_status: string | null;
  last_sync_error: string | null;
  last_sync_stats: Record<string, unknown> | null;
  messages: number;
  messages_failed: number;
  messages_pending: number;
};

export type DashboardSummary = {
  jobs: { total: number; active: number; closed: number };
  positions: { total: number; allocated: number; available: number };
  applicants: { unique: number; resume_versions: number; extraction_failed: number; duplicates_ignored: number };
  matching: { pending: number; completed: number; failed: number; ats_qualified: number };
  candidates: { total: number; by_status: Record<string, number>; hired: number };
  assessments: {
    invited: number;
    in_progress: number;
    completed: number;
    passed: number;
    failed: number;
    terminated: number;
    awaiting_delivery: number;
  };
  offers: {
    total: number;
    pending_delivery: number;
    pending_response: number;
    accepted: number;
    rejected: number;
    expired: number;
    position_unavailable: number;
  };
  conversion: {
    ats_qualification_rate: number | null;
    assessment_completion_rate: number | null;
    assessment_pass_rate: number | null;
    offer_acceptance_rate: number | null;
    application_to_hire_rate: number | null;
  };
  gmail: GmailHealth;
};

export type PipelineCandidate = {
  candidate_id: number;
  job_id: number;
  job_title: string;
  full_name: string;
  email: string;
  experience_years: number | null;
  ats_score: number;
  ats_min_score: number;
  matched_skills: string[];
  missing_skills: string[];
  status: string;
  assessment_status: string | null;
  assessment_score: number | null;
  assessment_passed: boolean | null;
  assessment_violations: number | null;
  offer_status: string | null;
  position_allocated: boolean;
  created_at: string;
};

export type OfferRow = {
  id: number;
  candidate_name: string;
  candidate_email: string;
  job_id: number;
  job_title: string;
  status: string;
  delivery_attempts: number;
  last_delivery_error: string | null;
  sent_at: string | null;
  expires_at: string;
  responded_at: string | null;
  position_allocated: boolean;
};

export type JobStatistics = {
  job_id: number;
  job_title: string;
  is_active: boolean;
  total_positions: number;
  allocated_positions: number;
  available_positions: number;
  applications_evaluated: number;
  average_ats_score: number | null;
  ats_qualified: number;
  assessments_invited: number;
  assessments_completed: number;
  assessments_passed: number;
  assessments_terminated: number;
  offers_sent: number;
  offers_accepted: number;
  offers_rejected: number;
  offers_expired: number;
};
