/**
 * PracticeGO Local Backend API Client
 * Connects frontend directly to the local FastAPI persistence layer at http://127.0.0.1:8000/api/v1.
 * Provides typed responses with graceful fallback handling and client authentication headers.
 */

import { isTauri, invoke } from '@tauri-apps/api/core';

export const getApiBaseUrl = (): string => {
  if (typeof window !== 'undefined') {
    if (window.location.protocol === 'tauri:' || window.location.hostname === 'tauri.localhost' || (window as any).__TAURI_INTERNALS__) {
      return 'http://127.0.0.1:8000/api/v1';
    }
  }
  return '/api/v1';
};

const API_BASE_URL = getApiBaseUrl();

export interface HealthData {
  status: string;
  app_name: string;
  version: string;
  database_connected: boolean;
  database_integrity: string;
  active_term: string | null;
  free_tier_enforced: boolean;
}

export interface BackendSubject {
  id: 'ips' | 'webdev' | 'maths';
  term_id: string;
  name: string;
  subtitle: string;
  accent_color: string;
  icon_name: string;
  is_coding: boolean;
  sort_order: number;
  total_questions: number;
  completed_questions: number;
  progress_percent: number;
  accuracy_percent: number;
}

export interface BackendDailyTask {
  id: string;
  title: string;
  is_completed: boolean;
  sort_order: number;
}

export interface BackendDailyTarget {
  id: string;
  target_date: string;
  target_count: number;
  completed_count: number;
  tasks: BackendDailyTask[];
}

export interface BackendAttempt {
  id: string;
  question_id: string;
  subject_id: string;
  attempt_type: 'coding' | 'mcq';
  submitted_code?: string;
  selected_option_id?: string;
  is_correct: boolean;
  score_percent: number;
  passed_test_cases: number;
  total_test_cases: number;
  test_results: Array<{ case?: number; passed: boolean; got?: string; expected?: string }>;
  runtime_ms?: number;
  memory_mb?: number;
  error_message?: string;
  attempted_at: string;
  question_title?: string;
  subject_name?: string;
}

export interface BackendQuote {
  id: string;
  text: string;
  author: string;
  tag?: string;
}

export interface DashboardSummaryData {
  active_term: { id: string; name: string } | null;
  subjects: BackendSubject[];
  daily_target: BackendDailyTarget;
  recent_attempts: BackendAttempt[];
  quote: BackendQuote;
  total_questions_solved: number;
  overall_accuracy_percent: number;
  total_study_time_hours: number;
  free_tier_status: {
    model: string;
    requests_used_today: number;
    requests_limit_daily: number;
    requests_remaining: number;
    tokens_used_today: number;
    is_free_tier_enforced: boolean;
    expenditure_inr: number;
  };
}

export interface BackendQuestionBank {
  id: string;
  subject_id: string;
  topic_id?: string;
  title: string;
  difficulty: 'beginner' | 'intermediate' | 'advanced';
  provenance: 'classic' | 'ai_generated' | 'past_exam' | 'manual';
  question_count: number;
  completion_percent: number;
  created_at: string;
}

export interface BackendQuestion {
  id: string;
  question_bank_id?: string;
  subject_id: string;
  topic_id?: string;
  subtopic_id?: string;
  title: string;
  problem_statement: string;
  type: 'coding' | 'mcq' | 'tracing' | 'debugging' | 'conceptual';
  difficulty: 'beginner' | 'intermediate' | 'advanced';
  starter_code?: string;
  reference_solution?: string;
  time_complexity?: string;
  space_complexity?: string;
  hints: string[];
  explanation?: string;
  correct_option_id?: string;
  mcq_options: Array<{ id: string; text: string }>;
  examples: Array<{ input: string; output: string; explanation?: string }>;
  constraints: string[];
  provenance: string;
  provenance_note?: string;
  test_cases: Array<{ id: string; input: string; expected_output: string; is_hidden: boolean }>;
}

export interface BackupItem {
  id: string;
  filename: string;
  file_path: string;
  file_size_bytes: number;
  backup_type: string;
  status: string;
  created_at: string;
}

export interface ApiKeyStatus {
  has_key: boolean;
  preview: string;
  source?: string;
  storage: string;
}

export interface GeminiConnectionTestResult {
  success: boolean;
  code?: string;
  has_key: boolean;
  credential_source?: string;
  model: string;
  latency_ms?: number;
  http_status?: number;
  is_quota_error: boolean;
  is_auth_error: boolean;
  quota_type?: string | null;
  retry_delay?: string | null;
  message?: string;
  error_message?: string;
}

export interface BackendSubtopic {
  id: string;
  topic_id: string;
  title: string;
  learning_status: string;
  sort_order: number;
  source_page?: number;
  source_chunk_id?: string;
  raw_text?: string;
}

export interface BackendTopic {
  id: string;
  subject_id: string;
  title: string;
  unit_title?: string | null;
  chapter_title?: string | null;
  description?: string | null;
  learning_status: string;
  sort_order: number;
  created_at: string;
  subtopics: BackendSubtopic[];
  prerequisites: string[];
  total_questions: number;
  completed_questions: number;
}

export interface StagedSubtopic {
  title: string;
  raw_text: string;
  source_page?: number | null;
  source_chunk_id?: string | null;
  sort_order: number;
}

export interface StagedTopic {
  temp_id: string;
  title: string;
  unit_title?: string | null;
  chapter_title?: string | null;
  description?: string | null;
  learning_status: string;
  sort_order: number;
  explicit_prerequisites: string[];
  subtopics: StagedSubtopic[];
  source_pages: number[];
  source_chunk_ids: string[];
  source_snippet?: string | null;
  unit_source_page?: number | null;
  unit_source_chunk_id?: string | null;
  unit_source_snippet?: string | null;
  chapter_source_page?: number | null;
  chapter_source_chunk_id?: string | null;
  chapter_source_snippet?: string | null;
  confidence_score: number;
  is_uncertain?: boolean;
  flag_reason?: string | null;
  matched_topic_id?: string | null;
  matched_topic_title?: string | null;
  is_potential_duplicate?: boolean;
  duplicate_reason?: string | null;
  has_existing_attempts?: boolean;
}

export interface UnclassifiedContent {
  page_number?: number | null;
  chunk_id?: string | null;
  text_snippet: string;
  reason: string;
}

export interface StagedTopicsResponse {
  document_id: string;
  subject_id: string;
  document_filename: string;
  total_topics_found: number;
  total_subtopics_found: number;
  has_extractable_structure?: boolean;
  extraction_status?: string;
  diagnostic_message?: string | null;
  topics: StagedTopic[];
  document_prerequisites: string[];
  unclassified_content: UnclassifiedContent[];
  parsed_at: string;
}

export interface ApprovedSubtopic {
  id?: string | null;
  title: string;
  raw_text?: string | null;
  source_page?: number | null;
  source_chunk_id?: string | null;
  sort_order?: number;
}

export interface ApprovedTopic {
  temp_id?: string | null;
  existing_topic_id?: string | null;
  title: string;
  unit_title?: string | null;
  chapter_title?: string | null;
  description?: string | null;
  learning_status?: string;
  sort_order?: number;
  explicit_prerequisites?: string[];
  subtopics: ApprovedSubtopic[];
  source_pages?: number[];
  source_chunk_ids?: string[];
  source_snippet?: string | null;
  unit_source_page?: number | null;
  unit_source_chunk_id?: string | null;
  unit_source_snippet?: string | null;
  chapter_source_page?: number | null;
  chapter_source_chunk_id?: string | null;
  chapter_source_snippet?: string | null;
  confidence_score?: number;
}

