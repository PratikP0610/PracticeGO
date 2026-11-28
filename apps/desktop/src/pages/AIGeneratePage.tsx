import React, { useState, useEffect, useRef } from 'react';
import {
  Sparkles,
  Zap,
  CheckCircle2,
  AlertCircle,
  AlertTriangle,
  FileText,
  Edit3,
  XCircle,
  Check,
  RefreshCw,
  ShieldCheck
} from 'lucide-react';
import {
  api,
  BackendMaterial,
  DocumentHierarchyData,
  GeneratedQuestionItemDTO,
  QuestionGenerationPayload
} from '../services/api';

export const AIGeneratePage: React.FC = () => {
  // Selection State
  const [subject, setSubject] = useState<'ips' | 'webdev' | 'maths'>('ips');
  const [materials, setMaterials] = useState<BackendMaterial[]>([]);
  const [selectedPdfId, setSelectedPdfId] = useState<string>('');
  const [documentHierarchy, setDocumentHierarchy] = useState<DocumentHierarchyData | null>(null);
  const [availableChapters, setAvailableChapters] = useState<string[]>([]);
  const [selectedChapter, setSelectedChapter] = useState<string>('all');
  const [availableTopics, setAvailableTopics] = useState<any[]>([]);
  const [selectedTopicId, setSelectedTopicId] = useState<string>('');
  const [selectedSubtopicIds, setSelectedSubtopicIds] = useState<string[]>([]);
  const [difficulty, setDifficulty] = useState<'beginner' | 'intermediate' | 'advanced'>('intermediate');
  const [numQuestions, setNumQuestions] = useState<number>(3);
  const [customInstructions, setCustomInstructions] = useState<string>('');
  const [cloudConsent, setCloudConsent] = useState<boolean>(false);
  const [isUpdatingConsent, setIsUpdatingConsent] = useState<boolean>(false);

  // Execution & Status State
  const [isLoadingTopics, setIsLoadingTopics] = useState<boolean>(false);
  const [isGenerating, setIsGenerating] = useState<boolean>(false);
  const [elapsedSeconds, setElapsedSeconds] = useState<number>(0);
  const [errorBanner, setErrorBanner] = useState<string | null>(null);
  const [warningBanner, setWarningBanner] = useState<string | null>(null);
  const [successBanner, setSuccessBanner] = useState<string | null>(null);
  const abortControllerRef = useRef<AbortController | null>(null);
  const activeClientRequestIdRef = useRef<string | null>(null);

  // Elapsed time counter while generating
  useEffect(() => {
    let interval: any = null;
    if (isGenerating) {
      setElapsedSeconds(0);
      interval = setInterval(() => {
        setElapsedSeconds(prev => prev + 1);
      }, 1000);
    } else {
      setElapsedSeconds(0);
    }
    return () => {
      if (interval) clearInterval(interval);
    };
  }, [isGenerating]);

  // Load cloud consent on initial render
  useEffect(() => {
    api.getCloudConsent().then(res => setCloudConsent(res.cloud_ai_consent)).catch(() => {});
  }, []);

  const handleToggleConsent = async (val: boolean) => {
    setIsUpdatingConsent(true);
    try {
      const res = await api.setCloudConsent(val);
      setCloudConsent(res.cloud_ai_consent);
    } catch (err: any) {
      setErrorBanner(`Failed to update cloud consent: ${err.message}`);
    } finally {
      setIsUpdatingConsent(false);
    }
  };

  // Results State
  const [generatedQuestions, setGeneratedQuestions] = useState<GeneratedQuestionItemDTO[]>([]);
  const [generationMeta, setGenerationMeta] = useState<{
    batchId: string;
    questionBankId: string;
    providerUsed: string;
    modelUsed: string;
    mode: string;
  } | null>(null);

  // Review & Inline Edit State
  const [editingQuestionId, setEditingQuestionId] = useState<string | null>(null);
  const [editProblemStatement, setEditProblemStatement] = useState<string>('');
  const [editStarterCode, setEditStarterCode] = useState<string>('');
  const [editExplanation, setEditExplanation] = useState<string>('');
  const [reviewActionLoading, setReviewActionLoading] = useState<string | null>(null);

  // Stage 2C: Navigation Hydration, Cancellation & Idempotency State
  const [isCancelling, setIsCancelling] = useState(false);
  const [isHydratingPending, setIsHydratingPending] = useState(false);
  const lastIdempotencyKeyRef = useRef<string | null>(null);
  const lastRequestFingerprintRef = useRef<string | null>(null);

  // Hydrate persisted pending questions on page entry or subject switch
  useEffect(() => {
    let active = true;
    const loadPendingQuestions = async () => {
      setIsHydratingPending(true);
      try {
        const pending = await api.getPendingQuestions(subject);
        if (!active) return;
        if (pending && pending.length > 0) {
          setGeneratedQuestions(prev => {
            const existingIds = new Set(prev.map(q => q.id));
            const fresh = pending.filter(q => !existingIds.has(q.id));
            return [...fresh, ...prev];
          });
        }
      } catch (e) {
        console.warn('Could not hydrate pending questions:', e);
      } finally {
        if (active) setIsHydratingPending(false);
      }
    };
    loadPendingQuestions();
    return () => {
      active = false;
    };
  }, [subject]);

  // Step 1: Load materials & PDF hierarchy when subject changes
  useEffect(() => {
    let active = true;
    const loadSubjectMaterialsAndHierarchy = async () => {
      setIsLoadingTopics(true);
      setErrorBanner(null);
      setSelectedSubtopicIds([]);
      try {
        const mats = await api.getMaterials(subject);
        if (!active) return;
        const pdfMats = (mats || []).filter(m => m.filename.toLowerCase().endsWith('.pdf'));
        setMaterials(pdfMats);

        if (pdfMats.length > 0) {
          const firstId = pdfMats[0].id;
          setSelectedPdfId(firstId);
          const hier = await api.getDocumentHierarchy(firstId);
          if (!active) return;
          setDocumentHierarchy(hier);
          if (hier) {
            const chaps = new Set<string>();
            const tops: any[] = [];
            hier.units.forEach(u => {
              u.chapters.forEach(c => {
                if (c.chapter_title) chaps.add(c.chapter_title);
                c.topics.forEach(t => tops.push(t));
              });
            });
            const chapList = Array.from(chaps);
            setAvailableChapters(chapList);
            setSelectedChapter('all');
            setAvailableTopics(tops);
            if (tops.length > 0) {
              setSelectedTopicId(tops[0].id);
            } else {
              setSelectedTopicId('');
            }
          }
        } else {
          // No PDFs uploaded yet: fallback to curriculum topics
          setSelectedPdfId('');
          setDocumentHierarchy(null);
          setAvailableChapters([]);
          setSelectedChapter('all');
          const data = await api.getTopics(subject);
          if (!active) return;
          setAvailableTopics(data || []);
          if (data && data.length > 0) {
            setSelectedTopicId(data[0].id);
          } else {
            setSelectedTopicId('');
          }
        }
      } catch (err: any) {
        if (active) setErrorBanner(`Failed to load materials for ${subject.toUpperCase()}: ${err.message}`);
      } finally {
        if (active) setIsLoadingTopics(false);
      }
    };
    loadSubjectMaterialsAndHierarchy();
    return () => { active = false; };
  }, [subject]);

  // Handler for changing source PDF
  const handlePdfChange = async (pdfId: string) => {
    setSelectedPdfId(pdfId);
    setSelectedChapter('all');
    setSelectedSubtopicIds([]);
    if (!pdfId) {
      setDocumentHierarchy(null);
      setAvailableChapters([]);
      const data = await api.getTopics(subject);
      setAvailableTopics(data || []);
      if (data && data.length > 0) setSelectedTopicId(data[0].id);
      return;
    }
    setIsLoadingTopics(true);
    try {
      const hier = await api.getDocumentHierarchy(pdfId);
      setDocumentHierarchy(hier);
      if (hier) {
        const chaps = new Set<string>();
        const tops: any[] = [];
        hier.units.forEach(u => {
          u.chapters.forEach(c => {
            if (c.chapter_title) chaps.add(c.chapter_title);
            c.topics.forEach(t => tops.push(t));
          });
        });
        setAvailableChapters(Array.from(chaps));
        setAvailableTopics(tops);
        if (tops.length > 0) {
          setSelectedTopicId(tops[0].id);
        } else {
          setSelectedTopicId('');
        }
      }
    } catch (e: any) {
      setErrorBanner(`Failed to load PDF hierarchy: ${e.message}`);
    } finally {
      setIsLoadingTopics(false);
    }
  };

  // Handler for changing chapter
  const handleChapterChange = (chap: string) => {
    setSelectedChapter(chap);
    setSelectedSubtopicIds([]);
    if (!documentHierarchy) return;

    const filtered: any[] = [];
    documentHierarchy.units.forEach(u => {
      u.chapters.forEach(c => {
        if (chap === 'all' || c.chapter_title === chap) {
          c.topics.forEach(t => filtered.push(t));
        }
      });
    });
    setAvailableTopics(filtered);
    if (filtered.length > 0) {
      setSelectedTopicId(filtered[0].id);
    } else {
      setSelectedTopicId('');
    }
  };

  const selectedTopic = availableTopics.find(t => t.id === selectedTopicId);

  // Subject question types
  const getAvailableQuestionTypes = (): string => {
    if (subject === 'ips') return 'Java Coding, Execution Tracing, Bug Fixes';
    if (subject === 'webdev') return 'JavaScript DOM & Asynchronous Programming';
    return 'Strict 4-Option Multiple Choice (MCQ)';
  };

  const handleCancelGeneration = async () => {
    const activeReqId = activeClientRequestIdRef.current;
    if (!activeReqId || isCancelling) return;

    setIsCancelling(true);
    setWarningBanner('Cancellation requested. In-flight operation is stopping cooperatively; already saved questions will be preserved...');

    try {
      await api.cancelGeneration(activeReqId);
    } catch (e) {
      console.warn('Backend cancel call failed:', e);
    }
  };

  const handleGenerate = async () => {
    if (isGenerating || isCancelling) return; // Prevent duplicate clicks

    if (!selectedTopicId) {
      setErrorBanner('Please select an approved academic topic first.');
      return;
    }

    if (!cloudConsent) {
      setErrorBanner('Cloud AI consent is required before generating questions with Google Gemini 3.8 Flash. Please click "Enable Cloud AI" above.');
      return;
    }

    setIsGenerating(true);
    setErrorBanner(null);
    setWarningBanner(null);
    setSuccessBanner(null);

    const controller = new AbortController();
    abortControllerRef.current = controller;

    const clientRequestId = `req_${Date.now()}_${Math.random().toString(36).substring(2, 9)}`;
    activeClientRequestIdRef.current = clientRequestId;

    // Idempotency: Retain same key for transport retry of the same logical request,
    // generate a new key for an intentionally new request.
    const currentFingerprint = `${subject}_${selectedTopicId}_${difficulty}_${numQuestions}_${customInstructions.trim()}_${selectedPdfId || ''}`;
    let idempotencyKey = lastIdempotencyKeyRef.current;
    if (!idempotencyKey || lastRequestFingerprintRef.current !== currentFingerprint) {
      idempotencyKey = `idemp_${subject}_${selectedTopicId}_${difficulty}_${numQuestions}_${Date.now()}_${Math.random().toString(36).substring(2, 7)}`;
      lastIdempotencyKeyRef.current = idempotencyKey;
      lastRequestFingerprintRef.current = currentFingerprint;
    }

    const payload: QuestionGenerationPayload = {
      subject_id: subject,
      document_id: selectedPdfId || undefined,
      topic_ids: [selectedTopicId],
      subtopic_ids: selectedSubtopicIds,
      difficulty,
      target_count: numQuestions,
      custom_instructions: customInstructions.trim() || undefined,
      provider_mode: 'cloud_ai',
      allow_general_knowledge: false,
      cloud_consent: true,
      client_request_id: clientRequestId,
      idempotency_key: idempotencyKey
    };

    try {
      const response = await api.generateQuestions(payload, controller.signal);

      // Merge newly generated questions into review list avoiding duplicate cards
      const newItems = response.questions || [];
      if (newItems.length > 0) {
        setGeneratedQuestions(prev => {
          const existingIds = new Set(prev.map(q => q.id));
          const uniqueNew = newItems.filter(q => !existingIds.has(q.id));
          return [...uniqueNew, ...prev];
        });
      }

      setGenerationMeta({
        batchId: response.batch_id,
        questionBankId: response.question_bank_id,
        providerUsed: response.provider_used,
        modelUsed: response.model_used,
        mode: response.generation_mode
      });

      const persisted = response.persisted_count ?? response.successful_count ?? newItems.length;
      const requested = response.requested_count ?? numQuestions;
      const remaining = response.remaining_count ?? Math.max(0, requested - persisted);

      if (response.cancelled || isCancelling) {
        if (persisted > 0) {
          setWarningBanner(
            `Generation cancelled. ${persisted} question${persisted === 1 ? '' : 's'} were already saved and remain available for review.`
          );
        } else {
          setErrorBanner('Generation cancelled. 0 questions were saved.');
        }
      } else if (response.status === 'failed' || persisted === 0) {
        const errorDetail = response.error_message ? `: ${response.error_message}` : '.';
        setErrorBanner(`Generation failed. 0 of ${requested} questions could be generated${errorDetail}`);
      } else if (response.is_partial || response.status === 'partial' || remaining > 0) {
        const errorDetail = response.error_message ? ` (${response.error_message})` : '';
        setWarningBanner(
          `${persisted} of ${requested} questions generated and saved. ${remaining} question${remaining === 1 ? '' : 's'} remain.${errorDetail}`
        );
      } else {
        setSuccessBanner(
          `${persisted} of ${requested} questions generated and saved for review.`
        );
      }
    } catch (err: any) {
      // On network failure or abort, hydrate whatever questions were already saved in SQLite
      try {
        const committed = await api.getPendingQuestions(subject);
        if (committed && committed.length > 0) {
          setGeneratedQuestions(prev => {
            const existingIds = new Set(prev.map(q => q.id));
            const uniqueNew = committed.filter(q => !existingIds.has(q.id));
            return [...uniqueNew, ...prev];
          });
        }
      } catch {}

      if (isCancelling || err.name === 'AbortError' || err.message?.includes('aborted') || err.message?.includes('cancelled')) {
        const savedCount = (await api.getPendingQuestions(subject).catch(() => [])).length;
        if (savedCount > 0) {
          setWarningBanner(
            `Generation cancelled. ${savedCount} question${savedCount === 1 ? '' : 's'} were already saved and remain available for review.`
          );
        } else {
          setErrorBanner('Generation cancelled. 0 questions were saved.');
        }
      } else {
        setErrorBanner(err.message || 'Question generation failed');
      }
    } finally {
      setIsGenerating(false);
      setIsCancelling(false);
      abortControllerRef.current = null;
      activeClientRequestIdRef.current = null;
    }
  };

  const handleReviewAction = async (questionId: string, action: 'accept' | 'reject' | 'edit') => {
    setReviewActionLoading(questionId);
    setErrorBanner(null);

    let payload: any = { action };
    if (action === 'edit') {
      payload.edited_problem_statement = editProblemStatement;
      payload.edited_starter_code = editStarterCode || undefined;
      payload.edited_explanation = editExplanation || undefined;
    }

    try {
      const res = await api.reviewQuestion(questionId, payload);
      // Update question status in local state
      setGeneratedQuestions(prev =>
        prev.map(q => (q.id === questionId ? { ...q, verification_status: res.verification_status as any } : q))
      );
      if (action === 'edit') setEditingQuestionId(null);
      setSuccessBanner(res.message);
    } catch (err: any) {
      setErrorBanner(err.message || `Failed to ${action} question`);
    } finally {
      setReviewActionLoading(null);
    }
  };

  const startEditQuestion = (q: GeneratedQuestionItemDTO) => {
    setEditingQuestionId(q.id);
    setEditProblemStatement(q.problem_statement);
    setEditStarterCode(q.starter_code || '');
    setEditExplanation(q.explanation || '');
  };

  return (
    <div
      style={{
        padding: '24px 32px',
        overflowY: 'auto',
        height: 'calc(100vh - var(--header-height))',
        backgroundColor: 'var(--bg-app)',
        maxWidth: '880px',
        margin: '0 auto'
      }}
    >
      {/* Header */}
      <div style={{ display: 'flex', alignItems: 'flex-start', justifyContent: 'space-between', marginBottom: '20px' }}>
        <div>
          <div style={{ display: 'flex', alignItems: 'center', gap: '8px' }}>
            <h1 style={{ fontSize: '20px', fontWeight: 700, color: 'var(--text-white)', letterSpacing: '-0.01em' }}>
              Academic Question Generation
            </h1>
            <Zap size={18} color="var(--accent-teal)" fill="var(--accent-teal)" />
          </div>
          <p style={{ fontSize: '12px', color: 'var(--text-muted)', marginTop: '2px' }}>
            Transform student-approved study materials into verifiable practice sets with zero external leaks.
          </p>
        </div>

        {/* Exclusive Gemini 3.8 Flash Badge */}
        <div
          style={{
            display: 'flex',
            alignItems: 'center',
            gap: '6px',
            backgroundColor: 'rgba(24, 182, 164, 0.08)',
            border: '1px solid rgba(24, 182, 164, 0.35)',
            borderRadius: 'var(--radius-full)',
            padding: '5px 12px',
            fontSize: '11px',
            color: 'var(--accent-teal)',
            fontWeight: 600
          }}
        >
          <span style={{ width: '6px', height: '6px', borderRadius: '50%', backgroundColor: 'var(--accent-teal)' }} />
          <span>AI MODEL: Google Gemini 3.8 Flash</span>
        </div>
      </div>

      {/* Alert Banners */}
      {errorBanner && (
        <div
          style={{
            display: 'flex',
            alignItems: 'flex-start',
            gap: '10px',
            backgroundColor: 'rgba(239, 68, 68, 0.1)',
            border: '1px solid rgba(239, 68, 68, 0.4)',
            borderRadius: 'var(--radius-md)',
            padding: '12px 16px',
            marginBottom: '16px',
            color: '#fca5a5',
            fontSize: '12px'
          }}
        >
          <AlertCircle size={16} style={{ flexShrink: 0, marginTop: '1px' }} />
          <div style={{ flex: 1 }}>{errorBanner}</div>
          <button onClick={() => setErrorBanner(null)} style={{ background: 'none', border: 'none', color: '#fca5a5', cursor: 'pointer' }}>
            &times;
          </button>
        </div>
      )}

      {warningBanner && (
        <div
          style={{
            display: 'flex',
            alignItems: 'flex-start',
            gap: '10px',
            backgroundColor: 'rgba(245, 158, 11, 0.1)',
            border: '1px solid rgba(245, 158, 11, 0.4)',
            borderRadius: 'var(--radius-md)',
            padding: '12px 16px',
            marginBottom: '16px',
            color: '#fcd34d',
            fontSize: '12px'
          }}
        >
          <AlertTriangle size={16} style={{ flexShrink: 0, marginTop: '1px', color: '#f59e0b' }} />
          <div style={{ flex: 1 }}>{warningBanner}</div>
          <button onClick={() => setWarningBanner(null)} style={{ background: 'none', border: 'none', color: '#fcd34d', cursor: 'pointer' }}>
            &times;
          </button>
        </div>
      )}

      {successBanner && (
        <div
          style={{
            display: 'flex',
            alignItems: 'center',
            gap: '10px',
            backgroundColor: 'rgba(16, 185, 129, 0.1)',
            border: '1px solid rgba(16, 185, 129, 0.4)',
            borderRadius: 'var(--radius-md)',
            padding: '12px 16px',
            marginBottom: '16px',
            color: '#6ee7b7',
            fontSize: '12px'
          }}
        >
          <CheckCircle2 size={16} style={{ flexShrink: 0 }} />
          <div style={{ flex: 1 }}>{successBanner}</div>
          <button onClick={() => setSuccessBanner(null)} style={{ background: 'none', border: 'none', color: '#6ee7b7', cursor: 'pointer' }}>
            &times;
          </button>
        </div>
      )}

      {/* Cloud AI Privacy & Consent Box */}
      <div
        className="surface-card"
        style={{
          padding: '14px 18px',
          marginBottom: '16px',
          border: cloudConsent ? '1px solid rgba(24, 182, 164, 0.4)' : '1px solid var(--border-app)',
          backgroundColor: cloudConsent ? 'rgba(24, 182, 164, 0.04)' : 'var(--bg-surface)',
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'space-between',
          gap: '16px'
        }}
      >
        <div style={{ display: 'flex', alignItems: 'flex-start', gap: '10px' }}>
          <ShieldCheck size={18} color={cloudConsent ? 'var(--accent-teal)' : 'var(--text-muted)'} style={{ marginTop: '2px', flexShrink: 0 }} />
          <div>
            <div style={{ fontSize: '12px', fontWeight: 700, color: 'var(--text-white)' }}>
              Cloud AI Privacy & Consent: {cloudConsent ? 'Enabled (Google Gemini 3.8 Flash)' : 'Disabled (Consent Required)'}
            </div>
            <p style={{ fontSize: '11px', color: 'var(--text-muted)', margin: '2px 0 0 0', lineHeight: 1.4 }}>
              When enabled, approved source material excerpts are transmitted over HTTPS to Google Gemini 3.8 Flash for synthesis. When disabled, cloud AI generation is strictly blocked until student consent is granted.
            </p>
          </div>
        </div>
        <button
          onClick={() => handleToggleConsent(!cloudConsent)}
          disabled={isUpdatingConsent}
          className="btn btn-outline btn-sm"
          style={{
            borderColor: cloudConsent ? 'var(--accent-teal)' : 'var(--border-app)',
            color: cloudConsent ? 'var(--accent-teal)' : 'var(--text-secondary)',
            fontSize: '11px',
            padding: '5px 12px',
            flexShrink: 0
          }}
        >
          {cloudConsent ? 'Disable Cloud AI' : 'Enable Cloud AI'}
        </button>
      </div>

      {/* Configuration Card: PDF-First Selection Flow */}
      <div
        className="surface-card"
        style={{
          padding: '22px 26px',
          display: 'flex',
          flexDirection: 'column',
          gap: '18px',
          marginBottom: '24px'
        }}
      >
        {/* Step 1: Subject & Source PDF Document */}
        <div style={{ display: 'grid', gridTemplateColumns: '1fr 2fr', gap: '16px' }}>
          <div>
            <label style={{ display: 'block', fontSize: '10.5px', fontWeight: 700, letterSpacing: '0.08em', color: 'var(--text-secondary)', textTransform: 'uppercase', marginBottom: '7px' }}>
              Subject
            </label>
            <select
              value={subject}
              onChange={(e) => setSubject(e.target.value as any)}
              style={{
                width: '100%',
                backgroundColor: 'var(--bg-surface-elevated)',
                color: 'var(--text-main)',
                border: '1px solid var(--border-app)',
                borderRadius: 'var(--radius-md)',
                padding: '9px 12px',
                fontSize: '12.5px',
                fontWeight: 600,
                outline: 'none',
                cursor: 'pointer'
              }}
            >
              <option value="ips">IPS — Java Programming</option>
              <option value="webdev">Web Development — JS</option>
              <option value="maths">Mathematics — Analysis</option>
            </select>
          </div>

          <div>
            <label style={{ display: 'block', fontSize: '10.5px', fontWeight: 700, letterSpacing: '0.08em', color: 'var(--text-secondary)', textTransform: 'uppercase', marginBottom: '7px' }}>
              1st Selector: Source Academic PDF Document
            </label>
            {materials.length === 0 ? (
              <div style={{ fontSize: '12px', color: 'var(--text-muted)', padding: '9px 0' }}>
                No PDF materials found for this subject. Using general curriculum topics.
              </div>
            ) : (
              <select
                value={selectedPdfId}
                onChange={(e) => handlePdfChange(e.target.value)}
                style={{
                  width: '100%',
                  backgroundColor: 'var(--bg-surface-elevated)',
                  color: 'var(--text-main)',
                  border: '1px solid var(--border-app)',
                  borderRadius: 'var(--radius-md)',
                  padding: '9px 12px',
                  fontSize: '12.5px',
                  fontWeight: 600,
                  outline: 'none',
                  cursor: 'pointer'
                }}
              >
                {materials.map(m => (
                  <option key={m.id} value={m.id}>
                    📄 {m.filename} ({m.page_count} pages)
                  </option>
                ))}
              </select>
            )}
          </div>
        </div>

        {/* Step 2 & 3: Chapter and Topic Selectors */}
        <div style={{ display: 'grid', gridTemplateColumns: '1fr 1.5fr', gap: '16px' }}>
          <div>
            <label style={{ display: 'block', fontSize: '10.5px', fontWeight: 700, letterSpacing: '0.08em', color: 'var(--text-secondary)', textTransform: 'uppercase', marginBottom: '7px' }}>
              2nd Selector: Chapter
            </label>
            <select
              value={selectedChapter}
              onChange={(e) => handleChapterChange(e.target.value)}
              disabled={availableChapters.length === 0}
              style={{
                width: '100%',
                backgroundColor: 'var(--bg-surface-elevated)',
                color: 'var(--text-main)',
                border: '1px solid var(--border-app)',
                borderRadius: 'var(--radius-md)',
                padding: '9px 12px',
                fontSize: '12px',
                fontWeight: 500,
                outline: 'none',
                cursor: availableChapters.length === 0 ? 'not-allowed' : 'pointer'
              }}
            >
              <option value="all">All Chapters in Selected PDF</option>
              {availableChapters.map(chap => (
                <option key={chap} value={chap}>
                  {chap}
                </option>
              ))}
            </select>
          </div>

          <div>
            <label style={{ display: 'block', fontSize: '10.5px', fontWeight: 700, letterSpacing: '0.08em', color: 'var(--text-secondary)', textTransform: 'uppercase', marginBottom: '7px' }}>
              3rd Selector: Topic
            </label>
            {isLoadingTopics ? (
              <div style={{ fontSize: '12px', color: 'var(--text-muted)', padding: '9px 0' }}>Loading document topics...</div>
            ) : availableTopics.length === 0 ? (
              <div style={{ fontSize: '12px', color: 'var(--text-muted)', padding: '9px 0' }}>
                No topics found in this chapter/document.
              </div>
            ) : (
              <select
                value={selectedTopicId}
                onChange={(e) => {
                  setSelectedTopicId(e.target.value);
                  setSelectedSubtopicIds([]);
                }}
                style={{
                  width: '100%',
                  backgroundColor: 'var(--bg-surface-elevated)',
                  color: 'var(--text-main)',
                  border: '1px solid var(--border-app)',
                  borderRadius: 'var(--radius-md)',
                  padding: '9px 12px',
                  fontSize: '12.5px',
                  fontWeight: 500,
                  outline: 'none',
                  cursor: 'pointer'
                }}
              >
                {availableTopics.map(t => (
                  <option key={t.id} value={t.id}>
                    {t.title} {t.chapter_title ? `(${t.chapter_title})` : ''}
                  </option>
                ))}
              </select>
            )}
          </div>
        </div>

        {/* Step 4: Optional Subtopics Focus */}
        {selectedTopic && selectedTopic.subtopics && selectedTopic.subtopics.length > 0 && (
          <div>
            <label style={{ display: 'block', fontSize: '10.5px', fontWeight: 700, letterSpacing: '0.08em', color: 'var(--text-secondary)', textTransform: 'uppercase', marginBottom: '6px' }}>
              4th Selector: Subtopic Focus (Optional)
            </label>
            <div style={{ display: 'flex', flexWrap: 'wrap', alignItems: 'center', gap: '6px' }}>
              {selectedTopic.subtopics.map((st: any) => {
                const isChecked = selectedSubtopicIds.includes(st.id);
                return (
                  <button
                    key={st.id}
                    type="button"
                    onClick={() => {
                      setSelectedSubtopicIds(prev =>
                        isChecked ? prev.filter(id => id !== st.id) : [...prev, st.id]
                      );
                    }}
                    style={{
                      padding: '4px 10px',
                      fontSize: '11px',
                      borderRadius: 'var(--radius-sm)',
                      border: '1px solid',
                      borderColor: isChecked ? 'var(--accent-teal)' : 'var(--border-app)',
                      backgroundColor: isChecked ? 'rgba(24, 182, 164, 0.15)' : 'var(--bg-surface-elevated)',
                      color: isChecked ? 'var(--accent-teal)' : 'var(--text-secondary)',
                      cursor: 'pointer'
                    }}
                  >
                    {isChecked ? '✓ ' : ''}{st.title}
                  </button>
                );
              })}
            </div>
          </div>
        )}

        {/* Custom Instructions Row */}
        <div>
          <label style={{ display: 'block', fontSize: '10.5px', fontWeight: 700, letterSpacing: '0.08em', color: 'var(--text-secondary)', textTransform: 'uppercase', marginBottom: '6px' }}>
            Custom Focus Instructions (Optional)
          </label>
          <input
            type="text"
            value={customInstructions}
            onChange={(e) => setCustomInstructions(e.target.value)}
            placeholder="e.g. Focus on edge cases, off-by-one errors, or asymptotic bounds"
            style={{
              width: '100%',
              backgroundColor: 'var(--bg-surface-elevated)',
              color: 'var(--text-main)',
              border: '1px solid var(--border-app)',
              borderRadius: 'var(--radius-md)',
              padding: '8px 12px',
              fontSize: '12px'
            }}
          />
        </div>

        {/* AI Engine & Curriculum Rule Row */}
        <div style={{ display: 'grid', gridTemplateColumns: '1.2fr 1fr', gap: '16px' }}>
          <div>
            <label style={{ display: 'block', fontSize: '10.5px', fontWeight: 700, letterSpacing: '0.08em', color: 'var(--text-secondary)', textTransform: 'uppercase', marginBottom: '7px' }}>
              Exclusive AI Provider
            </label>
            <div
              style={{
                padding: '9px 12px',
                backgroundColor: 'rgba(24, 182, 164, 0.05)',
                border: '1px solid rgba(24, 182, 164, 0.3)',
                borderRadius: 'var(--radius-md)',
                fontSize: '12px',
                color: 'var(--accent-teal)',
                display: 'flex',
                alignItems: 'center',
                gap: '8px',
                fontWeight: 600
              }}
            >
              <Sparkles size={14} />
              <span>Google Gemini 3.8 Flash (Exclusive Engine)</span>
            </div>
          </div>

          <div>
            <label style={{ display: 'block', fontSize: '10.5px', fontWeight: 700, letterSpacing: '0.08em', color: 'var(--text-secondary)', textTransform: 'uppercase', marginBottom: '7px' }}>
              Curriculum Rule Enforcement
            </label>
            <div
              style={{
                padding: '9px 12px',
                backgroundColor: 'var(--bg-surface-elevated)',
                border: '1px solid var(--border-app)',
                borderRadius: 'var(--radius-md)',
                fontSize: '11.5px',
                color: 'var(--text-muted)'
              }}
            >
              {getAvailableQuestionTypes()}
            </div>
          </div>
        </div>

        {/* Number of Questions & Difficulty */}
        <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: '16px', alignItems: 'center' }}>
          <div>
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '6px' }}>
              <label style={{ fontSize: '10.5px', fontWeight: 700, letterSpacing: '0.08em', color: 'var(--text-secondary)', textTransform: 'uppercase' }}>
                Question Count
              </label>
              <span style={{ fontSize: '12px', fontFamily: 'var(--font-mono)', fontWeight: 700, color: 'var(--accent-teal)' }}>
                {numQuestions} Questions
              </span>
            </div>
            <input
              type="range"
              min={1}
              max={10}
              value={numQuestions}
              onChange={(e) => setNumQuestions(Number(e.target.value))}
              style={{ width: '100%', accentColor: 'var(--accent-teal)', cursor: 'pointer' }}
            />
          </div>

          <div>
            <label style={{ display: 'block', fontSize: '10.5px', fontWeight: 700, letterSpacing: '0.08em', color: 'var(--text-secondary)', textTransform: 'uppercase', marginBottom: '6px' }}>
              Difficulty Level
            </label>
            <div style={{ display: 'grid', gridTemplateColumns: 'repeat(3, 1fr)', gap: '6px' }}>
              {(['beginner', 'intermediate', 'advanced'] as const).map(lvl => {
                const isSelected = difficulty === lvl;
                return (
                  <button
                    key={lvl}
                    type="button"
                    onClick={() => setDifficulty(lvl)}
                    style={{
                      padding: '7px 4px',
                      borderRadius: 'var(--radius-sm)',
                      border: '1px solid',
                      borderColor: isSelected ? 'var(--accent-teal)' : 'var(--border-app)',
                      backgroundColor: isSelected ? 'rgba(24, 182, 164, 0.15)' : 'var(--bg-surface-elevated)',
                      color: isSelected ? 'var(--accent-teal)' : 'var(--text-secondary)',
                      fontSize: '11.5px',
                      fontWeight: isSelected ? 700 : 500,
                      textTransform: 'capitalize',
                      cursor: 'pointer'
                    }}
                  >
                    {lvl}
                  </button>
                );
              })}
            </div>
          </div>
        </div>

        {/* Submit / Cancel Actions */}
        <div style={{ display: 'flex', gap: '10px', marginTop: '6px' }}>
          <button
            onClick={handleGenerate}
            disabled={isGenerating || isCancelling || !selectedTopicId}
            className="btn btn-primary"
            style={{
              flex: 1,
              padding: '12px',
              fontSize: '13px',
              fontWeight: 700,
              letterSpacing: '0.04em',
              display: 'flex',
              alignItems: 'center',
              justifyContent: 'center',
              gap: '8px',
              cursor: isGenerating || isCancelling || !selectedTopicId ? 'not-allowed' : 'pointer',
              opacity: isGenerating || isCancelling || !selectedTopicId ? 0.6 : 1
            }}
          >
            {isGenerating ? (
              <>
                <RefreshCw size={16} className="animate-spin" />
                <span>{isCancelling ? 'Cancelling Generation...' : `Generating Grounded Questions... (${elapsedSeconds}s)`}</span>
              </>
            ) : (
              <>
                <Sparkles size={16} />
                <span>Generate Practice Questions</span>
              </>
            )}
          </button>
          {isGenerating && (
            <button
              type="button"
              onClick={handleCancelGeneration}
              disabled={isCancelling}
              className="btn"
              style={{
                padding: '12px 18px',
                fontSize: '13px',
                fontWeight: 600,
                backgroundColor: 'rgba(239, 68, 68, 0.15)',
                color: '#f87171',
                border: '1px solid rgba(239, 68, 68, 0.4)',
                borderRadius: 'var(--radius-md)',
                cursor: isCancelling ? 'not-allowed' : 'pointer',
                opacity: isCancelling ? 0.6 : 1,
                display: 'flex',
                alignItems: 'center',
                gap: '6px'
              }}
            >
              <XCircle size={15} />
              <span>{isCancelling ? 'Cancelling...' : 'Cancel'}</span>
            </button>
          )}
        </div>
      </div>

      {/* Generated Questions Review Section */}
      {generatedQuestions.length > 0 && (
        <div style={{ display: 'flex', flexDirection: 'column', gap: '18px' }}>
          <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between' }}>
            <h2 style={{ fontSize: '16px', fontWeight: 700, color: 'var(--text-white)' }}>
              Generated Questions for Review ({generatedQuestions.length})
              {isHydratingPending && (
                <span style={{ fontSize: '11.5px', fontWeight: 400, color: 'var(--text-muted)', marginLeft: '10px' }}>
                  (Syncing saved questions...)
                </span>
              )}
            </h2>
            {generationMeta && (
              <span style={{ fontSize: '11.5px', color: 'var(--text-muted)' }}>
                Bank ID: <code style={{ color: 'var(--accent-teal)' }}>{generationMeta.questionBankId}</code>
              </span>
            )}
          </div>

          {generatedQuestions.map((q, idx) => {
            const isEditing = editingQuestionId === q.id;
            const isVerified = q.verification_status === 'verified';
            const isFlagged = q.verification_status === 'flagged';
            const isPending = q.verification_status === 'pending_review';

            return (
              <div
                key={q.id}
                className="surface-card"
                style={{
                  padding: '20px',
                  border: isVerified
                    ? '1px solid rgba(16, 185, 129, 0.4)'
                    : isFlagged
                    ? '1px solid rgba(239, 68, 68, 0.4)'
                    : '1px solid var(--border-app)',
                  display: 'flex',
                  flexDirection: 'column',
                  gap: '14px'
                }}
              >
                {/* Question Header & Badges */}
                <div style={{ display: 'flex', alignItems: 'flex-start', justifyContent: 'space-between', gap: '12px' }}>
                  <div>
                    <div style={{ display: 'flex', alignItems: 'center', gap: '8px', marginBottom: '4px' }}>
                      <span
                        style={{
                          fontSize: '10px',
                          fontWeight: 700,
                          textTransform: 'uppercase',
                          padding: '2px 8px',
                          borderRadius: 'var(--radius-sm)',
                          backgroundColor:
                            q.question_origin === 'cloud_ai'
                              ? 'rgba(24, 182, 164, 0.15)'
                              : q.question_origin === 'local_ai'
                              ? 'rgba(168, 85, 247, 0.15)'
                              : 'rgba(245, 158, 11, 0.15)',
                          color:
                            q.question_origin === 'cloud_ai'
                              ? 'var(--accent-teal)'
                              : q.question_origin === 'local_ai'
                              ? '#c084fc'
                              : '#fbbf24',
                          border: '1px solid var(--border-app)'
                        }}
                      >
                        {q.question_origin}
                      </span>
                      <span
                        style={{
                          fontSize: '10px',
                          fontWeight: 600,
                          textTransform: 'uppercase',
                          padding: '2px 6px',
                          borderRadius: 'var(--radius-sm)',
                          backgroundColor: 'var(--bg-surface-elevated)',
                          color: 'var(--text-muted)'
                        }}
                      >
                        {q.type} • {q.difficulty}
                      </span>
                      {q.grounding_provenance?.source_filename && (
                        <span
                          style={{
                            fontSize: '10px',
                            color: 'var(--text-secondary)',
                            display: 'flex',
                            alignItems: 'center',
                            gap: '4px'
                          }}
                        >
                          <FileText size={11} />
                          <span>{q.grounding_provenance.source_filename} (p. {q.grounding_provenance.source_pages?.[0] || 1})</span>
                        </span>
                      )}
                      {q.grounding_provenance?.structural_validity && (
                        <span
                          style={{
                            fontSize: '10px',
                            fontWeight: 600,
                            padding: '2px 6px',
                            borderRadius: 'var(--radius-sm)',
                            backgroundColor: 'rgba(16, 185, 129, 0.1)',
                            color: '#34d399',
                            border: '1px solid rgba(16, 185, 129, 0.3)'
                          }}
                        >
                          Syntax: Valid ({q.subject_id === 'ips' ? 'javac' : q.subject_id === 'webdev' ? 'node --check' : '4-Option MCQ'})
                        </span>
                      )}
                      {q.grounding_provenance?.semantic_correctness_status && (
                        <span
                          style={{
                            fontSize: '10px',
                            fontWeight: 600,
                            padding: '2px 6px',
                            borderRadius: 'var(--radius-sm)',
                            backgroundColor:
                              q.grounding_provenance.semantic_correctness_status === 'verified'
                                ? 'rgba(59, 130, 246, 0.1)'
                                : 'rgba(245, 158, 11, 0.1)',
                            color:
                              q.grounding_provenance.semantic_correctness_status === 'verified'
                                ? '#60a5fa'
                                : '#fbbf24',
                            border: '1px solid var(--border-app)'
                          }}
                        >
                          Semantics: {q.grounding_provenance.semantic_correctness_status}
                        </span>
                      )}
                    </div>
                    <h3 style={{ fontSize: '14.5px', fontWeight: 600, color: 'var(--text-white)' }}>
                      Q{idx + 1}. {q.title}
                    </h3>
                  </div>

                  {/* Verification Status Badge */}
                  <div style={{ display: 'flex', alignItems: 'center', gap: '6px' }}>
                    {isVerified && (
                      <span
                        style={{
                          fontSize: '11px',
                          fontWeight: 700,
                          color: '#10b981',
                          backgroundColor: 'rgba(16, 185, 129, 0.1)',
                          padding: '3px 8px',
                          borderRadius: 'var(--radius-sm)',
                          display: 'flex',
                          alignItems: 'center',
                          gap: '4px'
                        }}
                      >
                        <Check size={12} /> Approved
                      </span>
                    )}
                    {isFlagged && (
                      <span
                        style={{
                          fontSize: '11px',
                          fontWeight: 700,
                          color: '#ef4444',
                          backgroundColor: 'rgba(239, 68, 68, 0.1)',
                          padding: '3px 8px',
                          borderRadius: 'var(--radius-sm)'
                        }}
                      >
                        Rejected
                      </span>
                    )}
                    {isPending && (
                      <span
                        style={{
                          fontSize: '11px',
                          fontWeight: 600,
                          color: '#f59e0b',
                          backgroundColor: 'rgba(245, 158, 11, 0.1)',
                          padding: '3px 8px',
                          borderRadius: 'var(--radius-sm)'
                        }}
                      >
                        Pending Review
                      </span>
                    )}
                  </div>
                </div>

                {/* Problem Statement (Display or Edit) */}
                {isEditing ? (
                  <div style={{ display: 'flex', flexDirection: 'column', gap: '8px' }}>
                    <label style={{ fontSize: '11px', color: 'var(--text-secondary)' }}>Problem Statement:</label>
                    <textarea
                      value={editProblemStatement}
                      onChange={(e) => setEditProblemStatement(e.target.value)}
                      rows={4}
                      style={{
                        backgroundColor: 'var(--bg-surface-elevated)',
                        color: 'var(--text-main)',
                        border: '1px solid var(--border-app)',
                        borderRadius: 'var(--radius-sm)',
                        padding: '8px 10px',
                        fontSize: '12px',
                        fontFamily: 'inherit'
                      }}
                    />
                    {q.starter_code !== null && (
                      <>
                        <label style={{ fontSize: '11px', color: 'var(--text-secondary)' }}>Starter Code:</label>
                        <textarea
                          value={editStarterCode}
                          onChange={(e) => setEditStarterCode(e.target.value)}
                          rows={6}
                          style={{
                            backgroundColor: 'var(--bg-surface-elevated)',
                            color: 'var(--text-main)',
                            border: '1px solid var(--border-app)',
                            borderRadius: 'var(--radius-sm)',
                            padding: '8px 10px',
                            fontSize: '12px',
                            fontFamily: 'var(--font-mono)'
                          }}
                        />
                      </>
                    )}
                    <label style={{ fontSize: '11px', color: 'var(--text-secondary)' }}>Explanation:</label>
                    <textarea
                      value={editExplanation}
                      onChange={(e) => setEditExplanation(e.target.value)}
                      rows={2}
                      style={{
                        backgroundColor: 'var(--bg-surface-elevated)',
                        color: 'var(--text-main)',
                        border: '1px solid var(--border-app)',
                        borderRadius: 'var(--radius-sm)',
                        padding: '8px 10px',
                        fontSize: '12px',
                        fontFamily: 'inherit'
                      }}
                    />
                    <div style={{ display: 'flex', gap: '8px', marginTop: '6px' }}>
                      <button
                        onClick={() => handleReviewAction(q.id, 'edit')}
                        disabled={reviewActionLoading === q.id}
                        className="btn btn-primary btn-sm"
                      >
                        Save & Approve
                      </button>
                      <button
                        onClick={() => setEditingQuestionId(null)}
                        className="btn btn-outline btn-sm"
                      >
                        Cancel
                      </button>
                    </div>
                  </div>
                ) : (
                  <>
                    <p style={{ fontSize: '12.5px', color: 'var(--text-main)', lineHeight: 1.5, whiteSpace: 'pre-wrap' }}>
                      {q.problem_statement}
                    </p>

                    {/* Starter Code Block (Java / JavaScript) */}
                    {q.starter_code && (
                      <div
                        style={{
                          backgroundColor: '#0d1117',
                          border: '1px solid var(--border-app)',
                          borderRadius: 'var(--radius-md)',
                          padding: '12px',
                          overflowX: 'auto'
                        }}
                      >
                        <div style={{ fontSize: '10.5px', color: 'var(--text-muted)', marginBottom: '6px' }}>
                          Starter Code ({q.subject_id === 'ips' ? 'Java' : 'JavaScript'}):
                        </div>
                        <pre style={{ margin: 0, fontSize: '12px', fontFamily: 'var(--font-mono)', color: '#e6edf3' }}>
                          <code>{q.starter_code}</code>
                        </pre>
                      </div>
                    )}

                    {/* MCQ Options Block (Mathematics) */}
                    {q.type === 'mcq' && q.mcq_options && q.mcq_options.length > 0 && (
                      <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: '8px' }}>
                        {q.mcq_options.map(opt => (
                          <div
                            key={opt.id}
                            style={{
                              padding: '8px 12px',
                              backgroundColor: opt.id === q.correct_option_id ? 'rgba(16, 185, 129, 0.1)' : 'var(--bg-surface-elevated)',
                              border: opt.id === q.correct_option_id ? '1px solid rgba(16, 185, 129, 0.4)' : '1px solid var(--border-app)',
                              borderRadius: 'var(--radius-sm)',
                              fontSize: '12px',
                              color: opt.id === q.correct_option_id ? '#34d399' : 'var(--text-main)'
                            }}
                          >
                            <strong>{opt.id}.</strong> {opt.text}
                          </div>
                        ))}
                      </div>
                    )}

                    {/* Explanation */}
                    {q.explanation && (
                      <div style={{ fontSize: '11.5px', color: 'var(--text-muted)', backgroundColor: 'var(--bg-surface-elevated)', padding: '8px 12px', borderRadius: 'var(--radius-sm)' }}>
                        <strong>Explanation:</strong> {q.explanation}
                      </div>
                    )}

                    {/* Student Review Action Buttons */}
                    <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'flex-end', gap: '8px', marginTop: '4px' }}>
                      <button
                        onClick={() => startEditQuestion(q)}
                        disabled={reviewActionLoading === q.id}
                        className="btn btn-outline btn-sm"
                        style={{ display: 'flex', alignItems: 'center', gap: '5px', fontSize: '11.5px' }}
                      >
                        <Edit3 size={13} />
                        <span>Edit</span>
                      </button>

                      <button
                        onClick={() => handleReviewAction(q.id, 'reject')}
                        disabled={reviewActionLoading === q.id || isFlagged}
                        className="btn btn-outline btn-sm"
                        style={{
                          display: 'flex',
                          alignItems: 'center',
                          gap: '5px',
                          fontSize: '11.5px',
                          borderColor: isFlagged ? 'rgba(239, 68, 68, 0.4)' : undefined,
                          color: isFlagged ? '#f87171' : undefined
                        }}
                      >
                        <XCircle size={13} />
                        <span>Reject</span>
                      </button>

                      <button
                        onClick={() => handleReviewAction(q.id, 'accept')}
                        disabled={reviewActionLoading === q.id || isVerified}
                        className="btn btn-primary btn-sm"
                        style={{
                          display: 'flex',
                          alignItems: 'center',
                          gap: '5px',
                          fontSize: '11.5px',
                          backgroundColor: isVerified ? '#10b981' : undefined
                        }}
                      >
                        <Check size={13} />
                        <span>{isVerified ? 'Approved' : 'Accept & Approve'}</span>
                      </button>
                    </div>
                  </>
                )}
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
};
