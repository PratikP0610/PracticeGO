import React, { useEffect, useState } from 'react';
import { Search, Filter, Code, Globe, Sigma, Check, XCircle, Edit3, ChevronDown, ChevronUp } from 'lucide-react';
import { INITIAL_QUESTION_BANKS } from '../data/seedData';
import { SubjectId, QuestionBankItem } from '../types';
import { api, BackendQuestionBank, GeneratedQuestionItemDTO } from '../services/api';

export const QuestionBankPage: React.FC = () => {
  const [activeFilter, setActiveFilter] = useState<'all' | SubjectId | 'pending'>('all');
  const [searchQuery, setSearchQuery] = useState('');
  const [banks, setBanks] = useState<QuestionBankItem[]>(INITIAL_QUESTION_BANKS);
  const [expandedBankId, setExpandedBankId] = useState<string | null>(null);
  const [bankQuestions, setBankQuestions] = useState<GeneratedQuestionItemDTO[]>([]);
  const [isLoadingQuestions, setIsLoadingQuestions] = useState(false);
  const [pendingQuestions, setPendingQuestions] = useState<GeneratedQuestionItemDTO[]>([]);
  const [isLoadingPending, setIsLoadingPending] = useState(false);

  // Review & Inline Edit State
  const [reviewActionLoading, setReviewActionLoading] = useState<string | null>(null);
  const [editingQuestionId, setEditingQuestionId] = useState<string | null>(null);
  const [editProblemStatement, setEditProblemStatement] = useState<string>('');
  const [editStarterCode, setEditStarterCode] = useState<string>('');
  const [editExplanation, setEditExplanation] = useState<string>('');
  const [statusBanner, setStatusBanner] = useState<{ type: 'success' | 'error'; message: string } | null>(null);

  // Load question banks from backend
  useEffect(() => {
    let mounted = true;

    async function loadBanks() {
      try {
        const data: BackendQuestionBank[] | null = await api.getQuestionBanks(
          activeFilter !== 'all' && activeFilter !== 'pending' ? activeFilter : undefined
        );
        if (!mounted || !data || data.length === 0) return;

        const mapped: QuestionBankItem[] = data.map((b) => {
          let subId: SubjectId = 'ips';
          if (b.subject_id === 'webdev') subId = 'webdev';
          else if (b.subject_id === 'maths') subId = 'maths';

          return {
            id: b.id,
            subjectId: subId,
            title: b.title,
            topic: b.topic_id || 'General',
            questionCount: b.question_count || 0,
            difficulty: b.difficulty || 'intermediate',
            provenance: b.provenance === 'ai_generated' ? 'ai_generated' : 'classic',
            completionPercent: b.completion_percent || 0,
            createdAt: b.created_at || new Date().toISOString()
          };
        });

        // Merge backend banks with initial seed banks for full catalog view
        const combined = [...mapped];
        for (const initBank of INITIAL_QUESTION_BANKS) {
          if (!combined.some((c) => c.id === initBank.id)) {
            combined.push(initBank);
          }
        }
        setBanks(combined);
      } catch (err) {
        console.warn('Failed to fetch question banks, using local seed:', err);
      }
    }

    loadBanks();
    return () => {
      mounted = false;
    };
  }, [activeFilter]);

  // Load pending questions count and list
  useEffect(() => {
    let mounted = true;

    async function loadPending() {
      setIsLoadingPending(true);
      try {
        const pending = await api.getPendingQuestions();
        if (!mounted) return;
        setPendingQuestions(pending || []);
      } catch (e) {
        console.warn('Failed to fetch pending questions in bank view:', e);
      } finally {
        if (mounted) setIsLoadingPending(false);
      }
    }

    loadPending();
    return () => {
      mounted = false;
    };
  }, []);

  // When expanding a bank card, fetch questions inside that bank
  const handleToggleBank = async (bankId: string) => {
    if (expandedBankId === bankId) {
      setExpandedBankId(null);
      setBankQuestions([]);
      return;
    }

    setExpandedBankId(bankId);
    setIsLoadingQuestions(true);
    setStatusBanner(null);
    try {
      const questions = await api.getQuestions({ question_bank_id: bankId, limit: 100 });
      setBankQuestions(
        (questions || []).map((q: any) => ({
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
          hints: q.hints || [],
          explanation: q.explanation,
          correct_option_id: q.correct_option_id,
          mcq_options: q.mcq_options || [],
          examples: q.examples || [],
          constraints: q.constraints || [],
          grounding_provenance: typeof q.provenance_note === 'string' ? JSON.parse(q.provenance_note || '{}') : (q.provenance_note || {}),
          provenance: q.provenance || 'ai_generated',
          question_origin: 'cloud_ai',
          verification_status: q.verification_status || 'verified',
          created_at: q.created_at
        }))
      );
    } catch (e: any) {
      console.warn('Failed to load bank questions:', e);
      setBankQuestions([]);
    } finally {
      setIsLoadingQuestions(false);
    }
  };

  // Review actions (Accept, Reject, Edit)
  const handleReviewAction = async (questionId: string, action: 'accept' | 'reject' | 'edit') => {
    setReviewActionLoading(questionId);
    setStatusBanner(null);

    let payload: any = { action };
    if (action === 'edit') {
      payload.edited_problem_statement = editProblemStatement;
      payload.edited_starter_code = editStarterCode || undefined;
      payload.edited_explanation = editExplanation || undefined;
    }

    try {
      const res = await api.reviewQuestion(questionId, payload);

      // Update in bankQuestions
      setBankQuestions(prev =>
        prev.map(q => (q.id === questionId ? { ...q, verification_status: res.verification_status as any, problem_statement: action === 'edit' ? editProblemStatement : q.problem_statement } : q))
      );

      // Update in pendingQuestions
      setPendingQuestions(prev =>
        prev.map(q => (q.id === questionId ? { ...q, verification_status: res.verification_status as any, problem_statement: action === 'edit' ? editProblemStatement : q.problem_statement } : q))
      );

      if (action === 'edit') setEditingQuestionId(null);
      setStatusBanner({ type: 'success', message: res.message || `Question updated to ${res.verification_status}.` });
    } catch (err: any) {
      setStatusBanner({ type: 'error', message: err.message || `Failed to ${action} question` });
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

  const filteredBanks = banks.filter((b) => {
    if (activeFilter !== 'all' && activeFilter !== 'pending' && b.subjectId !== activeFilter) return false;
    if (
      searchQuery &&
      !b.title.toLowerCase().includes(searchQuery.toLowerCase()) &&
      !b.topic.toLowerCase().includes(searchQuery.toLowerCase())
    ) {
      return false;
    }
    return true;
  });

  const renderQuestionCard = (q: GeneratedQuestionItemDTO, idx: number) => {
    const isEditing = editingQuestionId === q.id;
    const isVerified = q.verification_status === 'verified';
    const isFlagged = q.verification_status === 'flagged';
    const isPending = q.verification_status === 'pending_review';

    return (
      <div
        key={q.id}
        style={{
          padding: '16px',
          borderRadius: 'var(--radius-md)',
          backgroundColor: 'var(--bg-surface)',
          border: isVerified
            ? '1px solid rgba(16, 185, 129, 0.4)'
            : isFlagged
            ? '1px solid rgba(239, 68, 68, 0.4)'
            : '1px solid var(--border-app)',
          display: 'flex',
          flexDirection: 'column',
          gap: '12px'
        }}
      >
        <div style={{ display: 'flex', alignItems: 'flex-start', justifyContent: 'space-between', gap: '10px' }}>
          <div>
            <div style={{ display: 'flex', alignItems: 'center', gap: '6px', marginBottom: '4px' }}>
              <span
                style={{
                  fontSize: '9.5px',
                  fontWeight: 700,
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
                <span style={{ fontSize: '10px', color: 'var(--text-secondary)' }}>
                  📄 {q.grounding_provenance.source_filename}
                </span>
              )}
            </div>
            <h4 style={{ fontSize: '13.5px', fontWeight: 600, color: 'var(--text-white)' }}>
              Q{idx + 1}. {q.title}
            </h4>
          </div>

          <div>
            {isVerified && (
              <span style={{ fontSize: '10.5px', fontWeight: 700, color: '#10b981', backgroundColor: 'rgba(16, 185, 129, 0.1)', padding: '3px 8px', borderRadius: 'var(--radius-sm)', display: 'flex', alignItems: 'center', gap: '3px' }}>
                <Check size={11} /> Approved
              </span>
            )}
            {isFlagged && (
              <span style={{ fontSize: '10.5px', fontWeight: 700, color: '#ef4444', backgroundColor: 'rgba(239, 68, 68, 0.1)', padding: '3px 8px', borderRadius: 'var(--radius-sm)' }}>
                Rejected
              </span>
            )}
            {isPending && (
              <span style={{ fontSize: '10.5px', fontWeight: 600, color: '#f59e0b', backgroundColor: 'rgba(245, 158, 11, 0.1)', padding: '3px 8px', borderRadius: 'var(--radius-sm)' }}>
                Pending Review
              </span>
            )}
          </div>
        </div>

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
            {q.starter_code && (
              <>
                <label style={{ fontSize: '11px', color: 'var(--text-secondary)' }}>Starter Code:</label>
                <textarea
                  value={editStarterCode}
                  onChange={(e) => setEditStarterCode(e.target.value)}
                  rows={5}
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
            <div style={{ display: 'flex', gap: '8px', marginTop: '4px' }}>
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
            <p style={{ fontSize: '12px', color: 'var(--text-main)', lineHeight: 1.5, whiteSpace: 'pre-wrap' }}>
              {q.problem_statement}
            </p>

            {q.starter_code && (
              <div style={{ backgroundColor: '#0d1117', border: '1px solid var(--border-app)', borderRadius: 'var(--radius-sm)', padding: '10px', overflowX: 'auto' }}>
                <pre style={{ margin: 0, fontSize: '11.5px', fontFamily: 'var(--font-mono)', color: '#e6edf3' }}>
                  <code>{q.starter_code}</code>
                </pre>
              </div>
            )}

            {q.type === 'mcq' && q.mcq_options && q.mcq_options.length > 0 && (
              <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: '6px' }}>
                {q.mcq_options.map(opt => (
                  <div
                    key={opt.id}
                    style={{
                      padding: '6px 10px',
                      backgroundColor: opt.id === q.correct_option_id ? 'rgba(16, 185, 129, 0.1)' : 'var(--bg-surface-elevated)',
                      border: opt.id === q.correct_option_id ? '1px solid rgba(16, 185, 129, 0.4)' : '1px solid var(--border-app)',
                      borderRadius: 'var(--radius-sm)',
                      fontSize: '11.5px',
                      color: opt.id === q.correct_option_id ? '#34d399' : 'var(--text-main)'
                    }}
                  >
                    <strong>{opt.id}.</strong> {opt.text}
                  </div>
                ))}
              </div>
            )}

            {/* Review Action Buttons */}
            <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'flex-end', gap: '6px', marginTop: '4px' }}>
              <button
                onClick={() => startEditQuestion(q)}
                disabled={reviewActionLoading === q.id}
                className="btn btn-outline btn-sm"
                style={{ fontSize: '11px', display: 'flex', alignItems: 'center', gap: '4px' }}
              >
                <Edit3 size={12} />
                <span>Edit</span>
              </button>
              <button
                onClick={() => handleReviewAction(q.id, 'reject')}
                disabled={reviewActionLoading === q.id || isFlagged}
                className="btn btn-outline btn-sm"
                style={{ fontSize: '11px', display: 'flex', alignItems: 'center', gap: '4px', color: isFlagged ? '#f87171' : undefined }}
              >
                <XCircle size={12} />
                <span>Reject</span>
              </button>
              <button
                onClick={() => handleReviewAction(q.id, 'accept')}
                disabled={reviewActionLoading === q.id || isVerified}
                className="btn btn-primary btn-sm"
                style={{ fontSize: '11px', display: 'flex', alignItems: 'center', gap: '4px', backgroundColor: isVerified ? '#10b981' : undefined }}
              >
                <Check size={12} />
                <span>{isVerified ? 'Approved' : 'Accept & Approve'}</span>
              </button>
            </div>
          </>
        )}
      </div>
    );
  };

  return (
    <div style={{ padding: '20px 24px', overflowY: 'auto', height: 'calc(100vh - var(--header-height))', backgroundColor: 'var(--bg-app)' }}>
      {/* Title & Subtitle */}
      <div style={{ marginBottom: '20px' }}>
        <h1 style={{ fontSize: '18px', fontWeight: 700, color: 'var(--text-white)', letterSpacing: '-0.01em' }}>
          Question Bank
        </h1>
        <p style={{ fontSize: '12px', color: 'var(--text-muted)', marginTop: '2px' }}>
          Your saved and AI-generated question collections
        </p>
      </div>

      {statusBanner && (
        <div
          style={{
            padding: '10px 14px',
            borderRadius: 'var(--radius-md)',
            backgroundColor: statusBanner.type === 'success' ? 'rgba(16, 185, 129, 0.15)' : 'rgba(239, 68, 68, 0.15)',
            border: statusBanner.type === 'success' ? '1px solid rgba(16, 185, 129, 0.4)' : '1px solid rgba(239, 68, 68, 0.4)',
            color: statusBanner.type === 'success' ? '#34d399' : '#f87171',
            fontSize: '12px',
            marginBottom: '16px'
          }}
        >
          {statusBanner.message}
        </div>
      )}

      {/* Filter and Search Bar */}
      <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: '14px', marginBottom: '18px' }}>
        {/* Subject Filter Pills */}
        <div style={{ display: 'flex', gap: '6px' }}>
          {(['all', 'ips', 'webdev', 'maths', 'pending'] as const).map((sub) => {
            const isActive = activeFilter === sub;
            const labels: Record<string, string> = {
              all: 'All',
              ips: 'IPS — Java',
              webdev: 'Web Dev',
              maths: 'Mathematics',
              pending: `Pending Review${pendingQuestions.length > 0 ? ` (${pendingQuestions.length})` : ''}`
            };
            return (
              <button
                key={sub}
                onClick={() => {
                  setActiveFilter(sub);
                  setExpandedBankId(null);
                }}
                style={{
                  padding: '5px 14px',
                  borderRadius: 'var(--radius-full)',
                  fontSize: '11.5px',
                  fontWeight: isActive ? 700 : 500,
                  cursor: 'pointer',
                  border: isActive ? '1px solid var(--accent-teal)' : '1px solid var(--border-app)',
                  backgroundColor: isActive ? 'var(--accent-teal)' : 'var(--bg-surface-elevated)',
                  color: isActive ? '#061617' : 'var(--text-secondary)',
                  transition: 'all var(--transition-fast)'
                }}
              >
                {labels[sub]}
              </button>
            );
          })}
        </div>

        {/* Search Input */}
        <div style={{ display: 'flex', alignItems: 'center', gap: '8px' }}>
          <div
            style={{
              display: 'flex',
              alignItems: 'center',
              gap: '8px',
              padding: '6px 12px',
              borderRadius: 'var(--radius-md)',
              backgroundColor: 'var(--bg-surface-elevated)',
              border: '1px solid var(--border-app)',
              width: '280px'
            }}
          >
            <Search size={14} color="var(--text-dim)" />
            <input
              type="text"
              placeholder="Search questions, sets or topics..."
              value={searchQuery}
              onChange={(e) => setSearchQuery(e.target.value)}
              style={{
                background: 'transparent',
                border: 'none',
                outline: 'none',
                color: 'var(--text-main)',
                fontSize: '12px',
                width: '100%',
                fontFamily: 'var(--font-sans)'
              }}
            />
          </div>

          <button className="btn-icon" title="Filter options" style={{ width: '30px', height: '30px', backgroundColor: 'var(--bg-surface-elevated)' }}>
            <Filter size={14} />
          </button>
        </div>
      </div>

      {/* Main Content Area */}
      {activeFilter === 'pending' ? (
        <div style={{ display: 'flex', flexDirection: 'column', gap: '12px' }}>
          {isLoadingPending ? (
            <div style={{ fontSize: '12.5px', color: 'var(--text-muted)', padding: '20px 0' }}>
              Loading pending questions...
            </div>
          ) : pendingQuestions.length === 0 ? (
            <div className="surface-card" style={{ padding: '30px', textAlign: 'center', color: 'var(--text-muted)', fontSize: '13px' }}>
              No pending questions awaiting review. All generated questions have been approved or rejected.
            </div>
          ) : (
            pendingQuestions.map((q, idx) => renderQuestionCard(q, idx))
          )}
        </div>
      ) : (
        /* Bank Cards List */
        <div style={{ display: 'flex', flexDirection: 'column', gap: '10px' }}>
          {filteredBanks.map((bank) => {
            const isExpanded = expandedBankId === bank.id;
            const getIcon = () => {
              if (bank.subjectId === 'ips') return <Code size={17} color="var(--accent-ips)" />;
              if (bank.subjectId === 'webdev') return <Globe size={17} color="var(--accent-web)" />;
              return <Sigma size={17} color="var(--accent-maths)" />;
            };

            return (
              <div key={bank.id} style={{ display: 'flex', flexDirection: 'column', gap: '8px' }}>
                <div
                  className="surface-card"
                  onClick={() => handleToggleBank(bank.id)}
                  style={{
                    padding: '14px 18px',
                    display: 'flex',
                    alignItems: 'center',
                    justifyContent: 'space-between',
                    cursor: 'pointer',
                    borderColor: isExpanded ? 'var(--accent-teal)' : undefined
                  }}
                >
                  <div style={{ display: 'flex', alignItems: 'center', gap: '14px' }}>
                    <div
                      style={{
                        width: '34px',
                        height: '34px',
                        borderRadius: 'var(--radius-sm)',
                        backgroundColor: 'var(--bg-surface-elevated)',
                        border: '1px solid var(--border-app)',
                        display: 'flex',
                        alignItems: 'center',
                        justifyContent: 'center',
                        flexShrink: 0
                      }}
                    >
                      {getIcon()}
                    </div>

                    <div>
                      <div style={{ fontSize: '13.5px', fontWeight: 600, color: 'var(--text-main)' }}>
                        {bank.title}
                      </div>
                      <div style={{ fontSize: '11px', color: 'var(--text-secondary)', marginTop: '2px' }}>
                        {bank.questionCount} Questions &bull; <span style={{ textTransform: 'capitalize' }}>{bank.difficulty}</span>
                      </div>
                    </div>
                  </div>

                  <div style={{ display: 'flex', alignItems: 'center', gap: '12px' }}>
                    {bank.provenance === 'ai_generated' && (
                      <span className="badge badge-teal" style={{ fontSize: '10px', textTransform: 'uppercase' }}>
                        AI Generated
                      </span>
                    )}
                    <button className="btn-icon" style={{ width: '28px', height: '28px' }}>
                      {isExpanded ? <ChevronUp size={14} color="var(--accent-teal)" /> : <ChevronDown size={14} color="var(--text-dim)" />}
                    </button>
                  </div>
                </div>

                {/* Expanded Bank Questions Section */}
                {isExpanded && (
                  <div
                    style={{
                      padding: '16px',
                      backgroundColor: 'var(--bg-surface-elevated)',
                      borderRadius: 'var(--radius-md)',
                      border: '1px solid var(--border-app)',
                      display: 'flex',
                      flexDirection: 'column',
                      gap: '12px',
                      marginBottom: '8px'
                    }}
                  >
                    <div style={{ fontSize: '12px', fontWeight: 600, color: 'var(--text-secondary)' }}>
                      Questions in this Bank ({bankQuestions.length})
                    </div>
                    {isLoadingQuestions ? (
                      <div style={{ fontSize: '12px', color: 'var(--text-muted)' }}>Loading questions...</div>
                    ) : bankQuestions.length === 0 ? (
                      <div style={{ fontSize: '12px', color: 'var(--text-muted)' }}>No questions saved in this bank.</div>
                    ) : (
                      bankQuestions.map((q, idx) => renderQuestionCard(q, idx))
                    )}
                  </div>
                )}
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
};