export interface BatchTopicApprovalRequest {
  document_id: string;
  subject_id: string;
  topics: ApprovedTopic[];
  rejected_temp_ids?: string[];
}

export interface BatchTopicApprovalResponse {
  success: boolean;
  document_id: string;
  subject_id: string;
  approved_topics_count: number;
  created_topics_count: number;
  updated_topics_count: number;
  created_subtopics_count: number;
  reused_subtopics_count: number;
  rejected_topics_count: number;
  saved_topic_ids: string[];
  potential_duplicate_warnings: string[];
  approved_at: string;
}

export interface TopicProvenanceItem {
  document_id: string;
  document_filename?: string | null;
  relevance_score: number;
  source_pages: number[];
  source_chunk_ids: string[];
  source_snippet?: string | null;
  unit_source_page?: number | null;
  unit_source_chunk_id?: string | null;
  unit_source_snippet?: string | null;
  chapter_source_page?: number | null;
  chapter_source_chunk_id?: string | null;
  chapter_source_snippet?: string | null;
}

export interface SubtopicProvenanceItem {
  subtopic_id: string;
  subtopic_title: string;
  document_id: string;
  document_filename?: string | null;
  source_page?: number | null;
  source_chunk_id?: string | null;
  raw_text?: string | null;
}

export interface TopicProvenanceResponse {
  topic_id: string;
  topic_title: string;
  unit_title?: string | null;
  chapter_title?: string | null;
  documents: TopicProvenanceItem[];
  subtopics: SubtopicProvenanceItem[];
}

export interface BackendMaterial {
  id: string;
  subject_id: string;
  filename: string;
  mime_type: string;
  file_size_bytes: number;
  page_count: number;
  ocr_engine_used?: string | null;
  created_at: string;
  is_duplicate: boolean;
  status: string;
}

export interface DocumentSubtopicItem {
  id: string;
  topic_id: string;
  title: string;
  learning_status: string;
  sort_order: number;
  source_page?: number;
}

export interface DocumentTopicItem {
  id: string;
  subject_id: string;
  title: string;
  unit_title?: string;
  chapter_title?: string;
  description?: string;
  learning_status: string;
  sort_order: number;
  relevance_score?: number;
  source_pages: number[];
  source_snippet?: string;
  subtopics: DocumentSubtopicItem[];
}

export interface DocumentChapterGroup {
  chapter_title: string;
  topics: DocumentTopicItem[];
}

export interface DocumentUnitGroup {
  unit_title: string;
  chapters: DocumentChapterGroup[];
}

export interface DocumentHierarchyData {
  document_id: string;
  filename: string;
  subject_id: string;
  page_count: number;
  created_at: string;
  total_topics: number;
  total_subtopics: number;
  units: DocumentUnitGroup[];
}

class ApiService {
  private isOnline = false;
  private sessionToken: string | null = null;
  private sessionInitPromise: Promise<string | null> | null = null;

  setSessionToken(token: string | null) {
    this.sessionToken = token;
  }

  async initSession(): Promise<string | null> {
    if (this.sessionToken) return this.sessionToken;
    if (this.sessionInitPromise) return this.sessionInitPromise;

    this.sessionInitPromise = (async () => {
      try {
        if (typeof window !== 'undefined' && (isTauri() || (window as any).__TAURI_INTERNALS__)) {
          const token = await invoke<string>('get_session_token');
          if (token && typeof token === 'string' && token.trim().length > 0) {
            this.sessionToken = token.trim();
            return this.sessionToken;
          }
        }
      } catch (err) {
        console.warn('[ApiService] Could not load session token from Tauri:', err);
      } finally {
        // Clear promise so subsequent calls can retry if token was not ready
        this.sessionInitPromise = null;
      }
      return null;
    })();

    return this.sessionInitPromise;
  }

  private async fetchWithAuth(url: string, options: RequestInit = {}): Promise<Response> {
    if (!this.sessionToken) {
      await this.initSession();
    }
    const headers = new Headers(options.headers || {});
    if (this.sessionToken) {
      headers.set('Authorization', `Bearer ${this.sessionToken}`);
    }
    let res = await fetch(url, {
      ...options,
      headers
    });

    // If 401 Unauthorized, token might have been written after initial race or rotated
    if (res.status === 401) {
      this.sessionToken = null;
      const refreshedToken = await this.initSession();
      if (refreshedToken) {
        headers.set('Authorization', `Bearer ${refreshedToken}`);
        res = await fetch(url, {
          ...options,
          headers
        });
      }
    }

    return res;
  }

  async checkHealth(): Promise<HealthData | null> {
    try {
      await this.initSession();
      const res = await fetch(`${API_BASE_URL}/health`, { signal: AbortSignal.timeout(2000) });
      if (!res.ok) return null;
      const data = await res.json();
      this.isOnline = true;
      return data;
    } catch {
      this.isOnline = false;
      return null;
    }
  }

  get online(): boolean {
    return this.isOnline;
  }

  async getDashboardSummary(): Promise<DashboardSummaryData | null> {
    try {
      const res = await this.fetchWithAuth(`${API_BASE_URL}/analytics/dashboard`, { signal: AbortSignal.timeout(3000) });
      if (!res.ok) return null;
      this.isOnline = true;
      return await res.json();
    } catch {
      this.isOnline = false;
      return null;
    }
  }

  async getSubjects(): Promise<BackendSubject[] | null> {
    try {
      const res = await this.fetchWithAuth(`${API_BASE_URL}/subjects`, { signal: AbortSignal.timeout(2500) });
      if (!res.ok) return null;
      return await res.json();
    } catch {
      return null;
    }
  }

  async getQuestionBanks(subjectId?: string): Promise<BackendQuestionBank[] | null> {
    try {
      const url = subjectId ? `${API_BASE_URL}/question-banks?subject_id=${subjectId}` : `${API_BASE_URL}/question-banks`;
      const res = await this.fetchWithAuth(url, { signal: AbortSignal.timeout(2500) });
      if (!res.ok) return null;
      return await res.json();
    } catch {
      return null;
    }
  }

  async getQuestion(id: string): Promise<BackendQuestion | null> {
    try {
      const res = await this.fetchWithAuth(`${API_BASE_URL}/questions/${id}`, { signal: AbortSignal.timeout(2500) });
      if (!res.ok) return null;
      return await res.json();
    } catch {
      return null;
    }
  }

