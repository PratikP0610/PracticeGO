import React, { useState, useEffect, useRef } from 'react';
import { Play, Pause, Square, Clock, X, Check } from 'lucide-react';
import { api, StudySession } from '../../services/api';

export const StudySessionTimer: React.FC = () => {
  const [session, setSession] = useState<StudySession | null>(null);
  const [activeSeconds, setActiveSeconds] = useState<number>(0);
  const [pausedSeconds, setPausedSeconds] = useState<number>(0);
  const [isPaused, setIsPaused] = useState<boolean>(false);
  const [showCompleteModal, setShowCompleteModal] = useState<boolean>(false);
  const [reflection, setReflection] = useState<string>('');
  const [questionsAttempted, setQuestionsAttempted] = useState<number>(0);
  const [questionsPassed, setQuestionsPassed] = useState<number>(0);
  const [selectedSubject, setSelectedSubject] = useState<string>('ips');
  const [showStartModal, setShowStartModal] = useState<boolean>(false);
  const [sessionNotes, setSessionNotes] = useState<string>('');

  const timerRef = useRef<NodeJS.Timeout | null>(null);

  // Load existing active/paused session on mount
  useEffect(() => {
    let mounted = true;
    api.getActiveStudySession().then((active) => {
      if (!mounted) return;
      if (active) {
        setSession(active);
        setActiveSeconds(active.active_duration_seconds || 0);
        setPausedSeconds(active.paused_duration_seconds || 0);
        setIsPaused(active.status === 'paused');
      }
    });
    return () => {
      mounted = false;
    };
  }, []);

  // Timer interval
  useEffect(() => {
    if (!session) {
      if (timerRef.current) clearInterval(timerRef.current);
      return;
    }

    if (timerRef.current) clearInterval(timerRef.current);

    timerRef.current = setInterval(() => {
      if (isPaused) {
        setPausedSeconds((p) => p + 1);
      } else {
        setActiveSeconds((s) => s + 1);
      }
    }, 1000);

    return () => {
      if (timerRef.current) clearInterval(timerRef.current);
    };
  }, [session, isPaused]);

  // Window visibility change handling (study session awareness)
  useEffect(() => {
    let hiddenAt: number | null = null;

    const handleVisibility = () => {
      if (document.hidden) {
        hiddenAt = Date.now();
      } else if (hiddenAt && session && !isPaused) {
        // App returned to foreground
        const elapsedInactiveSeconds = Math.floor((Date.now() - hiddenAt) / 1000);
        // If inactive for more than 5 minutes away from window, alert or track
        if (elapsedInactiveSeconds > 300) {
          console.info(`[PracticeGO Tracker] Inactive for ${elapsedInactiveSeconds}s.`);
        }
        hiddenAt = null;
      }
    };

    document.addEventListener('visibilitychange', handleVisibility);
    return () => document.removeEventListener('visibilitychange', handleVisibility);
  }, [session, isPaused]);

  const handleStart = async () => {
    const newSession = await api.startStudySession({
      subject_id: selectedSubject,
      notes: sessionNotes || undefined
    });
    if (newSession) {
      setSession(newSession);
      setActiveSeconds(0);
      setPausedSeconds(0);
      setIsPaused(false);
      setShowStartModal(false);
      setSessionNotes('');
    }
  };

  const handlePause = async () => {
    if (!session) return;
    setIsPaused(true);
    await api.pauseStudySession(session.id, activeSeconds);
  };

  const handleResume = async () => {
    if (!session) return;
    setIsPaused(false);
    await api.resumeStudySession(session.id, pausedSeconds);
  };

  const handleComplete = async () => {
    if (!session) return;
    const res = await api.completeStudySession(session.id, {
      active_duration_seconds: activeSeconds,
      paused_duration_seconds: pausedSeconds,
      questions_attempted: questionsAttempted,
      questions_passed: questionsPassed,
      questions_failed: Math.max(0, questionsAttempted - questionsPassed),
      reflection: reflection.trim() || undefined
    });
    if (res) {
      setSession(null);
      setShowCompleteModal(false);
      setActiveSeconds(0);
      setPausedSeconds(0);
      setReflection('');
      setQuestionsAttempted(0);
      setQuestionsPassed(0);
    }
  };

  const handleAbandon = async () => {
    if (!session) return;
    if (confirm('Abandon this active study session without saving progress?')) {
      await api.abandonStudySession(session.id);
      setSession(null);
      setActiveSeconds(0);
      setPausedSeconds(0);
      setIsPaused(false);
    }
  };

  const formatTime = (secs: number) => {
    const m = Math.floor(secs / 60);
    const s = secs % 60;
    const h = Math.floor(m / 60);
    if (h > 0) {
      return `${h}:${String(m % 60).padStart(2, '0')}:${String(s).padStart(2, '0')}`;
    }
    return `${String(m).padStart(2, '0')}:${String(s).padStart(2, '0')}`;
  };

  return (
    <>
      <div style={{ display: 'flex', alignItems: 'center', gap: '8px' }}>
        {!session ? (
          <button
            onClick={() => setShowStartModal(true)}
            style={{
              display: 'flex',
              alignItems: 'center',
              gap: '6px',
              backgroundColor: 'var(--bg-surface-elevated)',
              border: '1px solid var(--border-app)',
              borderRadius: 'var(--radius-full)',
              padding: '5px 12px',
              fontSize: '11px',
              fontWeight: 600,
              color: 'var(--accent-teal)',
              cursor: 'pointer',
              transition: 'all 0.15s ease'
            }}
            title="Start focused study session"
          >
            <Clock size={12} color="var(--accent-teal)" />
            <span>Track Study</span>
          </button>
        ) : (
          <div
            style={{
              display: 'flex',
              alignItems: 'center',
              gap: '8px',
              backgroundColor: isPaused ? 'rgba(233, 154, 61, 0.12)' : 'rgba(38, 166, 154, 0.12)',
              border: `1px solid ${isPaused ? 'var(--accent-ips)' : 'var(--accent-teal)'}`,
              borderRadius: 'var(--radius-full)',
              padding: '4px 10px',
              fontSize: '11px'
            }}
          >
            <div
              style={{
                width: '6px',
                height: '6px',
                borderRadius: '50%',
                backgroundColor: isPaused ? 'var(--accent-ips)' : 'var(--accent-teal)',
                animation: isPaused ? 'none' : 'blink 1.5s infinite'
              }}
            />
            <span
              style={{
                fontFamily: 'var(--font-mono)',
                fontWeight: 700,
                color: isPaused ? 'var(--accent-ips)' : 'var(--accent-teal)',
                fontSize: '11.5px'
              }}
            >
              {formatTime(activeSeconds)}
            </span>
            {session.subject_id && (
              <span style={{ color: 'var(--text-subtle)', textTransform: 'uppercase', fontSize: '9px', fontWeight: 700 }}>
                {session.subject_id}
              </span>
            )}

            {/* Action buttons */}
            {isPaused ? (
              <button
                onClick={handleResume}
                title="Resume session"
                style={{
                  background: 'none',
                  border: 'none',
                  color: 'var(--accent-teal)',
                  cursor: 'pointer',
                  display: 'flex',
                  alignItems: 'center',
                  padding: '2px'
                }}
              >
                <Play size={11} fill="currentColor" />
              </button>
            ) : (
              <button
                onClick={handlePause}
                title="Pause session"
                style={{
                  background: 'none',
                  border: 'none',
                  color: 'var(--accent-ips)',
                  cursor: 'pointer',
                  display: 'flex',
                  alignItems: 'center',
                  padding: '2px'
                }}
              >
                <Pause size={11} fill="currentColor" />
              </button>
            )}

            <button
              onClick={() => setShowCompleteModal(true)}
              title="Finish & review session"
              style={{
                background: 'none',
                border: 'none',
                color: 'var(--status-success)',
                cursor: 'pointer',
                display: 'flex',
                alignItems: 'center',
                padding: '2px'
              }}
            >
              <Square size={10} fill="currentColor" />
            </button>
          </div>
        )}
      </div>

      {/* Start Modal */}
      {showStartModal && (
        <div
          style={{
            position: 'fixed',
            inset: 0,
            backgroundColor: 'rgba(0, 0, 0, 0.75)',
            zIndex: 9999,
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'center',
            backdropFilter: 'blur(3px)'
          }}
        >
          <div
            className="surface-card"
            style={{
              width: '380px',
              padding: '20px',
              borderRadius: 'var(--radius-lg)',
              border: '1px solid var(--border-bright)'
            }}
          >
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '14px' }}>
              <h3 style={{ fontSize: '14px', fontWeight: 700, color: 'var(--text-main)' }}>
                Start Study Session
              </h3>
              <button
                onClick={() => setShowStartModal(false)}
                style={{ background: 'none', border: 'none', color: 'var(--text-secondary)', cursor: 'pointer' }}
              >
                <X size={16} />
              </button>
            </div>

            <div style={{ marginBottom: '12px' }}>
              <label style={{ display: 'block', fontSize: '11px', color: 'var(--text-secondary)', marginBottom: '5px' }}>
                Subject Focus
              </label>
              <select
                value={selectedSubject}
                onChange={(e) => setSelectedSubject(e.target.value)}
                style={{
                  width: '100%',
                  backgroundColor: 'var(--bg-surface-elevated)',
                  border: '1px solid var(--border-app)',
                  borderRadius: 'var(--radius-md)',
                  padding: '8px 10px',
                  color: 'var(--text-main)',
                  fontSize: '12px'
                }}
              >
                <option value="ips">IPS — Java Programming</option>
                <option value="webdev">Web Development — JavaScript</option>
                <option value="maths">Discrete Mathematics</option>
              </select>
            </div>

            <div style={{ marginBottom: '16px' }}>
              <label style={{ display: 'block', fontSize: '11px', color: 'var(--text-secondary)', marginBottom: '5px' }}>
                Session Goal / Notes (optional)
              </label>
              <input
                type="text"
                placeholder="e.g. Master Binary Search Trees & Recurrences"
                value={sessionNotes}
                onChange={(e) => setSessionNotes(e.target.value)}
                style={{
                  width: '100%',
                  backgroundColor: 'var(--bg-surface-elevated)',
                  border: '1px solid var(--border-app)',
                  borderRadius: 'var(--radius-md)',
                  padding: '8px 10px',
                  color: 'var(--text-main)',
                  fontSize: '12px',
                  boxSizing: 'border-box'
                }}
              />
            </div>

            <div style={{ display: 'flex', justifyContent: 'flex-end', gap: '10px' }}>
              <button
                onClick={() => setShowStartModal(false)}
                className="btn-secondary"
                style={{ padding: '6px 14px', fontSize: '11.5px' }}
              >
                Cancel
              </button>
              <button
                onClick={handleStart}
                className="btn-primary"
                style={{
                  padding: '6px 16px',
                  fontSize: '11.5px',
                  display: 'flex',
                  alignItems: 'center',
                  gap: '6px'
                }}
              >
                <Play size={12} fill="currentColor" />
                <span>Begin Tracking</span>
              </button>
            </div>
          </div>
        </div>
      )}

      {/* Complete Modal */}
      {showCompleteModal && (
        <div
          style={{
            position: 'fixed',
            inset: 0,
            backgroundColor: 'rgba(0, 0, 0, 0.75)',
            zIndex: 9999,
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'center',
            backdropFilter: 'blur(3px)'
          }}
        >
          <div
            className="surface-card"
            style={{
              width: '420px',
              padding: '20px',
              borderRadius: 'var(--radius-lg)',
              border: '1px solid var(--border-bright)'
            }}
          >
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '14px' }}>
              <h3 style={{ fontSize: '14px', fontWeight: 700, color: 'var(--text-main)' }}>
                Complete Study Session
              </h3>
              <button
                onClick={() => setShowCompleteModal(false)}
                style={{ background: 'none', border: 'none', color: 'var(--text-secondary)', cursor: 'pointer' }}
              >
                <X size={16} />
              </button>
            </div>

            <div
              style={{
                backgroundColor: 'var(--bg-surface-elevated)',
                padding: '10px 14px',
                borderRadius: 'var(--radius-md)',
                marginBottom: '14px',
                display: 'flex',
                justifyContent: 'space-around',
                fontSize: '12px'
              }}
            >
              <div>
                <span style={{ color: 'var(--text-subtle)', display: 'block', fontSize: '10px' }}>ACTIVE TIME</span>
                <span style={{ fontWeight: 700, fontFamily: 'var(--font-mono)', color: 'var(--accent-teal)' }}>
                  {formatTime(activeSeconds)}
                </span>
              </div>
              <div>
                <span style={{ color: 'var(--text-subtle)', display: 'block', fontSize: '10px' }}>PAUSED TIME</span>
                <span style={{ fontWeight: 700, fontFamily: 'var(--font-mono)', color: 'var(--text-secondary)' }}>
                  {formatTime(pausedSeconds)}
                </span>
              </div>
            </div>

            <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: '10px', marginBottom: '12px' }}>
              <div>
                <label style={{ display: 'block', fontSize: '11px', color: 'var(--text-secondary)', marginBottom: '5px' }}>
                  Questions Attempted
                </label>
                <input
                  type="number"
                  min="0"
                  value={questionsAttempted}
                  onChange={(e) => setQuestionsAttempted(parseInt(e.target.value) || 0)}
                  style={{
                    width: '100%',
                    backgroundColor: 'var(--bg-surface-elevated)',
                    border: '1px solid var(--border-app)',
                    borderRadius: 'var(--radius-md)',
                    padding: '6px 10px',
                    color: 'var(--text-main)',
                    fontSize: '12px',
                    boxSizing: 'border-box'
                  }}
                />
              </div>
              <div>
                <label style={{ display: 'block', fontSize: '11px', color: 'var(--text-secondary)', marginBottom: '5px' }}>
                  Questions Passed
                </label>
                <input
                  type="number"
                  min="0"
                  value={questionsPassed}
                  onChange={(e) => setQuestionsPassed(parseInt(e.target.value) || 0)}
                  style={{
                    width: '100%',
                    backgroundColor: 'var(--bg-surface-elevated)',
                    border: '1px solid var(--border-app)',
                    borderRadius: 'var(--radius-md)',
                    padding: '6px 10px',
                    color: 'var(--text-main)',
                    fontSize: '12px',
                    boxSizing: 'border-box'
                  }}
                />
              </div>
            </div>

            <div style={{ marginBottom: '16px' }}>
              <label style={{ display: 'block', fontSize: '11px', color: 'var(--text-secondary)', marginBottom: '5px' }}>
                Reflection / Key Learnings (optional)
              </label>
              <textarea
                rows={2}
                placeholder="What concepts clicked? What needs more revision?"
                value={reflection}
                onChange={(e) => setReflection(e.target.value)}
                style={{
                  width: '100%',
                  backgroundColor: 'var(--bg-surface-elevated)',
                  border: '1px solid var(--border-app)',
                  borderRadius: 'var(--radius-md)',
                  padding: '8px 10px',
                  color: 'var(--text-main)',
                  fontSize: '11.5px',
                  resize: 'none',
                  boxSizing: 'border-box'
                }}
              />
            </div>

            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
              <button
                onClick={handleAbandon}
                style={{
                  background: 'none',
                  border: 'none',
                  color: 'var(--status-error)',
                  fontSize: '11px',
                  cursor: 'pointer'
                }}
              >
                Abandon Session
              </button>
              <div style={{ display: 'flex', gap: '8px' }}>
                <button
                  onClick={() => setShowCompleteModal(false)}
                  className="btn-secondary"
                  style={{ padding: '6px 12px', fontSize: '11.5px' }}
                >
                  Cancel
                </button>
                <button
                  onClick={handleComplete}
                  className="btn-primary"
                  style={{
                    padding: '6px 14px',
                    fontSize: '11.5px',
                    display: 'flex',
                    alignItems: 'center',
                    gap: '5px'
                  }}
                >
                  <Check size={13} />
                  <span>Save Record</span>
                </button>
              </div>
            </div>
          </div>
        </div>
      )}
    </>
  );
};

