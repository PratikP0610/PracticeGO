import React, { useState, useEffect, useCallback } from 'react';
import {
  Play,
  RotateCcw,
  Check,
  Maximize2,
  Minimize2,
  Bookmark,
  ChevronLeft,
  ChevronRight,
  Code2,
  CheckCircle2,
  XCircle,
  AlertCircle,
  ShieldCheck,
  Terminal,
  History,
  BookOpen,
  Sparkles,
  HelpCircle,
  Award,
  BarChart2
} from 'lucide-react';
import { SubjectId } from '../types';
import { SAMPLE_JAVA_QUESTION, SAMPLE_MATH_QUESTION } from '../data/seedData';
import {
  api,
  EvaluationReportDTO,
  PracticeSubmissionResponseDTO,
  MathsEvaluateResponseDTO,
  MathsWeakTopicReportDTO
} from '../services/api';
import { highlightCode } from '../utils/syntaxHighlight';

interface PracticePageProps {
  activeSubject: SubjectId;
  onSubjectChange: (sub: SubjectId) => void;
}

export const PracticePage: React.FC<PracticePageProps> = ({ activeSubject, onSubjectChange }) => {
  const [isFullscreen, setIsFullscreen] = useState(
    () => typeof window !== 'undefined' && window.location.hash === '#practice-fullscreen'
  );

  // Question bank state
  const [questionsList, setQuestionsList] = useState<any[]>([]);
  const [selectedQuestion, setSelectedQuestion] = useState<any | null>(null);
  const [isLoadingQuestions, setIsLoadingQuestions] = useState<boolean>(false);

  // Practice state
  const [code, setCode] = useState<string>('');
  const [activeTab, setActiveTab] = useState<'problem' | 'examples' | 'constraints' | 'hints' | 'provenance'>('problem');
  const [activeOutputTab, setActiveOutputTab] = useState<'tests' | 'custom' | 'errors' | 'history'>('tests');
  const [persistNotice, setPersistNotice] = useState<string | null>(null);

  // Execution & Submission state
  const [isExecuting, setIsExecuting] = useState<boolean>(false);
  const [isSubmitting, setIsSubmitting] = useState<boolean>(false);
  const [evaluationReport, setEvaluationReport] = useState<EvaluationReportDTO | null>(null);
  const [submissionResult, setSubmissionResult] = useState<PracticeSubmissionResponseDTO | null>(null);
  const [customTestInput, setCustomTestInput] = useState<string>('');
  const [attemptsHistory, setAttemptsHistory] = useState<any[]>([]);

  // Maths MCQ state
  const [mathsQuestionsList, setMathsQuestionsList] = useState<any[]>([]);
  const [currentMathsIndex, setCurrentMathsIndex] = useState<number>(0);
  const [mathsTopicFilter, setMathsTopicFilter] = useState<string>('all');
  const [mathsDifficultyFilter, setMathsDifficultyFilter] = useState<string>('all');
  const [mathsTopicsList, setMathsTopicsList] = useState<any[]>([]);
  const [mathsAnswers, setMathsAnswers] = useState<Record<string, string>>({});
  const [mathsEvaluations, setMathsEvaluations] = useState<Record<string, MathsEvaluateResponseDTO>>({});
  const [mathsReviewMarks, setMathsReviewMarks] = useState<Record<string, boolean>>({});
  const [mathsAttemptsList, setMathsAttemptsList] = useState<any[]>([]);
  const [isEvaluatingMaths, setIsEvaluatingMaths] = useState<boolean>(false);
  const [showWeakTopicsModal, setShowWeakTopicsModal] = useState<boolean>(false);
  const [weakTopicsList, setWeakTopicsList] = useState<MathsWeakTopicReportDTO[]>([]);
  const [sessionSummary, setSessionSummary] = useState<any | null>(null);

  // Determine language for execution
  const executionLanguage = activeSubject === 'webdev' ? 'javascript' : 'java';

  // Load questions for subject
  const loadQuestions = useCallback(async () => {
    if (activeSubject === 'maths') {
      setIsLoadingQuestions(true);
      try {
        // Load topics for maths
        const topics = await api.getTopics('maths');
        setMathsTopicsList(topics || []);

        const topicId = mathsTopicFilter !== 'all' ? mathsTopicFilter : undefined;
        const diff = mathsDifficultyFilter !== 'all' ? mathsDifficultyFilter : undefined;
        const questions = await api.getMathsQuestions(topicId, undefined, diff);

        if (questions && questions.length > 0) {
          setMathsQuestionsList(questions);
          setSelectedQuestion(questions[0]);
          setCurrentMathsIndex(0);
          loadMathsAttempts(questions[0].id);
        } else {
          // Fallback to sample if database has no verified questions yet
          setMathsQuestionsList([SAMPLE_MATH_QUESTION]);
          setSelectedQuestion(SAMPLE_MATH_QUESTION);
          setCurrentMathsIndex(0);
          loadMathsAttempts(SAMPLE_MATH_QUESTION.id);
        }
      } catch {
        setMathsQuestionsList([SAMPLE_MATH_QUESTION]);
        setSelectedQuestion(SAMPLE_MATH_QUESTION);
        setCurrentMathsIndex(0);
      } finally {
        setIsLoadingQuestions(false);
      }
      return;
    }

    setIsLoadingQuestions(true);
    try {
      const questions = await api.getPracticeQuestions(activeSubject);
      if (questions && questions.length > 0) {
        setQuestionsList(questions);
        const first = questions[0];
        setSelectedQuestion(first);
        setCode(first.starter_code || '');
        loadAttempts(first.id);
      } else {
        // Fallback to sample if database has no verified questions yet
        const fallback = activeSubject === 'webdev'
          ? {
              id: 'q-webdev-sample',
              title: 'Async Data Transformation',
              problem_statement: 'Write a JavaScript function transformData(items) that filters out negative and null values.',
              difficulty: 'intermediate',
              subject_id: 'webdev',
              starter_code: 'function transformData(items) {\n    // TODO: Implement solution\n    return [];\n}',
              examples: [{ input: '[-1, 2, 3]', output: '[2, 3]', explanation: 'Filtered negative value -1.' }],
              constraints: ['items is an array of integers'],
              hints: ['Use Array.prototype.filter()'],
              test_cases: [
                { id: 'tc1', input: '[-1, 2, 3]', expected_output: '[2, 3]', is_hidden: false },
                { id: 'tc2', input: '[0, 5, -10]', expected_output: '[5]', is_hidden: true }
              ]
            }
          : SAMPLE_JAVA_QUESTION;

        setQuestionsList([fallback]);
        setSelectedQuestion(fallback);
        setCode((fallback as any).starter_code || (fallback as any).starterCode || '');
      }
    } catch {
      setSelectedQuestion(SAMPLE_JAVA_QUESTION);
      setCode(SAMPLE_JAVA_QUESTION.starterCode || '');
    } finally {
      setIsLoadingQuestions(false);
      setEvaluationReport(null);
      setSubmissionResult(null);
    }
  }, [activeSubject, mathsTopicFilter, mathsDifficultyFilter]);

  const loadAttempts = async (questionId: string) => {
    try {
      const atts = await api.getQuestionAttempts(questionId);
      setAttemptsHistory(atts || []);
    } catch {
      setAttemptsHistory([]);
    }
  };

  const loadMathsAttempts = async (questionId: string) => {
    try {
      const atts = await api.getMathsQuestionAttempts(questionId);
      setMathsAttemptsList(atts || []);
    } catch {
      setMathsAttemptsList([]);
    }
  };

  useEffect(() => {
    loadQuestions();
  }, [loadQuestions]);

  const handleSelectQuestion = (qId: string) => {
    const found = questionsList.find((q) => q.id === qId);
    if (found) {
      setSelectedQuestion(found);
      setCode(found.starter_code || found.starterCode || '');
      setEvaluationReport(null);
      setSubmissionResult(null);
      loadAttempts(found.id);
    }
  };

  // Run visible / custom tests
  const handleRunCode = async () => {
    if (!selectedQuestion) return;
    setIsExecuting(true);
    setPersistNotice('Executing in OS Sandbox...');
    setSubmissionResult(null);

    try {
      const customInputs = customTestInput.trim() ? [customTestInput.trim()] : undefined;
      const report = await api.executePracticeCode({
        question_id: selectedQuestion.id,
        code,
        language: executionLanguage,
        custom_inputs: customInputs
      });

      setEvaluationReport(report);
      if (report.compilation_error || report.runtime_error) {
        setActiveOutputTab('errors');
        setPersistNotice('Execution finished with errors');
      } else {
        setActiveOutputTab('tests');
        setPersistNotice(report.is_correct ? 'All test cases passed ✓' : 'Tests finished (some failed)');
      }
    } catch (err: any) {
      setPersistNotice('Execution error');
      setEvaluationReport({
        status: 'runtime_error',
        is_correct: false,
        score_percent: 0,
        passed_count: 0,
        total_count: 1,
        total_runtime_ms: 0,
        peak_memory_mb: 0,
        test_results: [],
        runtime_error: err?.message || 'Execution failed'
      });
      setActiveOutputTab('errors');
    } finally {
      setIsExecuting(false);
      setTimeout(() => setPersistNotice(null), 3500);
    }
  };

  // Official Submission
  const handleSubmitCode = async () => {
    if (!selectedQuestion) return;
    setIsSubmitting(true);
    setPersistNotice('Evaluating all test cases in Sandbox...');

    try {
      const res = await api.submitPracticeCode({
        question_id: selectedQuestion.id,
        code,
        language: executionLanguage
      });

      setSubmissionResult(res);
      setEvaluationReport({
        status: res.status as any,
        is_correct: res.is_correct,
        score_percent: res.score_percent,
        passed_count: res.passed_test_cases,
        total_count: res.total_test_cases,
        total_runtime_ms: res.total_runtime_ms,
        peak_memory_mb: res.peak_memory_mb,
        test_results: res.test_results,
        compilation_error: res.compilation_error,
        runtime_error: res.error_message
      });

      loadAttempts(selectedQuestion.id);

      if (res.is_correct) {
        setPersistNotice('Accepted! 100% Score Saved to SQLite ✓');
      } else {
        setPersistNotice(`Submitted (${res.score_percent}% score, queued for revision) ✓`);
      }
    } catch (err: any) {
      setPersistNotice(`Submission failed: ${err.message}`);
    } finally {
      setIsSubmitting(false);
      setTimeout(() => setPersistNotice(null), 4000);
    }
  };

  const handleResetStarterCode = () => {
    if (selectedQuestion) {
      setCode(selectedQuestion.starter_code || selectedQuestion.starterCode || '');
      setPersistNotice('Code reset to starter template');
      setTimeout(() => setPersistNotice(null), 2500);
    }
  };

  // Mathematics MCQ Actions (Phase 6)
  const currentMathsQ = mathsQuestionsList[currentMathsIndex] || SAMPLE_MATH_QUESTION;

  const handleSelectMathsQuestion = (idx: number) => {
    if (idx >= 0 && idx < mathsQuestionsList.length) {
      setCurrentMathsIndex(idx);
      const q = mathsQuestionsList[idx];
      setSelectedQuestion(q);
      loadMathsAttempts(q.id);
    }
  };

  const handleOptionSelect = (qId: string, optId: string) => {
    setMathsAnswers((prev) => ({ ...prev, [qId]: optId }));
  };

  const handleToggleMathsReview = (qId: string) => {
    setMathsReviewMarks((prev) => ({ ...prev, [qId]: !prev[qId] }));
  };

  const handleEvaluateMaths = async (submitAttempt: boolean = false) => {
    if (!currentMathsQ) return;
    setIsEvaluatingMaths(true);
    const selectedOpt = mathsAnswers[currentMathsQ.id] || null;
    setPersistNotice(submitAttempt ? 'Submitting & saving attempt to SQLite...' : 'Verifying mathematical answer...');

    try {
      const res = submitAttempt
        ? await api.submitMathsAttempt({
            question_id: currentMathsQ.id,
            selected_option_id: selectedOpt
          })
        : await api.evaluateMathsAnswer({
            question_id: currentMathsQ.id,
            selected_option_id: selectedOpt,
            persist_attempt: true
          });

      setMathsEvaluations((prev) => ({ ...prev, [currentMathsQ.id]: res }));
      setPersistNotice(res.is_correct ? 'Correct! 100% Score Saved to SQLite ✓' : 'Saved attempt to SQLite revision queue ✓');
      loadMathsAttempts(currentMathsQ.id);
    } catch (err: any) {
      setPersistNotice(`Evaluation failed: ${err.message}`);
    } finally {
      setIsEvaluatingMaths(false);
      setTimeout(() => setPersistNotice(null), 3500);
    }
  };

  const handleMathsSessionSubmit = async () => {
    if (mathsQuestionsList.length === 0) return;
    setIsEvaluatingMaths(true);
    setPersistNotice('Submitting complete practice session...');
    try {
      const answersPayload = mathsQuestionsList.map((q) => ({
        question_id: q.id,
        selected_option_id: mathsAnswers[q.id] || null
      }));

      const res = await api.submitMathsSession({
        answers: answersPayload,
        topic_id: mathsTopicFilter !== 'all' ? mathsTopicFilter : undefined,
        difficulty: mathsDifficultyFilter !== 'all' ? mathsDifficultyFilter : undefined
      });

      const newEvals: Record<string, MathsEvaluateResponseDTO> = {};
      for (const r of res.results) {
        newEvals[r.question_id] = r;
      }
      setMathsEvaluations((prev) => ({ ...prev, ...newEvals }));
      setSessionSummary(res);
      setPersistNotice(`Session Completed: ${res.correct_count}/${res.total_questions} Correct (${res.accuracy_percent}%) ✓`);
    } catch (err: any) {
      setPersistNotice(`Session submit failed: ${err.message}`);
    } finally {
      setIsEvaluatingMaths(false);
      setTimeout(() => setPersistNotice(null), 4000);
    }
  };

  const handleOpenWeakTopicsModal = async () => {
    try {
      const reports = await api.getMathsWeakTopics();
      setWeakTopicsList(reports || []);
      setShowWeakTopicsModal(true);
    } catch {
      setWeakTopicsList([]);
      setShowWeakTopicsModal(true);
    }
  };

  // Keydown listener for Esc to exit fullscreen
  useEffect(() => {
    const handleKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape' && isFullscreen) {
        setIsFullscreen(false);
      }
    };
    window.addEventListener('keydown', handleKeyDown);
    return () => window.removeEventListener('keydown', handleKeyDown);
  }, [isFullscreen]);

  // Synchronize hash with fullscreen state
  useEffect(() => {
    if (isFullscreen) {
      window.location.hash = '#practice-fullscreen';
    } else if (window.location.hash === '#practice-fullscreen') {
      history.replaceState(null, '', window.location.pathname);
    }
  }, [isFullscreen]);

  const handleLanguageChange = (sub: SubjectId) => {
    onSubjectChange(sub);
  };

  // =========================================================================
  // 1. MATHEMATICS MCQ WORKSPACE (Phase 6 Engine)
  // =========================================================================
  if (activeSubject === 'maths') {
    const currentOptions = currentMathsQ.options || currentMathsQ.mcq_options || currentMathsQ.mcqOptions || [];
    const activeEval = mathsEvaluations[currentMathsQ.id];
    const isEvaluated = Boolean(activeEval);
    const selectedOpt = mathsAnswers[currentMathsQ.id] || '';
    const isMarked = Boolean(mathsReviewMarks[currentMathsQ.id]);

    return (
      <div
        style={{
          padding: '16px 24px',
          height: 'calc(100vh - var(--header-height))',
          backgroundColor: 'var(--bg-app)',
          display: 'flex',
          flexDirection: 'column',
          gap: '14px',
          overflowY: 'auto'
        }}
      >
        {/* Top Header & Filter Controls */}
        <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', flexWrap: 'wrap', gap: '12px' }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: '8px', fontSize: '13px', color: 'var(--text-muted)' }}>
            <span>Practice</span>
            <span style={{ color: 'var(--text-dim)' }}>&gt;</span>
            <span style={{ color: 'var(--accent-maths)', fontWeight: 600 }}>Mathematics</span>
            <span style={{ color: 'var(--text-dim)' }}>&gt;</span>
            <span style={{ color: 'var(--text-subtle)' }}>
              {currentMathsQ.topic_title || 'General Mathematics'}
            </span>
            <span style={{ color: 'var(--text-dim)' }}>&gt;</span>
            <span style={{ color: 'var(--text-white)', fontWeight: 600 }}>
              {currentMathsQ.title || `Question ${currentMathsIndex + 1}`}
            </span>
          </div>

          <div style={{ display: 'flex', alignItems: 'center', gap: '10px' }}>
            {/* Topic Filter */}
            {mathsTopicsList.length > 0 && (
              <select
                value={mathsTopicFilter}
                onChange={(e) => setMathsTopicFilter(e.target.value)}
                style={{
                  backgroundColor: 'var(--bg-surface-2)',
                  color: 'var(--text-main)',
                  border: '1px solid var(--border-app)',
                  borderRadius: 'var(--radius-md)',
                  padding: '5px 10px',
                  fontSize: '12px',
                  outline: 'none',
                  cursor: 'pointer'
                }}
              >
                <option value="all">All Topics</option>
                {mathsTopicsList.map((t) => (
                  <option key={t.id} value={t.id}>{t.title}</option>
                ))}
              </select>
            )}

            {/* Difficulty Filter */}
            <select
              value={mathsDifficultyFilter}
              onChange={(e) => setMathsDifficultyFilter(e.target.value)}
              style={{
                backgroundColor: 'var(--bg-surface-2)',
                color: 'var(--text-main)',
                border: '1px solid var(--border-app)',
                borderRadius: 'var(--radius-md)',
                padding: '5px 10px',
                fontSize: '12px',
                outline: 'none',
                cursor: 'pointer'
              }}
            >
              <option value="all">All Difficulties</option>
              <option value="beginner">Beginner</option>
              <option value="intermediate">Intermediate</option>
              <option value="advanced">Advanced</option>
            </select>

            {/* Weak Topic Diagnostics Button */}
            <button
              onClick={handleOpenWeakTopicsModal}
              className="btn btn-secondary"
              style={{ padding: '5px 11px', fontSize: '12px', display: 'flex', alignItems: 'center', gap: '6px' }}
              title="View diagnostic accuracy by topic without modifying syllabus learning status"
            >
              <BarChart2 size={13} color="var(--accent-maths)" />
              <span>Weak Topics</span>
            </button>

            {/* Subject Switcher */}
            <select
              value={activeSubject}
              onChange={(e) => handleLanguageChange(e.target.value as SubjectId)}
              style={{
                backgroundColor: 'var(--bg-surface-2)',
                color: 'var(--text-main)',
                border: '1px solid var(--border-app)',
                borderRadius: 'var(--radius-md)',
                padding: '5px 12px',
                fontSize: '12px',
                fontWeight: 600,
                outline: 'none',
                cursor: 'pointer'
              }}
            >
              <option value="ips">Java (IPS)</option>
              <option value="webdev">JavaScript (WebDev)</option>
              <option value="maths">Mathematics</option>
            </select>
          </div>
        </div>

        {/* Question Palette / Stepper Bar */}
        {mathsQuestionsList.length > 1 && (
          <div
            style={{
              display: 'flex',
              alignItems: 'center',
              justifyContent: 'space-between',
              backgroundColor: 'var(--bg-surface-1)',
              padding: '8px 14px',
              borderRadius: 'var(--radius-md)',
              border: '1px solid var(--border-app)'
            }}
          >
            <div style={{ display: 'flex', alignItems: 'center', gap: '6px', overflowX: 'auto', paddingBottom: '2px' }}>
              <span style={{ fontSize: '12px', color: 'var(--text-muted)', marginRight: '6px' }}>Palette:</span>
              {mathsQuestionsList.map((q, idx) => {
                const isCurrent = idx === currentMathsIndex;
                const qEval = mathsEvaluations[q.id];
                const isAnswered = Boolean(mathsAnswers[q.id]);
                const isRev = Boolean(mathsReviewMarks[q.id]);

                let bg = 'var(--bg-surface-elevated)';
                let border = isCurrent ? '2px solid var(--accent-maths)' : '1px solid var(--border-app)';
                let color = 'var(--text-secondary)';

                if (qEval) {
                  bg = qEval.is_correct ? 'rgba(34, 197, 94, 0.15)' : 'rgba(239, 68, 68, 0.15)';
                  border = qEval.is_correct ? '1.5px solid #22c55e' : '1.5px solid #ef4444';
                  color = qEval.is_correct ? '#22c55e' : '#ef4444';
                } else if (isAnswered) {
                  bg = 'var(--accent-teal-muted)';
                  border = '1.5px solid var(--accent-teal)';
                  color = 'var(--accent-teal)';
                }

                return (
                  <button
                    key={q.id || idx}
                    onClick={() => handleSelectMathsQuestion(idx)}
                    style={{
                      position: 'relative',
                      minWidth: '32px',
                      height: '28px',
                      padding: '0 6px',
                      borderRadius: 'var(--radius-sm)',
                      backgroundColor: bg,
                      border,
                      color,
                      fontSize: '12px',
                      fontWeight: isCurrent ? 700 : 500,
                      cursor: 'pointer',
                      display: 'flex',
                      alignItems: 'center',
                      justifyContent: 'center',
                      gap: '3px'
                    }}
                  >
                    <span>{idx + 1}</span>
                    {qEval && (qEval.is_correct ? <Check size={11} /> : <XCircle size={11} />)}
                    {isRev && (
                      <span
                        style={{
                          position: 'absolute',
                          top: '-3px',
                          right: '-3px',
                          width: '7px',
                          height: '7px',
                          borderRadius: '50%',
                          backgroundColor: 'var(--accent-amber)'
                        }}
                      />
                    )}
                  </button>
                );
              })}
            </div>

            <div style={{ display: 'flex', alignItems: 'center', gap: '8px' }}>
              <span style={{ fontSize: '11px', color: 'var(--text-muted)' }}>
                Question {currentMathsIndex + 1} of {mathsQuestionsList.length}
              </span>
              <button
                onClick={handleMathsSessionSubmit}
                className="btn btn-secondary"
                style={{ padding: '4px 10px', fontSize: '11px', display: 'flex', alignItems: 'center', gap: '5px' }}
                title="Submit complete session for score summary and weak-topic analysis"
              >
                <Award size={12} color="var(--accent-teal)" />
                <span>Submit Session</span>
              </button>
            </div>
          </div>
        )}

        {/* Main Mathematics MCQ Question Card */}
        <div
          className="surface-card"
          style={{
            maxWidth: '920px',
            margin: '0 auto',
            width: '100%',
            padding: '28px 32px',
            display: 'flex',
            flexDirection: 'column',
            justifyContent: 'space-between',
            minHeight: '440px',
            borderRadius: 'var(--radius-lg)'
          }}
        >
          <div>
            {/* Header Badges */}
            <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', marginBottom: '20px' }}>
              <div style={{ display: 'flex', alignItems: 'center', gap: '8px' }}>
                <span className="badge badge-maths">Mathematics MCQ</span>
                <span
                  className="badge"
                  style={{
                    backgroundColor: 'var(--bg-surface-elevated)',
                    border: '1px solid var(--border-app)',
                    color: 'var(--text-secondary)',
                    textTransform: 'capitalize'
                  }}
                >
                  {currentMathsQ.difficulty || 'Intermediate'}
                </span>
                {currentMathsQ.topic_title && (
                  <span
                    className="badge"
                    style={{
                      backgroundColor: 'rgba(66, 189, 134, 0.1)',
                      border: '1px solid rgba(66, 189, 134, 0.3)',
                      color: 'var(--accent-maths)'
                    }}
                  >
                    {currentMathsQ.topic_title}
                  </span>
                )}
              </div>

              {currentMathsQ.provenance && (
                <span style={{ fontSize: '11px', color: 'var(--text-muted)', fontFamily: 'var(--font-mono)' }}>
                  {currentMathsQ.provenance === 'ai_generated' ? 'AI Generated (Verified)' : 'Curriculum Standard'}
                </span>
              )}
            </div>

            {/* Problem Statement */}
            <h2
              style={{
                fontSize: '17px',
                fontWeight: 600,
                lineHeight: 1.65,
                color: 'var(--text-main)',
                marginBottom: '26px',
                whiteSpace: 'pre-wrap'
              }}
            >
              <span style={{ color: 'var(--accent-maths)', fontWeight: 700 }}>
                Q{currentMathsIndex + 1}.{' '}
              </span>
              {currentMathsQ.problem_statement || currentMathsQ.problemStatement}
            </h2>

            {/* 4 Distinct MCQ Options */}
            <div style={{ display: 'flex', flexDirection: 'column', gap: '11px' }}>
              {currentOptions.map((opt: any) => {
                const optId = String(opt.id).toUpperCase();
                const isSelected = selectedOpt === optId;
                const isCorrectOption = isEvaluated && activeEval?.correct_option_id === optId;
                const isSelectedIncorrect = isEvaluated && !activeEval?.is_correct && isSelected;

                let cardBg = 'var(--bg-surface-elevated)';
                let cardBorder = '1px solid var(--border-app)';
                let cardColor = 'var(--text-secondary)';

                if (isCorrectOption) {
                  cardBg = 'rgba(34, 197, 94, 0.12)';
                  cardBorder = '1.5px solid #22c55e';
                  cardColor = '#22c55e';
                } else if (isSelectedIncorrect) {
                  cardBg = 'rgba(239, 68, 68, 0.12)';
                  cardBorder = '1.5px solid #ef4444';
                  cardColor = '#ef4444';
                } else if (isSelected) {
                  cardBg = 'var(--accent-teal-muted)';
                  cardBorder = '1.5px solid var(--accent-teal)';
                  cardColor = 'var(--text-main)';
                }

                return (
                  <div
                    key={optId}
                    onClick={() => handleOptionSelect(currentMathsQ.id, optId)}
                    style={{
                      display: 'flex',
                      alignItems: 'center',
                      justifyContent: 'space-between',
                      padding: '13px 18px',
                      borderRadius: 'var(--radius-md)',
                      backgroundColor: cardBg,
                      border: cardBorder,
                      color: cardColor,
                      fontSize: '14px',
                      cursor: 'pointer',
                      transition: 'border-color 0.15s, background-color 0.15s'
                    }}
                  >
                    <div style={{ display: 'flex', alignItems: 'center', gap: '14px' }}>
                      <div
                        style={{
                          width: '20px',
                          height: '20px',
                          borderRadius: '50%',
                          border: isCorrectOption
                            ? '2px solid #22c55e'
                            : isSelectedIncorrect
                            ? '2px solid #ef4444'
                            : isSelected
                            ? '2px solid var(--accent-teal)'
                            : '1.5px solid var(--border-bright)',
                          display: 'flex',
                          alignItems: 'center',
                          justifyContent: 'center',
                          flexShrink: 0
                        }}
                      >
                        {isCorrectOption ? (
                          <Check size={12} color="#22c55e" />
                        ) : isSelectedIncorrect ? (
                          <XCircle size={12} color="#ef4444" />
                        ) : isSelected ? (
                          <div style={{ width: '8px', height: '8px', borderRadius: '50%', backgroundColor: 'var(--accent-teal)' }} />
                        ) : null}
                      </div>

                      <span style={{ fontWeight: 700, minWidth: '18px' }}>
                        {optId}.
                      </span>
                      <span style={{ fontFamily: 'var(--font-mono)' }}>{opt.text}</span>
                    </div>

                    {isCorrectOption && (
                      <span style={{ fontSize: '11px', fontWeight: 600, color: '#22c55e', display: 'flex', alignItems: 'center', gap: '4px' }}>
                        <CheckCircle2 size={13} />
                        Correct
                      </span>
                    )}
                    {isSelectedIncorrect && (
                      <span style={{ fontSize: '11px', fontWeight: 600, color: '#ef4444', display: 'flex', alignItems: 'center', gap: '4px' }}>
                        <AlertCircle size={13} />
                        Your Answer
                      </span>
                    )}
                  </div>
                );
              })}
            </div>
          </div>

          {/* Action Bar */}
          <div
            style={{
              display: 'flex',
              alignItems: 'center',
              justifyContent: 'space-between',
              paddingTop: '20px',
              borderTop: '1px solid var(--border-app)',
              marginTop: '28px',
              flexWrap: 'wrap',
              gap: '12px'
            }}
          >
            <button
              onClick={() => handleSelectMathsQuestion(currentMathsIndex - 1)}
              disabled={currentMathsIndex === 0}
              className="btn btn-secondary"
              style={{ opacity: currentMathsIndex === 0 ? 0.4 : 1 }}
            >
              <ChevronLeft size={15} />
              <span>Previous</span>
            </button>

            <button
              onClick={() => handleToggleMathsReview(currentMathsQ.id)}
              className="btn btn-outline"
              style={{
                color: isMarked ? 'var(--accent-amber)' : 'var(--text-secondary)',
                borderColor: isMarked ? 'var(--accent-amber)' : 'var(--border-app)'
              }}
            >
              <Bookmark size={14} fill={isMarked ? 'var(--accent-amber)' : 'none'} />
              <span>{isMarked ? 'Marked for Review' : 'Mark for Review'}</span>
            </button>

            <div style={{ display: 'flex', alignItems: 'center', gap: '12px' }}>
              {persistNotice && (
                <span style={{ fontSize: '11px', color: 'var(--accent-teal)', fontFamily: 'var(--font-mono)' }}>
                  {persistNotice}
                </span>
              )}

              {/* Immediate Check Answer Button */}
              {!isEvaluated ? (
                <button
                  onClick={() => handleEvaluateMaths(true)}
                  disabled={!selectedOpt || isEvaluatingMaths}
                  className="btn btn-amber"
                  style={{ opacity: !selectedOpt || isEvaluatingMaths ? 0.6 : 1 }}
                >
                  <Sparkles size={14} />
                  <span>{isEvaluatingMaths ? 'Verifying...' : 'Submit & Check'}</span>
                </button>
              ) : currentMathsIndex < mathsQuestionsList.length - 1 ? (
                <button
                  onClick={() => handleSelectMathsQuestion(currentMathsIndex + 1)}
                  className="btn btn-amber"
                >
                  <span>Next Question</span>
                  <ChevronRight size={15} />
                </button>
              ) : (
                <button
                  onClick={handleMathsSessionSubmit}
                  className="btn btn-amber"
                >
                  <Award size={14} />
                  <span>Finish Practice Session</span>
                </button>
              )}
            </div>
          </div>
        </div>

        {/* Post-Answer Mathematical Reasoning & Distractor Analysis Drawer */}
        {isEvaluated && activeEval && (
          <div
            className="surface-card"
            style={{
              maxWidth: '920px',
              margin: '0 auto',
              width: '100%',
              padding: '24px 28px',
              borderRadius: 'var(--radius-lg)',
              border: activeEval.is_correct ? '1px solid rgba(34, 197, 94, 0.3)' : '1px solid rgba(239, 68, 68, 0.3)',
              backgroundColor: 'var(--bg-surface-1)'
            }}
          >
            {/* Verdict Header Banner */}
            <div
              style={{
                display: 'flex',
                alignItems: 'center',
                justifyContent: 'space-between',
                paddingBottom: '14px',
                borderBottom: '1px solid var(--border-app)',
                marginBottom: '16px'
              }}
            >
              <div style={{ display: 'flex', alignItems: 'center', gap: '10px' }}>
                {activeEval.is_correct ? (
                  <CheckCircle2 size={20} color="#22c55e" />
                ) : (
                  <XCircle size={20} color="#ef4444" />
                )}
                <span style={{ fontSize: '15px', fontWeight: 700, color: activeEval.is_correct ? '#22c55e' : '#ef4444' }}>
                  {activeEval.is_correct ? 'Correct Answer! (100% Score)' : 'Incorrect Selection (0% Score)'}
                </span>
              </div>

              {activeEval.deterministic_verification?.is_verified && (
                <div
                  style={{
                    display: 'flex',
                    alignItems: 'center',
                    gap: '6px',
                    fontSize: '11px',
                    color: 'var(--accent-teal)',
                    backgroundColor: 'var(--accent-teal-muted)',
                    padding: '4px 8px',
                    borderRadius: 'var(--radius-sm)'
                  }}
                >
                  <ShieldCheck size={13} />
                  <span>Independently Verified ({activeEval.deterministic_verification.domain || 'algebra'})</span>
                </div>
              )}
            </div>

            {/* Step-by-Step Formal Explanation */}
            <div style={{ marginBottom: '20px' }}>
              <div style={{ display: 'flex', alignItems: 'center', gap: '6px', marginBottom: '8px', color: 'var(--text-white)', fontWeight: 600, fontSize: '13px' }}>
                <BookOpen size={14} color="var(--accent-maths)" />
                <span>Step-by-Step Mathematical Explanation</span>
              </div>
              <div
                style={{
                  fontSize: '13px',
                  color: 'var(--text-secondary)',
                  lineHeight: 1.65,
                  whiteSpace: 'pre-wrap',
                  backgroundColor: 'var(--bg-surface-elevated)',
                  padding: '14px 18px',
                  borderRadius: 'var(--radius-md)',
                  fontFamily: 'var(--font-mono)'
                }}
              >
                {activeEval.explanation}
              </div>
            </div>

            {/* Distractor Analysis: Explaining Why Other Choices Are Wrong */}
            {activeEval.distractor_analysis && activeEval.distractor_analysis.length > 0 && (
              <div style={{ marginBottom: '18px' }}>
                <div style={{ display: 'flex', alignItems: 'center', gap: '6px', marginBottom: '8px', color: 'var(--text-white)', fontWeight: 600, fontSize: '13px' }}>
                  <HelpCircle size={14} color="var(--accent-amber)" />
                  <span>Distractor & Conceptual Pitfall Analysis</span>
                </div>
                <div style={{ display: 'flex', flexDirection: 'column', gap: '8px' }}>
                  {activeEval.distractor_analysis.map((dist) => (
                    <div
                      key={dist.option_id}
                      style={{
                        padding: '10px 14px',
                        borderRadius: 'var(--radius-sm)',
                        backgroundColor: dist.is_correct ? 'rgba(34, 197, 94, 0.08)' : 'var(--bg-surface-2)',
                        borderLeft: dist.is_correct ? '3px solid #22c55e' : '3px solid var(--accent-amber)',
                        fontSize: '12px'
                      }}
                    >
                      <span style={{ fontWeight: 700, color: dist.is_correct ? '#22c55e' : 'var(--text-main)', marginRight: '6px' }}>
                        Option {dist.option_id} ({dist.option_text}):
                      </span>
                      <span style={{ color: 'var(--text-secondary)' }}>{dist.rationale}</span>
                    </div>
                  ))}
                </div>
              </div>
            )}

            {/* Attempt History Drawer for this Question */}
            {mathsAttemptsList.length > 0 && (
              <div>
                <div style={{ display: 'flex', alignItems: 'center', gap: '6px', marginBottom: '8px', color: 'var(--text-white)', fontWeight: 600, fontSize: '13px' }}>
                  <History size={14} color="var(--accent-ips)" />
                  <span>Previous Attempts for this Question ({mathsAttemptsList.length})</span>
                </div>
                <div style={{ display: 'flex', flexDirection: 'column', gap: '6px' }}>
                  {mathsAttemptsList.slice(0, 3).map((att) => (
                    <div
                      key={att.id}
                      style={{
                        display: 'flex',
                        alignItems: 'center',
                        justifyContent: 'space-between',
                        padding: '6px 12px',
                        borderRadius: 'var(--radius-sm)',
                        backgroundColor: 'var(--bg-surface-2)',
                        fontSize: '11px',
                        color: 'var(--text-muted)'
                      }}
                    >
                      <div style={{ display: 'flex', alignItems: 'center', gap: '8px' }}>
                        <span style={{ color: att.is_correct ? '#22c55e' : '#ef4444', fontWeight: 600 }}>
                          {att.is_correct ? 'Passed (100%)' : 'Failed (0%)'}
                        </span>
                        <span>Selected: {att.selected_option_id || 'None'}</span>
                      </div>
                      <span style={{ fontFamily: 'var(--font-mono)' }}>
                        {new Date(att.attempted_at).toLocaleString()}
                      </span>
                    </div>
                  ))}
                </div>
              </div>
            )}
          </div>
        )}

        {/* Weak Topic Diagnostics Modal */}
        {showWeakTopicsModal && (
          <div
            style={{
              position: 'fixed',
              top: 0,
              left: 0,
              width: '100vw',
              height: '100vh',
              backgroundColor: 'rgba(0, 0, 0, 0.75)',
              display: 'flex',
              alignItems: 'center',
              justifyContent: 'center',
              zIndex: 9999
            }}
          >
            <div
              className="surface-card"
              style={{
                width: '560px',
                maxWidth: '90%',
                padding: '24px 28px',
                borderRadius: 'var(--radius-lg)',
                backgroundColor: 'var(--bg-surface-1)',
                border: '1px solid var(--border-app)'
              }}
            >
              <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', marginBottom: '16px' }}>
                <div style={{ display: 'flex', alignItems: 'center', gap: '8px' }}>
                  <BarChart2 size={18} color="var(--accent-maths)" />
                  <h3 style={{ fontSize: '16px', fontWeight: 700, color: 'var(--text-white)' }}>
                    Weak Topic Diagnostics
                  </h3>
                </div>
                <button
                  onClick={() => setShowWeakTopicsModal(false)}
                  style={{
                    background: 'none',
                    border: 'none',
                    color: 'var(--text-muted)',
                    cursor: 'pointer',
                    fontSize: '16px'
                  }}
                >
                  ✕
                </button>
              </div>

              <p style={{ fontSize: '12px', color: 'var(--text-muted)', marginBottom: '14px', lineHeight: 1.5 }}>
                Practice accuracy analysis based on historical MCQ attempts. Identifies topics requiring focused review without altering syllabus learning status.
              </p>

              <div style={{ display: 'flex', flexDirection: 'column', gap: '8px', maxHeight: '280px', overflowY: 'auto', marginBottom: '18px' }}>
                {weakTopicsList.length === 0 ? (
                  <div style={{ textAlign: 'center', padding: '24px', color: 'var(--text-muted)', fontSize: '13px' }}>
                    No historical attempts recorded for Mathematics yet. Practice more questions to surface diagnostic metrics.
                  </div>
                ) : (
                  weakTopicsList.map((rep) => {
                    let badgeColor = '#22c55e';
                    let badgeBg = 'rgba(34, 197, 94, 0.15)';
                    let label = 'Proficient';

                    if (rep.status === 'critical_review') {
                      badgeColor = '#ef4444';
                      badgeBg = 'rgba(239, 68, 68, 0.15)';
                      label = 'Critical Review';
                    } else if (rep.status === 'needs_practice') {
                      badgeColor = 'var(--accent-amber)';
                      badgeBg = 'rgba(241, 163, 74, 0.15)';
                      label = 'Needs Practice';
                    }

                    return (
                      <div
                        key={rep.topic_id}
                        style={{
                          display: 'flex',
                          alignItems: 'center',
                          justifyContent: 'space-between',
                          padding: '10px 14px',
                          borderRadius: 'var(--radius-md)',
                          backgroundColor: 'var(--bg-surface-elevated)',
                          border: '1px solid var(--border-app)'
                        }}
                      >
                        <div>
                          <div style={{ fontSize: '13px', fontWeight: 600, color: 'var(--text-main)' }}>
                            {rep.topic_title}
                          </div>
                          <div style={{ fontSize: '11px', color: 'var(--text-muted)' }}>
                            {rep.correct_attempts} / {rep.total_attempts} attempts passed
                          </div>
                        </div>

                        <div style={{ display: 'flex', alignItems: 'center', gap: '8px' }}>
                          <span style={{ fontSize: '13px', fontWeight: 700, fontFamily: 'var(--font-mono)', color: badgeColor }}>
                            {rep.accuracy_percent}%
                          </span>
                          <span
                            style={{
                              fontSize: '11px',
                              fontWeight: 600,
                              color: badgeColor,
                              backgroundColor: badgeBg,
                              padding: '2px 8px',
                              borderRadius: 'var(--radius-sm)'
                            }}
                          >
                            {label}
                          </span>
                        </div>
                      </div>
                    );
                  })
                )}
              </div>

              {/* Status preservation invariant disclaimer */}
              <div
                style={{
                  padding: '10px 14px',
                  borderRadius: 'var(--radius-sm)',
                  backgroundColor: 'var(--bg-surface-2)',
                  border: '1px solid var(--border-app)',
                  fontSize: '11px',
                  color: 'var(--text-dim)',
                  lineHeight: 1.5,
                  display: 'flex',
                  alignItems: 'center',
                  gap: '8px'
                }}
              >
                <ShieldCheck size={14} color="var(--accent-teal)" style={{ flexShrink: 0 }} />
                <span>
                  <strong>Architectural Guarantee:</strong> PracticeGO never mutates canonical learning status based on practice attempts. Syllabus topics retain student-approved learning statuses.
                </span>
              </div>
            </div>
          </div>
        )}

        {/* Session Summary Modal */}
        {sessionSummary && (
          <div
            style={{
              position: 'fixed',
              top: 0,
              left: 0,
              width: '100vw',
              height: '100vh',
              backgroundColor: 'rgba(0, 0, 0, 0.75)',
              display: 'flex',
              alignItems: 'center',
              justifyContent: 'center',
              zIndex: 9999
            }}
          >
            <div
              className="surface-card"
              style={{
                width: '520px',
                maxWidth: '90%',
                padding: '26px 30px',
                borderRadius: 'var(--radius-lg)',
                backgroundColor: 'var(--bg-surface-1)',
                border: '1px solid var(--border-app)',
                textAlign: 'center'
              }}
            >
              <div style={{ display: 'inline-flex', padding: '12px', borderRadius: '50%', backgroundColor: 'var(--accent-maths-muted)', marginBottom: '14px' }}>
                <Award size={28} color="var(--accent-maths)" />
              </div>
              <h3 style={{ fontSize: '18px', fontWeight: 700, color: 'var(--text-white)', marginBottom: '6px' }}>
                Mathematics Practice Session Complete
              </h3>
              <p style={{ fontSize: '13px', color: 'var(--text-muted)', marginBottom: '20px' }}>
                All attempts have been securely committed to SQLite without mutating canonical syllabus statuses.
              </p>

              <div style={{ display: 'grid', gridTemplateColumns: 'repeat(3, 1fr)', gap: '10px', marginBottom: '22px' }}>
                <div style={{ backgroundColor: 'var(--bg-surface-elevated)', padding: '12px', borderRadius: 'var(--radius-md)' }}>
                  <div style={{ fontSize: '20px', fontWeight: 700, color: '#22c55e', fontFamily: 'var(--font-mono)' }}>
                    {sessionSummary.correct_count}
                  </div>
                  <div style={{ fontSize: '11px', color: 'var(--text-muted)' }}>Correct</div>
                </div>
                <div style={{ backgroundColor: 'var(--bg-surface-elevated)', padding: '12px', borderRadius: 'var(--radius-md)' }}>
                  <div style={{ fontSize: '20px', fontWeight: 700, color: '#ef4444', fontFamily: 'var(--font-mono)' }}>
                    {sessionSummary.incorrect_count}
                  </div>
                  <div style={{ fontSize: '11px', color: 'var(--text-muted)' }}>Incorrect</div>
                </div>
                <div style={{ backgroundColor: 'var(--bg-surface-elevated)', padding: '12px', borderRadius: 'var(--radius-md)' }}>
                  <div style={{ fontSize: '20px', fontWeight: 700, color: 'var(--accent-maths)', fontFamily: 'var(--font-mono)' }}>
                    {sessionSummary.accuracy_percent}%
                  </div>
                  <div style={{ fontSize: '11px', color: 'var(--text-muted)' }}>Accuracy</div>
                </div>
              </div>

              <button
                onClick={() => setSessionSummary(null)}
                className="btn btn-amber"
                style={{ width: '100%', padding: '10px' }}
              >
                <span>Review Questions & Continue</span>
              </button>
            </div>
          </div>
        )}
      </div>
    );
  }

  // Active question details
  const currentQ = selectedQuestion || SAMPLE_JAVA_QUESTION;
  const testCasesToDisplay = currentQ.test_cases || currentQ.testCases || [];
  const hiddenCount = currentQ.hidden_test_cases_count || 0;

  // =========================================================================
  // 2. CODING WORKSPACE (Java & JavaScript)
  // =========================================================================
  return (
    <div
      style={{
        padding: '12px 18px',
        height: 'calc(100vh - var(--header-height))',
        backgroundColor: 'var(--bg-app)',
        display: 'flex',
        flexDirection: 'column',
        gap: '10px',
        overflow: 'hidden'
      }}
    >
      {/* Top Header & Navigation Bar */}
      <div
        style={{
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'space-between',
          flexShrink: 0
        }}
      >
        <div style={{ display: 'flex', alignItems: 'center', gap: '10px', fontSize: '12px', color: 'var(--text-muted)' }}>
          <span style={{ color: activeSubject === 'ips' ? 'var(--accent-ips)' : 'var(--accent-web)', fontWeight: 700 }}>
            {activeSubject === 'ips' ? 'IPS — Java' : 'Web Dev — JavaScript'}
          </span>
          <span style={{ color: 'var(--text-dim)' }}>&bull;</span>

          {/* Approved Question Selector */}
          <select
            value={selectedQuestion?.id || ''}
            onChange={(e) => handleSelectQuestion(e.target.value)}
            disabled={isLoadingQuestions}
            style={{
              backgroundColor: 'var(--bg-surface-2)',
              color: 'var(--text-main)',
              border: '1px solid var(--border-app)',
              borderRadius: 'var(--radius-md)',
              padding: '4px 10px',
              fontSize: '12px',
              fontWeight: 600,
              maxWidth: '300px',
              outline: 'none',
              cursor: 'pointer'
            }}
          >
            {questionsList.map((q) => (
              <option key={q.id} value={q.id}>
                {q.title || `Question ${q.id}`}
              </option>
            ))}
          </select>

          <span className={`badge ${currentQ.difficulty === 'advanced' ? 'badge-ips' : 'badge-web'}`}>
            {currentQ.difficulty?.toUpperCase() || 'MEDIUM'}
          </span>

          {/* Kernel Sandbox Status Pill */}
          <div
            style={{
              display: 'flex',
              alignItems: 'center',
              gap: '5px',
              padding: '3px 8px',
              borderRadius: 'var(--radius-full)',
              backgroundColor: 'rgba(66, 189, 134, 0.1)',
              border: '1px solid rgba(66, 189, 134, 0.3)',
              color: 'var(--accent-teal)',
              fontSize: '11px',
              fontWeight: 600
            }}
            title="Kernel-level Seatbelt Sandbox Active: Network blocked, /Users inaccessible, 512MB RAM & 4s CPU bounded."
          >
            <ShieldCheck size={13} />
            <span>OS Sandbox Active</span>
          </div>
        </div>

        <div style={{ display: 'flex', alignItems: 'center', gap: '8px' }}>
          {/* Language Selector */}
          <select
            value={activeSubject}
            onChange={(e) => handleLanguageChange(e.target.value as SubjectId)}
            style={{
              backgroundColor: 'var(--bg-surface-2)',
              color: 'var(--text-main)',
              border: '1px solid var(--border-app)',
              borderRadius: 'var(--radius-md)',
              padding: '4px 10px',
              fontSize: '12px',
              fontWeight: 600,
              outline: 'none',
              cursor: 'pointer'
            }}
          >
            <option value="ips">Java 21</option>
            <option value="webdev">JavaScript (Node 26)</option>
            <option value="maths">Mathematics</option>
          </select>

          {persistNotice && (
            <span style={{ fontSize: '11.5px', color: 'var(--accent-teal)', fontFamily: 'var(--font-mono)' }}>
              {persistNotice}
            </span>
          )}

          {/* Action: Run Tests */}
          <button
            onClick={handleRunCode}
            disabled={isExecuting || isSubmitting}
            className="btn btn-secondary btn-sm"
            style={{ gap: '6px' }}
          >
            <Play size={12} fill="currentColor" />
            <span>{isExecuting ? 'Running...' : 'Run Tests'}</span>
          </button>

          {/* Action: Submit Solution */}
          <button
            onClick={handleSubmitCode}
            disabled={isExecuting || isSubmitting}
            className="btn btn-amber btn-sm"
            style={{ gap: '6px', fontWeight: 700 }}
          >
            <Check size={13} strokeWidth={2.5} />
            <span>{isSubmitting ? 'Evaluating...' : 'Submit Solution'}</span>
          </button>

          <button
            onClick={() => setIsFullscreen(!isFullscreen)}
            className="btn btn-icon"
            title="Toggle Fullscreen Editor"
            style={{ width: '28px', height: '28px' }}
          >
            {isFullscreen ? <Minimize2 size={13} /> : <Maximize2 size={13} />}
          </button>
        </div>
      </div>

      {/* Main Workspace Layout */}
      <div style={{ flex: 1, display: 'grid', gridTemplateColumns: '1.05fr 1.55fr', gap: '10px', minHeight: 0 }}>
        {/* Left Sub-panel: Problem Description & Invariants */}
        <div
          className="surface-card"
          style={{
            display: 'flex',
            flexDirection: 'column',
            overflow: 'hidden',
            backgroundColor: 'var(--bg-surface-primary)'
          }}
        >
          {/* Header Tabs */}
          <div
            style={{
              display: 'flex',
              gap: '4px',
              padding: '8px 12px',
              borderBottom: '1px solid var(--border-app)',
              backgroundColor: 'var(--bg-sidebar)'
            }}
          >
            {(['problem', 'examples', 'constraints', 'hints', 'provenance'] as const).map((tab) => {
              const isActive = activeTab === tab;
              return (
                <button
                  key={tab}
                  onClick={() => setActiveTab(tab)}
                  style={{
                    padding: '3px 10px',
                    borderRadius: 'var(--radius-full)',
                    fontSize: '11.5px',
                    fontWeight: isActive ? 700 : 500,
                    border: 'none',
                    cursor: 'pointer',
                    backgroundColor: isActive ? 'var(--accent-teal)' : 'transparent',
                    color: isActive ? '#061617' : 'var(--text-secondary)',
                    transition: 'all var(--transition-fast)'
                  }}
                >
                  {tab.charAt(0).toUpperCase() + tab.slice(1)}
                </button>
              );
            })}
          </div>

          {/* Problem Content */}
          <div style={{ padding: '16px 20px', overflowY: 'auto', flex: 1 }}>
            {activeTab === 'problem' && (
              <div>
                <h2 style={{ fontSize: '15px', fontWeight: 700, color: 'var(--text-main)', marginBottom: '8px' }}>
                  {currentQ.title}
                </h2>
                <div style={{ fontSize: '12.5px', lineHeight: 1.65, color: 'var(--text-secondary)', whiteSpace: 'pre-wrap', marginBottom: '16px' }}>
                  {currentQ.problem_statement || currentQ.problemStatement}
                </div>

                {hiddenCount > 0 && (
                  <div
                    style={{
                      padding: '8px 12px',
                      borderRadius: 'var(--radius-sm)',
                      backgroundColor: 'rgba(241, 163, 74, 0.08)',
                      border: '1px solid rgba(241, 163, 74, 0.25)',
                      color: 'var(--accent-ips)',
                      fontSize: '11.5px',
                      marginBottom: '14px'
                    }}
                  >
                    🔒 <strong>Evaluation Invariant:</strong> Contains {testCasesToDisplay.length} test cases ({hiddenCount} hidden test cases evaluated exclusively upon final submission).
                  </div>
                )}
              </div>
            )}

            {activeTab === 'examples' && (
              <div>
                <h4 style={{ fontSize: '11.5px', fontWeight: 700, textTransform: 'uppercase', color: 'var(--text-secondary)', marginBottom: '10px' }}>
                  Input / Output Examples:
                </h4>
                {(currentQ.examples || []).map((ex: any, idx: number) => (
                  <div
                    key={idx}
                    style={{
                      backgroundColor: 'var(--bg-surface-elevated)',
                      borderRadius: 'var(--radius-md)',
                      padding: '10px 14px',
                      marginBottom: '10px',
                      fontFamily: 'var(--font-mono)',
                      fontSize: '11.5px',
                      border: '1px solid var(--border-app)'
                    }}
                  >
                    <div><span style={{ color: 'var(--text-secondary)' }}>Input: </span><span style={{ color: 'var(--accent-teal)' }}>{ex.input}</span></div>
                    <div><span style={{ color: 'var(--text-secondary)' }}>Output: </span><span style={{ color: 'var(--accent-ips)' }}>{ex.output}</span></div>
                    {ex.explanation && (
                      <div style={{ color: 'var(--text-muted)', marginTop: '4px', fontSize: '11px' }}>
                        Explanation: {ex.explanation}
                      </div>
                    )}
                  </div>
                ))}
              </div>
            )}

            {activeTab === 'constraints' && (
              <div>
                <h4 style={{ fontSize: '11.5px', fontWeight: 700, textTransform: 'uppercase', color: 'var(--text-secondary)', marginBottom: '10px' }}>
                  Execution Constraints:
                </h4>
                <ul style={{ paddingLeft: '18px', fontSize: '12px', color: 'var(--text-secondary)', fontFamily: 'var(--font-mono)' }}>
                  {(currentQ.constraints || ['No custom constraints defined.']).map((c: string, i: number) => (
                    <li key={i} style={{ marginBottom: '6px' }}>{c}</li>
                  ))}
                  <li style={{ color: 'var(--accent-teal)', marginTop: '8px' }}>Sandbox Limit: 512 MB resident RAM</li>
                  <li style={{ color: 'var(--accent-teal)' }}>CPU Limit: 4.0s maximum wall-clock timeout</li>
                  <li style={{ color: 'var(--accent-teal)' }}>Network: Sockets strictly disabled (EPERM)</li>
                </ul>
              </div>
            )}

            {activeTab === 'hints' && (
              <div>
                <h4 style={{ fontSize: '11.5px', fontWeight: 700, textTransform: 'uppercase', color: 'var(--text-secondary)', marginBottom: '10px' }}>
                  Conceptual Hints:
                </h4>
                {(currentQ.hints || ['No hints provided for this challenge.']).map((h: string, i: number) => (
                  <div key={i} style={{ padding: '8px 12px', backgroundColor: 'var(--bg-surface-elevated)', borderRadius: 'var(--radius-sm)', marginBottom: '8px', fontSize: '12px', color: 'var(--text-main)', borderLeft: '3px solid var(--accent-ips)' }}>
                    💡 {h}
                  </div>
                ))}
              </div>
            )}

            {activeTab === 'provenance' && (
              <div>
                <h4 style={{ fontSize: '11.5px', fontWeight: 700, textTransform: 'uppercase', color: 'var(--text-secondary)', marginBottom: '10px' }}>
                  Academic Grounding Provenance:
                </h4>
                <div style={{ fontSize: '12px', color: 'var(--text-secondary)', display: 'flex', flexDirection: 'column', gap: '8px' }}>
                  <div><strong>Question ID:</strong> <code>{currentQ.id}</code></div>
                  <div><strong>Provenance:</strong> <span className="badge badge-web">{currentQ.provenance || 'ai_generated'}</span></div>
                  <div><strong>Origin:</strong> <span className="badge badge-ips">{currentQ.question_origin || 'local_template'}</span></div>
                  <div><strong>Verification Status:</strong> <span className="badge badge-teal">{currentQ.verification_status || 'verified'}</span></div>
                  {currentQ.grounding_provenance && (
                    <div style={{ marginTop: '8px', padding: '10px', backgroundColor: 'var(--bg-surface-elevated)', borderRadius: 'var(--radius-sm)', fontSize: '11px', fontFamily: 'var(--font-mono)' }}>
                      <div>Source: {currentQ.grounding_provenance.source_filename || 'Curriculum Material'}</div>
                      <div>Pages: {JSON.stringify(currentQ.grounding_provenance.source_pages || [])}</div>
                      <div>Provider: {currentQ.grounding_provenance.generation_provider} ({currentQ.grounding_provenance.generation_model})</div>
                    </div>
                  )}
                </div>
              </div>
            )}
          </div>
        </div>

        {/* Right Sub-panel: Editor & Isolated Test Output */}
        <div
          className="surface-card"
          style={{
            display: 'flex',
            flexDirection: 'column',
            overflow: 'hidden',
            backgroundColor: 'var(--bg-surface-primary)'
          }}
        >
          {/* Editor Title Bar */}
          <div
            style={{
              display: 'flex',
              alignItems: 'center',
              justifyContent: 'space-between',
              padding: '6px 14px',
              borderBottom: '1px solid var(--border-app)',
              backgroundColor: 'var(--bg-sidebar)'
            }}
          >
            <div style={{ display: 'flex', alignItems: 'center', gap: '8px', fontSize: '12px', fontFamily: 'var(--font-mono)' }}>
              <Code2 size={14} color="var(--accent-ips)" />
              <span style={{ color: 'var(--text-main)', fontWeight: 600 }}>
                {activeSubject === 'ips' ? 'Solution.java' : 'solution.js'}
              </span>
              <span style={{ color: 'var(--text-dim)', fontSize: '11px' }}>
                ({executionLanguage === 'java' ? 'Java 21 OpenJDK' : 'Node.js 26'})
              </span>
            </div>

            <button
              onClick={handleResetStarterCode}
              className="btn btn-outline btn-sm"
              title="Reset editor to question starter template"
              style={{ padding: '2px 8px', fontSize: '11px' }}
            >
              <RotateCcw size={11} />
              <span>Reset Starter</span>
            </button>
          </div>

          {/* Code Textarea Buffer */}
          <div style={{ flex: 1.3, display: 'flex', overflow: 'hidden', backgroundColor: 'var(--bg-app)' }}>
            <div
              style={{
                width: '36px',
                backgroundColor: 'var(--bg-sidebar)',
                borderRight: '1px solid var(--border-app)',
                padding: '12px 6px',
                textAlign: 'right',
                fontFamily: 'var(--font-mono)',
                fontSize: '12px',
                lineHeight: '20px',
                color: 'var(--text-dim)',
                userSelect: 'none'
              }}
            >
              {Array.from({ length: Math.max(12, code.split('\n').length) }, (_, i) => (
                <div key={i}>{i + 1}</div>
              ))}
            </div>

            <div style={{ position: 'relative', flex: 1, height: '100%', overflow: 'hidden' }}>
              <pre
                aria-hidden="true"
                style={{
                  margin: 0,
                  padding: '12px 16px',
                  position: 'absolute',
                  inset: 0,
                  pointerEvents: 'none',
                  fontFamily: 'var(--font-mono)',
                  fontSize: '12.5px',
                  lineHeight: '20px',
                  whiteSpace: 'pre',
                  overflow: 'hidden',
                  color: 'var(--text-main)',
                  boxSizing: 'border-box'
                }}
                dangerouslySetInnerHTML={{ __html: highlightCode(code, executionLanguage) }}
              />
              <textarea
                value={code}
                onChange={(e) => setCode(e.target.value)}
                spellCheck={false}
                style={{
                  margin: 0,
                  padding: '12px 16px',
                  position: 'absolute',
                  inset: 0,
                  width: '100%',
                  height: '100%',
                  fontFamily: 'var(--font-mono)',
                  fontSize: '12.5px',
                  lineHeight: '20px',
                  whiteSpace: 'pre',
                  color: 'transparent',
                  caretColor: 'var(--accent-teal)',
                  backgroundColor: 'transparent',
                  border: 'none',
                  outline: 'none',
                  resize: 'none',
                  overflow: 'auto',
                  boxSizing: 'border-box',
                  zIndex: 1
                }}
              />
            </div>
          </div>

          {/* Bottom Test Execution Panel */}
          <div
            style={{
              flex: 1.1,
              borderTop: '1px solid var(--border-app)',
              backgroundColor: 'var(--bg-surface-elevated)',
              display: 'flex',
              flexDirection: 'column',
              minHeight: '180px'
            }}
          >
            {/* Panel Tabs & Status Header */}
            <div
              style={{
                display: 'flex',
                alignItems: 'center',
                justifyContent: 'space-between',
                padding: '5px 12px',
                borderBottom: '1px solid var(--border-app)',
                backgroundColor: 'var(--bg-surface-primary)'
              }}
            >
              <div style={{ display: 'flex', gap: '8px' }}>
                <button
                  onClick={() => setActiveOutputTab('tests')}
                  style={{
                    fontSize: '11.5px',
                    fontWeight: activeOutputTab === 'tests' ? 700 : 500,
                    color: activeOutputTab === 'tests' ? 'var(--accent-teal)' : 'var(--text-secondary)',
                    border: 'none',
                    background: 'none',
                    cursor: 'pointer'
                  }}
                >
                  Test Results ({testCasesToDisplay.length})
                </button>

                <button
                  onClick={() => setActiveOutputTab('custom')}
                  style={{
                    fontSize: '11.5px',
                    fontWeight: activeOutputTab === 'custom' ? 700 : 500,
                    color: activeOutputTab === 'custom' ? 'var(--accent-teal)' : 'var(--text-secondary)',
                    border: 'none',
                    background: 'none',
                    cursor: 'pointer'
                  }}
                >
                  Custom Test
                </button>

                {(evaluationReport?.compilation_error || evaluationReport?.runtime_error) && (
                  <button
                    onClick={() => setActiveOutputTab('errors')}
                    style={{
                      fontSize: '11.5px',
                      fontWeight: activeOutputTab === 'errors' ? 700 : 500,
                      color: 'var(--status-danger)',
                      border: 'none',
                      background: 'none',
                      cursor: 'pointer',
                      display: 'flex',
                      alignItems: 'center',
                      gap: '4px'
                    }}
                  >
                    <AlertCircle size={12} />
                    <span>Diagnostics</span>
                  </button>
                )}

                <button
                  onClick={() => setActiveOutputTab('history')}
                  style={{
                    fontSize: '11.5px',
                    fontWeight: activeOutputTab === 'history' ? 700 : 500,
                    color: activeOutputTab === 'history' ? 'var(--accent-teal)' : 'var(--text-secondary)',
                    border: 'none',
                    background: 'none',
                    cursor: 'pointer',
                    display: 'flex',
                    alignItems: 'center',
                    gap: '4px'
                  }}
                >
                  <History size={12} />
                  <span>Attempts ({attemptsHistory.length})</span>
                </button>
              </div>

              {/* Status Indicator */}
              <div style={{ display: 'flex', alignItems: 'center', gap: '10px', fontSize: '11.5px', fontFamily: 'var(--font-mono)' }}>
                {evaluationReport && (
                  <>
                    <span style={{ color: 'var(--text-dim)' }}>
                      Runtime: <strong style={{ color: 'var(--text-main)' }}>{evaluationReport.total_runtime_ms} ms</strong>
                    </span>
                    <span style={{ color: 'var(--text-dim)' }}>
                      Memory: <strong style={{ color: 'var(--text-main)' }}>{evaluationReport.peak_memory_mb} MB</strong>
                    </span>
                    <span
                      style={{
                        color: evaluationReport.is_correct ? 'var(--status-success)' : 'var(--status-danger)',
                        fontWeight: 700
                      }}
                    >
                      {evaluationReport.passed_count}/{evaluationReport.total_count} Passed
                    </span>
                  </>
                )}
              </div>
            </div>

            {/* Tab Body */}
            <div style={{ padding: '8px 12px', overflowY: 'auto', flex: 1, display: 'flex', flexDirection: 'column', gap: '6px' }}>
              {activeOutputTab === 'tests' && (
                <>
                  {/* Submission banner if submitted */}
                  {submissionResult && (
                    <div
                      style={{
                        padding: '8px 12px',
                        borderRadius: 'var(--radius-sm)',
                        backgroundColor: submissionResult.is_correct ? 'rgba(66, 189, 134, 0.12)' : 'rgba(235, 87, 87, 0.12)',
                        border: `1px solid ${submissionResult.is_correct ? 'var(--status-success)' : 'var(--status-danger)'}`,
                        display: 'flex',
                        alignItems: 'center',
                        justifyContent: 'space-between',
                        fontSize: '12px'
                      }}
                    >
                      <div style={{ display: 'flex', alignItems: 'center', gap: '8px' }}>
                        {submissionResult.is_correct ? (
                          <CheckCircle2 size={16} color="var(--status-success)" />
                        ) : (
                          <XCircle size={16} color="var(--status-danger)" />
                        )}
                        <span style={{ fontWeight: 700, color: submissionResult.is_correct ? 'var(--status-success)' : 'var(--status-danger)' }}>
                          {submissionResult.is_correct ? 'Solution Accepted!' : 'Submission Failed (Needs Revision)'}
                        </span>
                      </div>
                      <span style={{ fontFamily: 'var(--font-mono)', fontWeight: 700 }}>
                        Score: {submissionResult.score_percent}% ({submissionResult.passed_test_cases}/{submissionResult.total_test_cases} passed)
                      </span>
                    </div>
                  )}

                  {/* Render test cases results or specs */}
                  {evaluationReport && evaluationReport.test_results.length > 0 ? (
                    evaluationReport.test_results.map((tr) => (
                      <div
                        key={tr.case_index}
                        style={{
                          backgroundColor: 'var(--bg-surface-primary)',
                          borderRadius: 'var(--radius-sm)',
                          padding: '6px 10px',
                          display: 'flex',
                          alignItems: 'center',
                          justifyContent: 'space-between',
                          fontFamily: 'var(--font-mono)',
                          fontSize: '11px',
                          border: '1px solid var(--border-app)'
                        }}
                      >
                        <div style={{ display: 'flex', gap: '14px', alignItems: 'center' }}>
                          <span style={{ color: 'var(--accent-teal)', fontWeight: 600 }}>
                            {tr.is_hidden ? '🔒 Hidden Case' : `Case ${tr.case_index}`}
                          </span>
                          <span style={{ color: 'var(--text-main)' }}>Input: {tr.input}</span>
                          <span style={{ color: 'var(--text-secondary)' }}>Expected: {tr.expected_output}</span>
                          {tr.actual_output && (
                            <span style={{ color: tr.passed ? 'var(--accent-ips)' : 'var(--status-danger)' }}>
                              Got: {tr.actual_output}
                            </span>
                          )}
                        </div>

                        <div style={{ display: 'flex', alignItems: 'center', gap: '8px' }}>
                          <span style={{ color: 'var(--text-dim)', fontSize: '10px' }}>{tr.runtime_ms}ms</span>
                          <span style={{ color: tr.passed ? 'var(--status-success)' : 'var(--status-danger)', fontWeight: 700 }}>
                            {tr.passed ? '✓ Passed' : '✗ Failed'}
                          </span>
                        </div>
                      </div>
                    ))
                  ) : (
                    // Default test cases display before run
                    testCasesToDisplay.map((tc: any, idx: number) => (
                      <div
                        key={idx}
                        style={{
                          backgroundColor: 'var(--bg-surface-primary)',
                          borderRadius: 'var(--radius-sm)',
                          padding: '6px 10px',
                          display: 'flex',
                          alignItems: 'center',
                          justifyContent: 'space-between',
                          fontFamily: 'var(--font-mono)',
                          fontSize: '11px',
                          border: '1px solid var(--border-app)'
                        }}
                      >
                        <div style={{ display: 'flex', gap: '14px' }}>
                          <span style={{ color: 'var(--accent-teal)', fontWeight: 600 }}>
                            {tc.is_hidden ? '🔒 Hidden Test Case' : `Case ${idx + 1}`}
                          </span>
                          <span style={{ color: 'var(--text-main)' }}>Input: {tc.input}</span>
                          <span style={{ color: 'var(--text-secondary)' }}>Output: {tc.expected_output || tc.expectedOutput}</span>
                        </div>
                        <span style={{ color: 'var(--text-dim)' }}>Ready to run</span>
                      </div>
                    ))
                  )}
                </>
              )}

              {activeOutputTab === 'custom' && (
                <div style={{ display: 'flex', flexDirection: 'column', gap: '8px' }}>
                  <div style={{ fontSize: '11.5px', color: 'var(--text-secondary)' }}>
                    Test your solution with custom inputs (e.g. <code>[10, 20, 30]</code> or <code>"hello"</code>):
                  </div>
                  <input
                    type="text"
                    value={customTestInput}
                    onChange={(e) => setCustomTestInput(e.target.value)}
                    placeholder="Enter custom test input here..."
                    style={{
                      padding: '8px 12px',
                      backgroundColor: 'var(--bg-surface-primary)',
                      border: '1px solid var(--border-app)',
                      borderRadius: 'var(--radius-sm)',
                      color: 'var(--text-main)',
                      fontFamily: 'var(--font-mono)',
                      fontSize: '12px',
                      outline: 'none'
                    }}
                  />
                  <button onClick={handleRunCode} className="btn btn-secondary btn-sm" style={{ alignSelf: 'flex-start' }}>
                    <Play size={11} />
                    <span>Run on Custom Input</span>
                  </button>
                </div>
              )}

              {activeOutputTab === 'errors' && (
                <div
                  style={{
                    backgroundColor: '#0a0d12',
                    border: '1px solid rgba(235, 87, 87, 0.3)',
                    borderRadius: 'var(--radius-sm)',
                    padding: '10px 14px',
                    fontFamily: 'var(--font-mono)',
                    fontSize: '11.5px',
                    lineHeight: 1.5,
                    color: '#f87171',
                    whiteSpace: 'pre-wrap'
                  }}
                >
                  <div style={{ display: 'flex', alignItems: 'center', gap: '6px', marginBottom: '6px', color: 'var(--status-danger)', fontWeight: 700 }}>
                    <Terminal size={13} />
                    <span>{evaluationReport?.compilation_error ? 'Compilation Diagnostics' : 'Runtime Diagnostics'}</span>
                  </div>
                  {evaluationReport?.compilation_error || evaluationReport?.runtime_error || 'No errors reported.'}
                </div>
              )}

              {activeOutputTab === 'history' && (
                <div style={{ display: 'flex', flexDirection: 'column', gap: '6px' }}>
                  {attemptsHistory.length === 0 ? (
                    <div style={{ fontSize: '11.5px', color: 'var(--text-dim)', textAlign: 'center', padding: '16px' }}>
                      No practice attempts recorded yet for this question.
                    </div>
                  ) : (
                    attemptsHistory.map((att) => (
                      <div
                        key={att.id}
                        style={{
                          backgroundColor: 'var(--bg-surface-primary)',
                          borderRadius: 'var(--radius-sm)',
                          padding: '6px 12px',
                          display: 'flex',
                          alignItems: 'center',
                          justifyContent: 'space-between',
                          fontFamily: 'var(--font-mono)',
                          fontSize: '11px',
                          border: '1px solid var(--border-app)'
                        }}
                      >
                        <div style={{ display: 'flex', gap: '12px' }}>
                          <span style={{ color: att.is_correct ? 'var(--status-success)' : 'var(--status-danger)', fontWeight: 700 }}>
                            {att.is_correct ? '✓ Accepted' : '✗ Failed'} ({att.score_percent}%)
                          </span>
                          <span style={{ color: 'var(--text-dim)' }}>
                            {att.passed_test_cases}/{att.total_test_cases} Cases
                          </span>
                          <span style={{ color: 'var(--text-dim)' }}>{att.runtime_ms} ms</span>
                        </div>
                        <span style={{ color: 'var(--text-subtle)', fontSize: '10px' }}>
                          {att.attempted_at ? new Date(att.attempted_at).toLocaleTimeString() : ''}
                        </span>
                      </div>
                    ))
                  )}
                </div>
              )}
            </div>
          </div>
        </div>
      </div>
    </div>
  );
};