  async recordAttempt(attempt: {
    question_id: string;
    subject_id: string;
    attempt_type: 'coding' | 'mcq';
    submitted_code?: string;
    selected_option_id?: string;
    is_correct: boolean;
    score_percent: number;
    passed_test_cases?: number;
    total_test_cases?: number;
    test_results?: Array<{ case?: number; passed: boolean; got?: string; expected?: string }>;
    runtime_ms?: number;
    memory_mb?: number;
    error_message?: string;
  }): Promise<BackendAttempt | null> {
    try {
      const res = await this.fetchWithAuth(`${API_BASE_URL}/attempts`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(attempt),
        signal: AbortSignal.timeout(3500)
      });
      if (!res.ok) return null;
      return await res.json();
    } catch {
      return null;
    }
  }

  async getRecentAttempts(limit = 10): Promise<BackendAttempt[] | null> {
    try {
      const res = await this.fetchWithAuth(`${API_BASE_URL}/attempts/recent?limit=${limit}`, { signal: AbortSignal.timeout(2500) });
      if (!res.ok) return null;
      return await res.json();
    } catch {
      return null;
    }
  }

  async getQuestionAttempts(questionId: string): Promise<BackendAttempt[] | null> {
    try {
      const res = await this.fetchWithAuth(`${API_BASE_URL}/attempts/question/${questionId}`, { signal: AbortSignal.timeout(2500) });
      if (!res.ok) return null;
      return await res.json();
    } catch {
      return null;
    }
  }

  async getBackups(): Promise<BackupItem[] | null> {
    try {
      const res = await this.fetchWithAuth(`${API_BASE_URL}/backups`, { signal: AbortSignal.timeout(3000) });
      if (!res.ok) return null;
      return await res.json();
    } catch {
      return null;
    }
  }

  async createBackup(): Promise<BackupItem | null> {
    try {
      const res = await this.fetchWithAuth(`${API_BASE_URL}/backups`, {
        method: 'POST',
        signal: AbortSignal.timeout(5000)
      });
      if (!res.ok) return null;
      return await res.json();
    } catch {
      return null;
    }
  }

  async restoreBackup(backupId: string): Promise<{ status: string; restored_from: string } | null> {
    try {
      const res = await this.fetchWithAuth(`${API_BASE_URL}/backups/restore`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ backup_id: backupId }),
        signal: AbortSignal.timeout(8000)
      });
      if (!res.ok) return null;
      return await res.json();
    } catch {
      return null;
    }
  }

  async getApiKeyStatus(): Promise<ApiKeyStatus | null> {
    try {
      const res = await this.fetchWithAuth(`${API_BASE_URL}/settings/api-key`, { signal: AbortSignal.timeout(2000) });
      if (!res.ok) return null;
      return await res.json();
    } catch {
      return null;
    }
  }

  async configureApiKey(apiKey: string): Promise<ApiKeyStatus | null> {
    try {
      const res = await this.fetchWithAuth(`${API_BASE_URL}/settings/api-key`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ api_key: apiKey }),
        signal: AbortSignal.timeout(4000)
      });
      if (!res.ok) return null;
      return await res.json();
    } catch {
      return null;
    }
  }

  async deleteApiKey(): Promise<ApiKeyStatus | null> {
    try {
      const res = await this.fetchWithAuth(`${API_BASE_URL}/settings/api-key`, {
        method: 'DELETE',
        signal: AbortSignal.timeout(4000)
      });
      if (!res.ok) return null;
      return await res.json();
    } catch {
      return null;
    }
  }

  async testGeminiConnection(candidateKey?: string): Promise<GeminiConnectionTestResult> {
    try {
      const res = await this.fetchWithAuth(`${API_BASE_URL}/settings/test-gemini`, {
        method: 'POST',
        headers: candidateKey ? { 'Content-Type': 'application/json' } : undefined,
        body: candidateKey ? JSON.stringify({ api_key: candidateKey }) : undefined,
        signal: AbortSignal.timeout(35000)
      });
      if (res.ok) {
        return await res.json();
      }
      const err = await res.json().catch(() => ({}));
      return {
        success: false,
        code: 'GEMINI_API_ERROR',
        has_key: false,
        credential_source: 'none',
        model: 'gemini-3.8-flash',
        is_quota_error: false,
        is_auth_error: false,
        error_message: err.detail || `Server error (${res.status})`
      };
    } catch (e: any) {
      return {
        success: false,
        code: 'NETWORK_UNAVAILABLE',
        has_key: false,
        credential_source: 'none',
        model: 'gemini-3.8-flash',
        is_quota_error: false,
        is_auth_error: false,
        error_message: e.name === 'TimeoutError' ? 'Gemini connection probe timed out (35s)' : `Network error: ${e.message}`
      };
    }
  }

  async getTopics(subjectId: string): Promise<BackendTopic[] | null> {
    try {
      const res = await this.fetchWithAuth(`${API_BASE_URL}/topics?subject_id=${subjectId}`, { signal: AbortSignal.timeout(3000) });
      if (!res.ok) return null;
      return await res.json();
    } catch {
      return null;
    }
  }

  async getTopicProvenance(topicId: string): Promise<TopicProvenanceResponse | null> {
    try {
      const res = await this.fetchWithAuth(`${API_BASE_URL}/topics/${topicId}/provenance`, { signal: AbortSignal.timeout(3000) });
      if (!res.ok) return null;
      return await res.json();
    } catch {
      return null;
    }
  }

  async getMaterials(subjectId?: string): Promise<BackendMaterial[] | null> {
    try {
      const url = subjectId ? `${API_BASE_URL}/materials?subject_id=${subjectId}` : `${API_BASE_URL}/materials`;
      const res = await this.fetchWithAuth(url, { signal: AbortSignal.timeout(3000) });
      if (!res.ok) return null;
      return await res.json();
    } catch {
      return null;
    }
  }

  async getDocumentHierarchy(documentId: string): Promise<DocumentHierarchyData | null> {
    try {
      const res = await this.fetchWithAuth(`${API_BASE_URL}/materials/${documentId}/hierarchy`, {
        signal: AbortSignal.timeout(5000)
      });
      if (!res.ok) return null;
      return await res.json();
    } catch {
      return null;
    }
  }

  async uploadMaterial(file: File, subjectId: string): Promise<BackendMaterial> {
    const formData = new FormData();
    formData.append('file', file);
    formData.append('subject_id', subjectId);
    let res: Response;
    try {
      res = await this.fetchWithAuth(`${API_BASE_URL}/materials/upload`, {
        method: 'POST',
        body: formData,
        signal: AbortSignal.timeout(60000)
      });
    } catch (netErr: any) {
      if (netErr.name === 'TimeoutError' || netErr.name === 'AbortError') {
        throw new Error('Study material upload timed out after 60 seconds.');
      }
      throw new Error(`Connection error during upload: ${netErr.message || 'Server unreachable'}`);
    }

    if (!res.ok) {
      let errorMsg = `Server returned HTTP ${res.status}`;
      try {
        const errJson = await res.json();
        if (errJson && errJson.detail) {
          errorMsg = typeof errJson.detail === 'string' ? errJson.detail : JSON.stringify(errJson.detail);
        }
      } catch {
        const text = await res.text().catch(() => '');
        if (text) errorMsg = text;
      }
      throw new Error(errorMsg);
    }
    return await res.json();
  }

  async ingestTextMaterial(subjectId: string, title: string, textContent: string): Promise<BackendMaterial> {
    let res: Response;
    try {
      res = await this.fetchWithAuth(`${API_BASE_URL}/materials/text`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ subject_id: subjectId, title, text_content: textContent }),
        signal: AbortSignal.timeout(15000)
      });
    } catch (netErr: any) {
      throw new Error(`Connection error during notes ingestion: ${netErr.message || 'Server unreachable'}`);
    }

    if (!res.ok) {
      let errorMsg = `Server returned HTTP ${res.status}`;
      try {
        const errJson = await res.json();
        if (errJson && errJson.detail) {
          errorMsg = typeof errJson.detail === 'string' ? errJson.detail : JSON.stringify(errJson.detail);
        }
      } catch {
        const text = await res.text().catch(() => '');
        if (text) errorMsg = text;
      }
      throw new Error(errorMsg);
    }
    return await res.json();
  }

  async extractDocumentTopics(documentId: string): Promise<StagedTopicsResponse> {
    let res: Response;
    try {
      res = await this.fetchWithAuth(`${API_BASE_URL}/materials/${documentId}/extract-topics`, {
        method: 'POST',
        signal: AbortSignal.timeout(30000)
      });
    } catch (netErr: any) {
      throw new Error(`Connection error during topic extraction: ${netErr.message || 'Server unreachable'}`);
    }

    if (!res.ok) {
      let errorMsg = `Topic extraction failed (HTTP ${res.status})`;
      try {
        const errJson = await res.json();
        if (errJson && errJson.detail) {
          errorMsg = typeof errJson.detail === 'string' ? errJson.detail : JSON.stringify(errJson.detail);
        }
      } catch {
        const text = await res.text().catch(() => '');
        if (text) errorMsg = text;
      }
      throw new Error(errorMsg);
    }
    return await res.json();
  }

  async batchApproveTopics(payload: BatchTopicApprovalRequest): Promise<BatchTopicApprovalResponse> {
    const res = await this.fetchWithAuth(`${API_BASE_URL}/topics/batch-approve`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
      signal: AbortSignal.timeout(10000)
    });
    if (!res.ok) {
      let errorMsg = `Server error HTTP ${res.status}`;
      try {
        const errData = await res.json();
        if (errData && errData.detail) {
          if (typeof errData.detail === 'string') {
            errorMsg = errData.detail;
          } else if (Array.isArray(errData.detail) && errData.detail.length > 0 && errData.detail[0].msg) {
            errorMsg = errData.detail[0].msg;
          } else {
            errorMsg = JSON.stringify(errData.detail);
          }
        }
      } catch {
        // fallback to default errorMsg
      }
      throw new Error(errorMsg);
    }
    return await res.json();
  }

  // ============================================================================
  // Stage 3.5.6: Academic Content OCR & Review Workspace
  // ============================================================================

  async runDocumentOCR(documentId: string, dpi: number = 200): Promise<any> {
    const res = await this.fetchWithAuth(`${API_BASE_URL}/materials/${documentId}/run-ocr?dpi=${dpi}`, {
      method: 'POST',
      signal: AbortSignal.timeout(60000) // 60s for full OCR
    });
    if (!res.ok) {
      let msg = `OCR error HTTP ${res.status}`;
      try {
        const d = await res.json();
        if (d && d.detail) msg = d.detail;
      } catch {}
      throw new Error(msg);
    }
    return await res.json();
  }

  async getDocumentReview(documentId: string): Promise<OCRDocumentReview | null> {
    try {
      const res = await this.fetchWithAuth(`${API_BASE_URL}/materials/${documentId}/review`, {
        signal: AbortSignal.timeout(10000)
      });
      if (!res.ok) return null;
      return await res.json();
    } catch {
      return null;
    }
  }

  async getPageReview(documentId: string, pageNumber: number): Promise<OCRPageReviewDetail | null> {
    try {
      const res = await this.fetchWithAuth(`${API_BASE_URL}/materials/${documentId}/pages/${pageNumber}/review`, {
        signal: AbortSignal.timeout(10000)
      });
      if (!res.ok) return null;
      return await res.json();
    } catch {
      return null;
    }
  }

  async recordRegionCorrection(
    documentId: string,
    regionId: string,
    action: 'accept' | 'edit' | 'mark_unreadable' | 'mark_incorrect_classification',
    correctedText?: string,
    correctedClassification?: string,
    notes?: string
  ): Promise<any> {
    const payload = {
      action,
      corrected_text: correctedText,
      corrected_classification: correctedClassification,
      notes
    };
    const res = await this.fetchWithAuth(`${API_BASE_URL}/materials/${documentId}/regions/${regionId}/correct`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
      signal: AbortSignal.timeout(10000)
    });
    if (!res.ok) {
      let msg = `Correction failed HTTP ${res.status}`;
      try {
        const d = await res.json();
        if (d && d.detail) msg = d.detail;
      } catch {}
      throw new Error(msg);
    }
    return await res.json();
  }

  getPageImageUrl(documentId: string, pageNumber: number): string {
    return `${API_BASE_URL}/materials/${documentId}/pages/${pageNumber}/image`;
  }

  getRegionCropUrl(documentId: string, pageNumber: number, regionIndex: number): string {
    return `${API_BASE_URL}/materials/${documentId}/pages/${pageNumber}/regions/${regionIndex}/crop`;
  }

  async getCloudConsent(): Promise<{ cloud_ai_consent: boolean; disclosed_policy: string }> {
    const res = await this.fetchWithAuth(`${API_BASE_URL}/settings/cloud-consent`);
    if (!res.ok) return { cloud_ai_consent: false, disclosed_policy: '' };
    return await res.json();
  }

  async setCloudConsent(consent: boolean): Promise<{ cloud_ai_consent: boolean; disclosed_policy: string }> {
    const res = await this.fetchWithAuth(`${API_BASE_URL}/settings/cloud-consent`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ consent })
    });
    if (!res.ok) throw new Error('Failed to update cloud consent');
    return await res.json();
  }

  async generateQuestions(payload: QuestionGenerationPayload, signal?: AbortSignal): Promise<QuestionGenerationResponseDTO> {
    const res = await this.fetchWithAuth(`${API_BASE_URL}/questions/generate`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
      signal
    });
    if (!res.ok) {
      let msg = `Question generation failed (HTTP ${res.status})`;
      try {
        const d = await res.json();
        if (d && d.detail) {
          if (typeof d.detail === 'string') {
            msg = d.detail;
          } else if (typeof d.detail === 'object' && d.detail.message) {
            msg = d.detail.message;
          }
        }
      } catch {}
      throw new Error(msg);
    }
    return await res.json();
  }

  async cancelGeneration(clientRequestId: string): Promise<{ status: string; client_request_id: string; message: string }> {
    const res = await this.fetchWithAuth(`${API_BASE_URL}/questions/cancel`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ client_request_id: clientRequestId })
    });
    if (!res.ok) {
      console.warn('Backend cancel call returned', res.status);
    }
    return await res.json().catch(() => ({
      status: 'cancellation_requested',
      client_request_id: clientRequestId,
      message: 'Cancellation requested'
    }));
  }

  async reviewQuestion(questionId: string, payload: QuestionReviewPayload): Promise<QuestionReviewResponseDTO> {
    const res = await this.fetchWithAuth(`${API_BASE_URL}/questions/${questionId}/review`, {
      method: 'PATCH',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload)
    });
    if (!res.ok) {
      let msg = `Question review failed (HTTP ${res.status})`;
      try {
        const d = await res.json();
        if (d && d.detail) msg = d.detail;
      } catch {}
      throw new Error(msg);
    }
    return await res.json();
  }

  async getPendingQuestions(subjectId?: string, topicId?: string): Promise<GeneratedQuestionItemDTO[]> {
    try {
      let url = `${API_BASE_URL}/questions/pending?limit=100`;
      if (subjectId) url += `&subject_id=${encodeURIComponent(subjectId)}`;
      if (topicId) url += `&topic_id=${encodeURIComponent(topicId)}`;
      const res = await this.fetchWithAuth(url, { signal: AbortSignal.timeout(5000) });
      if (!res.ok) return [];
      const data = await res.json();
      return (data || []).map((q: any) => {
        let prov: Record<string, any> = {};
        if (q.provenance_note) {
          try {
            prov = typeof q.provenance_note === 'string' ? JSON.parse(q.provenance_note) : q.provenance_note;
          } catch {}
        }
        return {
          id: q.id,
          subject_id: q.subject_id,
          topic_id: q.topic_id,
          subtopic_id: q.subtopic_id,
          title: q.title,
          problem_statement: q.problem_statement,
          type: q.type,
          difficulty: q.difficulty,
          starter_code: q.starter_code,
          reference_solution: q.reference_solution,
          time_complexity: q.time_complexity,
          space_complexity: q.space_complexity,
          hints: q.hints || [],
          explanation: q.explanation,
          correct_option_id: q.correct_option_id,
          mcq_options: q.mcq_options || [],
          examples: q.examples || [],
          constraints: q.constraints || [],
          test_cases: q.test_cases || [],
          grounding_provenance: prov,
          provenance: q.provenance || 'ai_generated',
          question_origin: (prov?.provider_origin || (q.provenance === 'ai_generated' ? 'cloud_ai' : 'classic')) as any,
          verification_status: q.verification_status || 'pending_review',
          created_at: q.created_at
        };
      });
    } catch (e) {
      console.warn('Failed to fetch pending questions:', e);
      return [];
    }
  }

  async getQuestions(params?: {
    subject_id?: string;
    question_bank_id?: string;
    topic_id?: string;
    difficulty?: string;
    verification_status?: string;
    limit?: number;
    offset?: number;
  }): Promise<any[]> {
    try {
      const q = new URLSearchParams();
      if (params?.subject_id) q.set('subject_id', params.subject_id);
      if (params?.question_bank_id) q.set('question_bank_id', params.question_bank_id);
      if (params?.topic_id) q.set('topic_id', params.topic_id);
      if (params?.difficulty) q.set('difficulty', params.difficulty);
      if (params?.verification_status) q.set('verification_status', params.verification_status);
      if (params?.limit) q.set('limit', String(params.limit));
      if (params?.offset) q.set('offset', String(params.offset));
      const res = await this.fetchWithAuth(`${API_BASE_URL}/questions?${q.toString()}`, { signal: AbortSignal.timeout(5000) });
      if (!res.ok) return [];
      return await res.json();
    } catch {
      return [];
    }
  }

  // =========================================================================
  // Phase 5 Practice Execution Endpoints
  // =========================================================================
  async getPracticeQuestions(subjectId: string, topicId?: string, difficulty?: string): Promise<any[]> {
    try {
      let url = `${API_BASE_URL}/practice/questions?subject_id=${subjectId}`;
      if (topicId) url += `&topic_id=${encodeURIComponent(topicId)}`;
      if (difficulty) url += `&difficulty=${encodeURIComponent(difficulty)}`;
      const res = await this.fetchWithAuth(url, { signal: AbortSignal.timeout(5000) });
      if (!res.ok) return [];
      return await res.json();
    } catch {
      return [];
    }
  }

  async getPracticeQuestion(questionId: string): Promise<any | null> {
    try {
      const res = await this.fetchWithAuth(`${API_BASE_URL}/practice/questions/${questionId}`, { signal: AbortSignal.timeout(5000) });
      if (!res.ok) return null;
      return await res.json();
    } catch {
      return null;
    }
  }

  async executePracticeCode(payload: { question_id: string; code: string; language: 'java' | 'javascript'; custom_inputs?: string[] }): Promise<EvaluationReportDTO> {
    const res = await this.fetchWithAuth(`${API_BASE_URL}/practice/execute`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload)
    });
    if (!res.ok) {
      let msg = `Execution failed (HTTP ${res.status})`;
      try {
        const d = await res.json();
        if (d && d.detail) msg = d.detail;
      } catch {}
      throw new Error(msg);
    }
    return await res.json();
  }

  async submitPracticeCode(payload: { question_id: string; code: string; language: 'java' | 'javascript' }): Promise<PracticeSubmissionResponseDTO> {
    const res = await this.fetchWithAuth(`${API_BASE_URL}/practice/submit`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload)
    });
    if (!res.ok) {
      let msg = `Submission failed (HTTP ${res.status})`;
      try {
        const d = await res.json();
        if (d && d.detail) msg = d.detail;
      } catch {}
      throw new Error(msg);
    }
    return await res.json();
  }

  // =========================================================================
  // Phase 6 Mathematics MCQ Endpoints
  // =========================================================================
  async getMathsQuestions(topicId?: string, subtopicId?: string, difficulty?: string): Promise<MathsPracticeQuestionDTO[]> {
    try {
      let url = `${API_BASE_URL}/practice/maths/questions?`;
      const params: string[] = [];
      if (topicId) params.push(`topic_id=${encodeURIComponent(topicId)}`);
      if (subtopicId) params.push(`subtopic_id=${encodeURIComponent(subtopicId)}`);
      if (difficulty) params.push(`difficulty=${encodeURIComponent(difficulty)}`);
      url += params.join('&');
      const res = await this.fetchWithAuth(url, { signal: AbortSignal.timeout(5000) });
      if (!res.ok) return [];
      return await res.json();
    } catch {
      return [];
    }
  }

  async getMathsQuestion(questionId: string): Promise<any | null> {
    try {
      const res = await this.fetchWithAuth(`${API_BASE_URL}/practice/maths/questions/${questionId}`, { signal: AbortSignal.timeout(5000) });
      if (!res.ok) return null;
      return await res.json();
    } catch {
      return null;
    }
  }

  async evaluateMathsAnswer(payload: { question_id: string; selected_option_id?: string | null; time_taken_ms?: number; persist_attempt?: boolean }): Promise<MathsEvaluateResponseDTO> {
    const res = await this.fetchWithAuth(`${API_BASE_URL}/practice/maths/evaluate`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload)
    });
    if (!res.ok) {
      let msg = `Evaluation failed (HTTP ${res.status})`;
      try {
        const d = await res.json();
        if (d && d.detail) msg = d.detail;
      } catch {}
      throw new Error(msg);
    }
    return await res.json();
  }

  async submitMathsAttempt(payload: { question_id: string; selected_option_id?: string | null; time_taken_ms?: number }): Promise<MathsEvaluateResponseDTO> {
    const res = await this.fetchWithAuth(`${API_BASE_URL}/practice/maths/submit`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ ...payload, persist_attempt: true })
    });
    if (!res.ok) {
      let msg = `Submission failed (HTTP ${res.status})`;
      try {
        const d = await res.json();
        if (d && d.detail) msg = d.detail;
      } catch {}
      throw new Error(msg);
    }
    return await res.json();
  }

  async submitMathsSession(payload: MathsSessionSubmitRequestDTO): Promise<MathsSessionSubmitResponseDTO> {
    const res = await this.fetchWithAuth(`${API_BASE_URL}/practice/maths/submit-session`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload)
    });
    if (!res.ok) {
      let msg = `Session submit failed (HTTP ${res.status})`;
      try {
        const d = await res.json();
        if (d && d.detail) msg = d.detail;
      } catch {}
      throw new Error(msg);
    }
    return await res.json();
  }

  async getMathsWeakTopics(): Promise<MathsWeakTopicReportDTO[]> {
    try {
      const res = await this.fetchWithAuth(`${API_BASE_URL}/practice/maths/weak-topics`, { signal: AbortSignal.timeout(5000) });
      if (!res.ok) return [];
      return await res.json();
    } catch {
      return [];
    }
  }

  async getMathsQuestionAttempts(questionId: string): Promise<any[]> {
    try {
      const res = await this.fetchWithAuth(`${API_BASE_URL}/practice/maths/questions/${questionId}/attempts`, { signal: AbortSignal.timeout(5000) });
      if (!res.ok) return [];
      return await res.json();
    } catch {
      return [];
    }
  }

  // ==================== PHASE 7: STUDY SESSIONS ====================
  async startStudySession(payload: { subject_id?: string; topic_id?: string; subtopic_id?: string; notes?: string }): Promise<StudySession | null> {
    try {
      const res = await this.fetchWithAuth(`${API_BASE_URL}/study-sessions/start`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload)
      });
      if (!res.ok) return null;
      return await res.json();
    } catch {
      return null;
    }
  }

  async pauseStudySession(sessionId: string, activeDurationSeconds: number): Promise<StudySession | null> {
    try {
      const res = await this.fetchWithAuth(`${API_BASE_URL}/study-sessions/${sessionId}/pause`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ active_duration_seconds: activeDurationSeconds })
      });
      if (!res.ok) return null;
      return await res.json();
    } catch {
      return null;
    }
  }

  async resumeStudySession(sessionId: string, pausedDurationSeconds: number): Promise<StudySession | null> {
    try {
      const res = await this.fetchWithAuth(`${API_BASE_URL}/study-sessions/${sessionId}/resume`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ paused_duration_seconds: pausedDurationSeconds })
      });
      if (!res.ok) return null;
      return await res.json();
    } catch {
      return null;
    }
  }

  async completeStudySession(sessionId: string, payload: StudySessionCompleteRequest): Promise<StudySession | null> {
    try {
      const res = await this.fetchWithAuth(`${API_BASE_URL}/study-sessions/${sessionId}/complete`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload)
      });
      if (!res.ok) return null;
      return await res.json();
    } catch {
      return null;
    }
  }

  async abandonStudySession(sessionId: string): Promise<StudySession | null> {
    try {
      const res = await this.fetchWithAuth(`${API_BASE_URL}/study-sessions/${sessionId}/abandon`, {
        method: 'POST'
      });
      if (!res.ok) return null;
      return await res.json();
    } catch {
      return null;
    }
  }

  async getActiveStudySession(): Promise<StudySession | null> {
    try {
      const res = await this.fetchWithAuth(`${API_BASE_URL}/study-sessions/active`, { signal: AbortSignal.timeout(3000) });
      if (!res.ok) return null;
      return await res.json();
    } catch {
      return null;
    }
  }

  async getRecentStudySessions(limit = 10): Promise<StudySession[]> {
    try {
      const res = await this.fetchWithAuth(`${API_BASE_URL}/study-sessions/recent?limit=${limit}`, { signal: AbortSignal.timeout(3000) });
      if (!res.ok) return [];
      return await res.json();
    } catch {
      return [];
    }
  }

  async getTotalStudyHours(): Promise<{ total_hours: number; total_seconds: number }> {
    try {
      const res = await this.fetchWithAuth(`${API_BASE_URL}/study-sessions/total-hours`, { signal: AbortSignal.timeout(3000) });
      if (!res.ok) return { total_hours: 0, total_seconds: 0 };
      return await res.json();
    } catch {
      return { total_hours: 0, total_seconds: 0 };
    }
  }

  // ==================== PHASE 7: LEARNING ANALYTICS ====================
  async getOverallAnalytics(): Promise<OverallAnalytics | null> {
    try {
      const res = await this.fetchWithAuth(`${API_BASE_URL}/analytics/overall`, { signal: AbortSignal.timeout(4000) });
      if (!res.ok) return null;
      return await res.json();
    } catch {
      return null;
    }
  }

  async getSubjectAnalytics(subjectId: string): Promise<SubjectDetailedAnalytics | null> {
    try {
      const res = await this.fetchWithAuth(`${API_BASE_URL}/analytics/subjects/${subjectId}`, { signal: AbortSignal.timeout(4000) });
      if (!res.ok) return null;
      return await res.json();
    } catch {
      return null;
    }
  }

  async getWeakTopics(subjectId?: string): Promise<TopicPerformanceMetric[]> {
    try {
      const url = subjectId ? `${API_BASE_URL}/analytics/weak-topics?subject_id=${subjectId}` : `${API_BASE_URL}/analytics/weak-topics`;
      const res = await this.fetchWithAuth(url, { signal: AbortSignal.timeout(4000) });
      if (!res.ok) return [];
      return await res.json();
    } catch {
      return [];
    }
  }

  // ==================== PHASE 7: STUDY PLANNER & DAILY ROUTINES ====================
  async getStudyRecommendations(limit = 10, subjectId?: string): Promise<StudyRecommendation[]> {
    try {
      const url = subjectId ? `${API_BASE_URL}/planner/recommendations?limit=${limit}&subject_id=${subjectId}` : `${API_BASE_URL}/planner/recommendations?limit=${limit}`;
      const res = await this.fetchWithAuth(url, { signal: AbortSignal.timeout(5000) });
      if (!res.ok) return [];
      return await res.json();
    } catch {
      return [];
    }
  }

  async getDailyRoutine(targetDate?: string): Promise<DailyRoutine | null> {
    try {
      const url = targetDate ? `${API_BASE_URL}/planner/daily-routines?target_date=${targetDate}` : `${API_BASE_URL}/planner/daily-routines`;
      const res = await this.fetchWithAuth(url, { signal: AbortSignal.timeout(4000) });
      if (!res.ok) return null;
      return await res.json();
    } catch {
      return null;
    }
  }

  async configureDailyRoutine(payload: DailyTargetConfigRequest): Promise<DailyRoutine | null> {
    try {
      const res = await this.fetchWithAuth(`${API_BASE_URL}/planner/daily-routines/configure`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload)
      });
      if (!res.ok) return null;
      return await res.json();
    } catch {
      return null;
    }
  }

  async addRoutineTask(payload: { title: string; subject_id?: string; topic_id?: string; activity_type?: string; target_count?: number }): Promise<DailyTargetTask | null> {
    try {
      const res = await this.fetchWithAuth(`${API_BASE_URL}/planner/daily-routines/tasks`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload)
      });
      if (!res.ok) return null;
      return await res.json();
    } catch {
      return null;
    }
  }

  async updateRoutineTask(taskId: string, updates: { is_completed?: boolean; completed_count?: number }): Promise<DailyTargetTask | null> {
    try {
      const res = await this.fetchWithAuth(`${API_BASE_URL}/planner/daily-routines/tasks/${taskId}`, {
        method: 'PATCH',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(updates)
      });
      if (!res.ok) return null;
      return await res.json();
    } catch {
      return null;
    }
  }

  // ==================== PHASE 7: REVISION QUEUE ====================
  async getDueRevisions(limit = 20, subjectId?: string): Promise<RevisionItem[]> {
    try {
      const url = subjectId ? `${API_BASE_URL}/revision/due?limit=${limit}&subject_id=${subjectId}` : `${API_BASE_URL}/revision/due?limit=${limit}`;
      const res = await this.fetchWithAuth(url, { signal: AbortSignal.timeout(4000) });
      if (!res.ok) return [];
      return await res.json();
    } catch {
      return [];
    }
  }

  async postponeRevision(itemId: string, days = 1): Promise<RevisionItem | null> {
    try {
      const res = await this.fetchWithAuth(`${API_BASE_URL}/revision/${itemId}/postpone`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ days })
      });
      if (!res.ok) return null;
      return await res.json();
    } catch {
      return null;
    }
  }

  async dismissRevision(itemId: string): Promise<RevisionItem | null> {
    try {
      const res = await this.fetchWithAuth(`${API_BASE_URL}/revision/${itemId}/dismiss`, {
        method: 'POST'
      });
      if (!res.ok) return null;
      return await res.json();
    } catch {
      return null;
    }
  }

  async completeRevision(itemId: string): Promise<RevisionItem | null> {
    try {
      const res = await this.fetchWithAuth(`${API_BASE_URL}/revision/${itemId}/complete`, {
        method: 'POST'
      });
      if (!res.ok) return null;
      return await res.json();
    } catch {
      return null;
    }
  }
}

// ==================== PHASE 7 INTERFACES ====================
export interface StudySession {
  id: string;
  subject_id?: string | null;
  topic_id?: string | null;
  subtopic_id?: string | null;
  duration_minutes: number;
  active_duration_seconds: number;
  paused_duration_seconds: number;
  questions_attempted: number;
  questions_passed: number;
  questions_failed: number;
  coding_submissions_count: number;
  status: 'active' | 'paused' | 'completed' | 'abandoned';
  notes?: string | null;
  reflection?: string | null;
  started_at: string;
  ended_at?: string | null;
}

export interface StudySessionCompleteRequest {
  active_duration_seconds: number;
  paused_duration_seconds?: number;
  questions_attempted?: number;
  questions_passed?: number;
  questions_failed?: number;
  coding_submissions_count?: number;
  reflection?: string;
  notes?: string;
}

export interface DailyTargetTask {
  id: string;
  title: string;
  subject_id?: string | null;
  topic_id?: string | null;
  activity_type: string;
  target_count: number;
  completed_count: number;
  is_completed: boolean;
  sort_order: number;
}

export interface DailyRoutine {
  id: string;
  target_date: string;
  target_count: number;
  completed_count: number;
  target_duration_minutes: number;
  focus_subjects: string[];
  notes?: string | null;
  tasks: DailyTargetTask[];
}

export interface DailyTargetConfigRequest {
  target_date?: string;
  target_count: number;
  target_duration_minutes: number;
  focus_subjects: string[];
  notes?: string;
}

export interface RevisionItem {
  id: string;
  question_id: string;
  question_title: string;
  subject_id: string;
  topic_id?: string | null;
  topic_title?: string | null;
  priority: number;
  reason: 'failed_attempt' | 'manual_bookmark' | 'spaced_repetition';
  explanation?: string | null;
  interval_days: number;
  review_count: number;
  added_at: string;
  scheduled_for?: string | null;
  postponed_until?: string | null;
  status: 'pending' | 'completed' | 'postponed' | 'dismissed';
  is_resolved: boolean;
}

export interface StudyRecommendation {
  id: string;
  subject_id: string;
  topic_id: string;
  topic_title: string;
  subtopic_id?: string | null;
  subtopic_title?: string | null;
  activity_type: 'study_material' | 'revise_topic' | 'solve_java' | 'solve_js' | 'solve_maths_mcq' | 'reattempt_mistakes';
  reason: string;
  priority: 'high' | 'medium' | 'low';
  suggested_duration_minutes: number;
  prerequisites_met: boolean;
  prerequisite_details: Array<{ prerequisite_id: string; title: string; learning_status: string; is_met: boolean }>;
  canonical_learning_status: string;
  measured_accuracy_percent?: number | null;
  status: 'active' | 'accepted' | 'completed' | 'dismissed';
  created_at: string;
}

export interface TopicPerformanceMetric {
  topic_id: string;
  topic_title: string;
  subject_id: string;
  canonical_learning_status: string;
  total_attempts: number;
  correct_attempts: number;
  accuracy_percent: number | null;
  performance_band: 'insufficient_data' | 'critical_review' | 'needs_practice' | 'proficient';
  recommended_priority: 'high' | 'medium' | 'low' | 'none';
  recent_errors_count: number;
  last_attempted_at?: string | null;
}

export interface SubjectDetailedAnalytics {
  subject_id: string;
  subject_name: string;
  total_questions_attempted: number;
  total_submissions: number;
  accepted_submissions: number;
  incorrect_submissions: number;
  accuracy_percent: number | null;
  compilation_syntax_errors: number;
  runtime_errors: number;
  repeated_mistakes_count: number;
  unanswered_mcqs_count: number;
  difficulty_breakdown: Record<string, { total: number; correct: number; accuracy_percent: number | null }>;
  topics_performance: TopicPerformanceMetric[];
}

export interface OverallAnalytics {
  total_active_study_seconds: number;
  total_active_study_hours: number;
  total_sessions_completed: number;
  weekly_consistency: Array<{ date: string; day: string; active_minutes: number; questions_attempted: number; completed: boolean }>;
  accuracy_trends: Array<{ date: string; accuracy_percent: number | null; attempts_count: number }>;
}

export interface MathsMCQOptionDTO {
  id: string;
  text: string;
  distractor_reason?: string;
}

export interface MathsPracticeQuestionDTO {
  id: string;
  subject_id: string;
  topic_id?: string;
  subtopic_id?: string;
  topic_title?: string;
  subtopic_title?: string;
  title: string;
  problem_statement: string;
  difficulty: 'beginner' | 'intermediate' | 'advanced';
  type: 'mcq';
  options: MathsMCQOptionDTO[];
  hints?: string[];
  provenance?: string;
  provenance_note?: string;
  verification_status: string;
  created_at: string;
}

export interface DistractorInfoDTO {
  option_id: string;
  option_text: string;
  is_correct: boolean;
  rationale: string;
}

export interface MathsEvaluateResponseDTO {
  question_id: string;
  selected_option_id?: string | null;
  correct_option_id: string;
  is_correct: boolean;
  is_unanswered: boolean;
  score_percent: number;
  explanation: string;
  reference_solution?: string;
  distractor_analysis: DistractorInfoDTO[];
  deterministic_verification?: any;
  attempt_id?: string;
  attempted_at?: string;
}

export interface MathsSessionSubmitRequestDTO {
  session_id?: string;
  subject_id?: string;
  topic_id?: string;
  difficulty?: string;
  answers: Array<{ question_id: string; selected_option_id?: string | null; time_taken_ms?: number }>;
}

export interface MathsSessionSubmitResponseDTO {
  total_questions: number;
  answered_count: number;
  unanswered_count: number;
  correct_count: number;
  incorrect_count: number;
  score_percent: number;
  accuracy_percent: number;
  results: MathsEvaluateResponseDTO[];
  weak_topics: any[];
}

export interface MathsWeakTopicReportDTO {
  topic_id: string;
  topic_title: string;
  total_attempts: number;
  correct_attempts: number;
  accuracy_percent: number;
  status: 'proficient' | 'needs_practice' | 'critical_review';
}

export interface TestCaseResultDTO {
  case_index: number;
  is_hidden: boolean;
  input: string;
  expected_output: string;
  actual_output?: string;
  passed: boolean;
  runtime_ms: number;
  memory_mb: number;
  error?: string;
}

export interface EvaluationReportDTO {
  status: 'accepted' | 'wrong_answer' | 'compilation_error' | 'runtime_error' | 'timeout' | 'output_limit_exceeded' | 'memory_limit_exceeded';
  is_correct: boolean;
  score_percent: number;
  passed_count: number;
  total_count: number;
  total_runtime_ms: number;
  peak_memory_mb: number;
  test_results: TestCaseResultDTO[];
  compilation_error?: string;
  runtime_error?: string;
}

export interface PracticeSubmissionResponseDTO {
  attempt_id: string;
  question_id: string;
  subject_id: string;
  is_correct: boolean;
  score_percent: number;
  passed_test_cases: number;
  total_test_cases: number;
  status: string;
  total_runtime_ms: number;
  peak_memory_mb: number;
  test_results: TestCaseResultDTO[];
  compilation_error?: string;
  error_message?: string;
  attempted_at: string;
}

export interface QuestionGenerationPayload {
  subject_id: 'ips' | 'webdev' | 'maths';
  topic_ids: string[];
  subtopic_ids?: string[];
  document_id?: string;
  difficulty?: 'beginner' | 'intermediate' | 'advanced';
  question_types?: Array<'coding' | 'tracing' | 'debugging' | 'mcq'>;
  target_count?: number;
  custom_instructions?: string;
  provider_mode?: 'auto' | 'cloud_ai' | 'local_template';
  allow_general_knowledge?: boolean;
  cloud_consent?: boolean;
  client_request_id?: string;
  idempotency_key?: string;
}

export interface GeneratedQuestionItemDTO {
  id: string;
  subject_id: string;
  topic_id: string;
  subtopic_id?: string;
  title: string;
  problem_statement: string;
  type: 'coding' | 'mcq' | 'tracing' | 'debugging' | 'conceptual';
  difficulty: 'beginner' | 'intermediate' | 'advanced';
  starter_code?: string;
  reference_solution?: string;
  time_complexity?: string;
  space_complexity?: string;
  hints?: string[];
  explanation?: string;
  correct_option_id?: string;
  mcq_options?: Array<{ id: string; text: string }>;
  examples?: Array<{ input?: string; output?: string; explanation?: string }>;
  constraints?: string[];
  test_cases?: Array<{ input: string; expected_output: string; is_hidden?: boolean; sort_order?: number }>;
  grounding_provenance?: Record<string, any>;
  provenance: string;
  question_origin: 'cloud_ai' | 'local_ai' | 'local_template' | 'general_knowledge';
  verification_status: 'verified' | 'pending_review' | 'flagged';
}

export interface QuestionGenerationResponseDTO {
  batch_id: string;
  question_bank_id: string;
  subject_id: string;
  total_generated: number;
  questions: GeneratedQuestionItemDTO[];
  quota_status: {
    model: string;
    requests_used_today: number;
    requests_limit_daily: number;
    requests_remaining: number;
    tokens_used_today: number;
    is_free_tier_enforced: boolean;
  };
  provider_used: string;
  model_used: string;
  generation_mode: string;
  requested_count?: number;
  successful_count?: number;
  failed_count?: number;
  received_count?: number;
  validated_count?: number;
  rejected_count?: number;
  duplicate_count?: number;
  persisted_count?: number;
  remaining_count?: number;
  provider_attempt_count?: number;
  status?: 'completed' | 'partial' | 'failed';
  is_partial?: boolean;
  cancelled?: boolean;
  error_message?: string | null;
}

export interface QuestionReviewPayload {
  action: 'accept' | 'edit' | 'reject';
  edited_problem_statement?: string;
  edited_starter_code?: string;
  edited_reference_solution?: string;
  edited_mcq_options?: Array<{ id: string; text: string }>;
  edited_correct_option_id?: string;
  edited_explanation?: string;
}

export interface QuestionReviewResponseDTO {
  question_id: string;
  action_taken: string;
  verification_status: string;
  message: string;
  question?: any;
}

export interface OCRRegion {
  id: string;
  ocr_run_id: string;
  page_number: number;
  region_index: number;
  primary_type: 'printed_text' | 'handwritten_text' | 'code' | 'mathematical_notation' | 'diagram_or_graph' | 'non_text_graphic' | 'mixed' | 'unknown';
  secondary_types: string[];
  box_x: number;
  box_y: number;
  box_width: number;
  box_height: number;
  confidence_signals: Record<string, number>;
  raw_text: string;
  effective_text: string;
  effective_classification: string;
  line_count: number;
  review_status: 'pending' | 'accepted' | 'edited' | 'unreadable' | 'incorrect_classification';
  specialized_analysis?: {
    code?: {
      detected_language: string;
      structured_code: string;
      has_bracket_balance: boolean;
      suggestions: Array<{
        suggestion_type: string;
        reason: string;
        target_replacement: string;
        suggested_snippet: string;
        requires_confirmation: boolean;
      }>;
    };
    math?: {
      has_asymptotic_notation: boolean;
      detected_asymptotic_bounds: string[];
      detected_formulas: Array<{ original: string; representation: string; description: string }>;
      formatted_representation?: string;
    };
    diagram?: {
      crop_ready: boolean;
      box_coordinates: number[];
      contains_axes: boolean;
      labels: string[];
    };
    handwriting?: {
      uncertainty_score: number;
      verification_required: boolean;
      warning: string;
    };
  };
}

export interface OCRPageReviewSummary {
  page_number: number;
  region_count: number;
  has_unreviewed: boolean;
  has_handwriting: boolean;
  has_code: boolean;
  has_math: boolean;
  has_diagram: boolean;
}

export interface OCRDocumentReview {
  document_id: string;
  has_ocr_run: boolean;
  latest_run?: {
    id: string;
    document_id: string;
    engine: string;
    engine_version: string;
    dpi?: number;
    total_pages: number;
    pages_with_text: number;
    total_lines: number;
    status: string;
    duration_ms: number;
  } | null;
  review_progress?: {
    total_regions: number;
    pending_count: number;
    accepted_count: number;
    edited_count: number;
    unreadable_count: number;
    incorrect_classification_count: number;
    is_review_complete: boolean;
  } | null;
  pages: OCRPageReviewSummary[];
}

export interface OCRPageReviewDetail {
  document_id: string;
  ocr_run_id: string;
  page_number: number;
  page_width: number;
  page_height: number;
  page_status: string;
  raw_text: string;
  line_count: number;
  regions: OCRRegion[];
  page_image_url: string;
}

export const api = new ApiService();
