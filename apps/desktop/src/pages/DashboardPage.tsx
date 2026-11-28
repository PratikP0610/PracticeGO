import React, { useEffect, useState } from 'react';
import { HeroQuoteBanner } from '../components/dashboard/HeroQuoteBanner';
import { TodayTargetCard } from '../components/dashboard/TodayTargetCard';
import { SubjectCard } from '../components/dashboard/SubjectCard';
import { QuickActionsCard } from '../components/dashboard/QuickActionsCard';
import { INITIAL_SUBJECTS, INITIAL_DAILY_TARGET } from '../data/seedData';
import { NavPage, SubjectId, SubjectMeta, DailyTargetState } from '../types';
import { CheckCircle2, Clock, ShieldCheck, ArrowRight, Code2, Sigma, Globe } from 'lucide-react';
import { api, DashboardSummaryData } from '../services/api';

interface DashboardPageProps {
  onNavigate: (page: NavPage) => void;
  onSelectSubject: (subjectId: SubjectId) => void;
}

export const DashboardPage: React.FC<DashboardPageProps> = ({ onNavigate, onSelectSubject }) => {
  const [subjects, setSubjects] = useState<SubjectMeta[]>(INITIAL_SUBJECTS);
  const [dailyTarget, setDailyTarget] = useState<DailyTargetState>(INITIAL_DAILY_TARGET);
  const [quote, setQuote] = useState<{ text: string; author: string; tag?: string } | undefined>(undefined);
  const [freeTier, setFreeTier] = useState({
    model: 'Gemini 3.8 Flash',
    requestsRemaining: 20,
    requestsLimit: 20
  });

  const [recentAttempts, setRecentAttempts] = useState<Array<{
    id: string;
    title: string;
    subject: string;
    topic: string;
    result: string;
    time: string;
    accentColor: string;
    icon: typeof Code2;
  }>>([
    {
      id: 'att-1',
      title: 'Q4. Majority Element',
      subject: 'IPS — Java',
      topic: 'Arrays',
      result: '3/3 Passed',
      time: '3 mins ago',
      accentColor: 'var(--accent-ips)',
      icon: Code2
    },
    {
      id: 'att-2',
      title: 'Q7. Roots of Quadratic Equation',
      subject: 'Mathematics',
      topic: 'Algebra',
      result: 'Option B Correct',
      time: '45 mins ago',
      accentColor: 'var(--accent-maths)',
      icon: Sigma
    },
    {
      id: 'att-3',
      title: 'Q2. Scope & Closures in JS',
      subject: 'Web Development',
      topic: 'Functions',
      result: '4/4 Passed',
      time: 'Yesterday',
      accentColor: 'var(--accent-web)',
      icon: Globe
    }
  ]);

  useEffect(() => {
    let mounted = true;

    async function loadSummary() {
      try {
        const data: DashboardSummaryData | null = await api.getDashboardSummary();
        if (!mounted || !data) return;

        // Map subjects
        if (data.subjects && data.subjects.length > 0) {
          const updated = INITIAL_SUBJECTS.map((initSub) => {
            const found = data.subjects.find((s) => s.id === initSub.id);
            if (!found) return initSub;
            return {
              ...initSub,
              name: found.name,
              subtitle: found.subtitle,
              accentColor: found.accent_color || initSub.accentColor,
              totalQuestions: (found.total_questions && found.total_questions > 10) ? found.total_questions : initSub.totalQuestions,
              completedQuestions: (found.total_questions && found.total_questions > 10) ? found.completed_questions : initSub.completedQuestions,
              progressPercent: (found.total_questions && found.total_questions > 10) ? found.progress_percent : initSub.progressPercent,
              accuracyPercent: found.accuracy_percent > 0 ? found.accuracy_percent : initSub.accuracyPercent
            };
          });
          setSubjects(updated);
        }

        // Map daily target
        if (data.daily_target) {
          setDailyTarget({
            targetCount: data.daily_target.target_count,
            completedCount: data.daily_target.completed_count,
            tasks: data.daily_target.tasks.map((t) => ({
              id: t.id,
              title: t.title,
              isCompleted: t.is_completed
            }))
          });
        }

        // Map quote
        if (data.quote) {
          setQuote({
            text: data.quote.text,
            author: data.quote.author,
            tag: data.quote.tag
          });
        }

        // Map free tier status
        if (data.free_tier_status) {
          setFreeTier({
            model: data.free_tier_status.model === 'gemini-3.8-flash' ? 'Gemini 3.8 Flash' : data.free_tier_status.model,
            requestsRemaining: data.free_tier_status.requests_remaining,
            requestsLimit: data.free_tier_status.requests_limit_daily
          });
        }

        // Map recent attempts if any exist in the database
        if (data.recent_attempts && data.recent_attempts.length > 0) {
          const mappedAttempts = data.recent_attempts.slice(0, 3).map((att) => {
            let icon = Code2;
            let color = 'var(--accent-ips)';
            let subName = 'IPS — Java';

            if (att.subject_id === 'maths') {
              icon = Sigma;
              color = 'var(--accent-maths)';
              subName = 'Mathematics';
            } else if (att.subject_id === 'webdev') {
              icon = Globe;
              color = 'var(--accent-web)';
              subName = 'Web Development';
            }

            const resultText = att.attempt_type === 'mcq'
              ? (att.is_correct ? `Option ${att.selected_option_id} Correct` : `Option ${att.selected_option_id} Incorrect`)
              : `${att.passed_test_cases}/${att.total_test_cases} Passed`;

            return {
              id: att.id,
              title: att.question_title || 'Practice Exercise',
              subject: att.subject_name || subName,
              topic: 'Core Practice',
              result: resultText,
              time: 'Just now',
              accentColor: color,
              icon
            };
          });
          setRecentAttempts(mappedAttempts);
        }
      } catch (err) {
        console.warn('Dashboard summary fetch failed, using local cache:', err);
      }
    }

    loadSummary();
    return () => {
      mounted = false;
    };
  }, []);

  return (
    <div
      style={{
        padding: '18px 24px',
        display: 'flex',
        flexDirection: 'column',
        gap: '16px',
        overflowY: 'auto',
        height: 'calc(100vh - var(--header-height))',
        backgroundColor: 'var(--bg-app)'
      }}
    >
      {/* Top Row: Hero Quote Banner + Today's Target Card */}
      <div
        style={{
          display: 'grid',
          gridTemplateColumns: 'minmax(0, 1.9fr) minmax(310px, 1fr)',
          gap: '16px',
          alignItems: 'stretch'
        }}
      >
        <HeroQuoteBanner quote={quote} />
        <TodayTargetCard targetState={dailyTarget} />
      </div>

      {/* Middle Row: 3 Subject Cards + Quick Actions */}
      <div
        style={{
          display: 'grid',
          gridTemplateColumns: 'repeat(4, minmax(0, 1fr))',
          gap: '16px',
          alignItems: 'stretch'
        }}
      >
        {subjects.map((subject) => (
          <SubjectCard
            key={subject.id}
            subject={subject}
            onSelect={(id) => onSelectSubject(id)}
          />
        ))}

        <QuickActionsCard onNavigate={onNavigate} />
      </div>

      {/* Bottom Row: Recently Attempted Questions & Learning Continuity */}
      <div
        style={{
          display: 'grid',
          gridTemplateColumns: 'minmax(0, 1.9fr) minmax(310px, 1fr)',
          gap: '16px',
          alignItems: 'stretch'
        }}
      >
        {/* Recent Practice Attempts */}
        <div
          className="surface-card"
          style={{
            padding: '16px 20px',
            display: 'flex',
            flexDirection: 'column',
            justifyContent: 'space-between'
          }}
        >
          <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', marginBottom: '12px' }}>
            <span
              style={{
                fontSize: '11px',
                fontWeight: 700,
                letterSpacing: '0.08em',
                color: 'var(--text-secondary)',
                textTransform: 'uppercase'
              }}
            >
              Recent Practice Attempts
            </span>
            <button
              onClick={() => onNavigate('bank')}
              style={{
                display: 'flex',
                alignItems: 'center',
                gap: '4px',
                fontSize: '11px',
                color: 'var(--accent-teal)',
                background: 'none',
                border: 'none',
                cursor: 'pointer',
                fontWeight: 600
              }}
            >
              <span>View All</span>
              <ArrowRight size={12} />
            </button>
          </div>

          <div style={{ display: 'flex', flexDirection: 'column', gap: '8px' }}>
            {recentAttempts.map((item) => {
              const Icon = item.icon;
              return (
                <div
                  key={item.id}
                  onClick={() => onNavigate('practice')}
                  style={{
                    display: 'flex',
                    alignItems: 'center',
                    justifyContent: 'space-between',
                    padding: '8px 12px',
                    borderRadius: 'var(--radius-md)',
                    backgroundColor: 'var(--bg-surface-elevated)',
                    border: '1px solid var(--border-app)',
                    cursor: 'pointer',
                    transition: 'all var(--transition-fast)'
                  }}
                  onMouseEnter={(e) => {
                    e.currentTarget.style.backgroundColor = 'var(--bg-surface-hover)';
                    e.currentTarget.style.borderColor = 'var(--border-bright)';
                  }}
                  onMouseLeave={(e) => {
                    e.currentTarget.style.backgroundColor = 'var(--bg-surface-elevated)';
                    e.currentTarget.style.borderColor = 'var(--border-app)';
                  }}
                >
                  <div style={{ display: 'flex', alignItems: 'center', gap: '10px' }}>
                    <div
                      style={{
                        width: '26px',
                        height: '26px',
                        borderRadius: 'var(--radius-xs)',
                        backgroundColor: 'var(--bg-surface-hover)',
                        border: '1px solid var(--border-bright)',
                        display: 'flex',
                        alignItems: 'center',
                        justifyContent: 'center'
                      }}
                    >
                      <Icon size={14} color={item.accentColor} />
                    </div>
                    <div>
                      <div style={{ fontSize: '12.5px', fontWeight: 600, color: 'var(--text-main)' }}>
                        {item.title}
                      </div>
                      <div style={{ fontSize: '10.5px', color: 'var(--text-secondary)' }}>
                        {item.subject} &bull; {item.topic}
                      </div>
                    </div>
                  </div>

                  <div style={{ display: 'flex', alignItems: 'center', gap: '12px' }}>
                    <div style={{ display: 'flex', alignItems: 'center', gap: '4px', fontSize: '11px', color: 'var(--status-success)', fontFamily: 'var(--font-mono)' }}>
                      <CheckCircle2 size={12} />
                      <span>{item.result}</span>
                    </div>
                    <span style={{ fontSize: '10.5px', color: 'var(--text-secondary)', fontFamily: 'var(--font-mono)' }}>
                      {item.time}
                    </span>
                  </div>
                </div>
              );
            })}
          </div>
        </div>

        {/* AI Quota & System Status Card */}
        <div
          className="surface-card"
          style={{
            padding: '16px 20px',
            display: 'flex',
            flexDirection: 'column',
            justifyContent: 'space-between'
          }}
        >
          <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', marginBottom: '10px' }}>
            <span
              style={{
                fontSize: '11px',
                fontWeight: 700,
                letterSpacing: '0.08em',
                color: 'var(--text-secondary)',
                textTransform: 'uppercase'
              }}
            >
              AI Quota & Status
            </span>
            <div style={{ display: 'flex', alignItems: 'center', gap: '4px', color: 'var(--accent-teal)', fontSize: '11px', fontWeight: 600 }}>
              <ShieldCheck size={14} />
              <span>Free Tier Enforced</span>
            </div>
          </div>

          <div style={{ backgroundColor: 'var(--bg-surface-elevated)', borderRadius: 'var(--radius-md)', padding: '10px 12px', border: '1px solid var(--border-app)', marginBottom: '8px' }}>
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '4px' }}>
              <span style={{ fontSize: '11.5px', fontWeight: 600, color: 'var(--text-main)' }}>{freeTier.model}</span>
              <span style={{ fontSize: '11px', fontFamily: 'var(--font-mono)', color: 'var(--accent-teal)', fontWeight: 700 }}>
                {freeTier.requestsRemaining}/{freeTier.requestsLimit} RPD
              </span>
            </div>
            <div style={{ fontSize: '10px', color: 'var(--text-secondary)' }}>
              Daily budget: 12 requests (60 Qs) &bull; Leaves 8 requests buffer
            </div>
          </div>

          <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', fontSize: '11px', color: 'var(--text-secondary)', borderTop: '1px solid var(--border-app)', paddingTop: '8px' }}>
            <span>Midnight Pacific Reset</span>
            <div style={{ display: 'flex', alignItems: 'center', gap: '4px', color: 'var(--text-secondary)', fontFamily: 'var(--font-mono)' }}>
              <Clock size={11} />
              <span>08:00 UTC</span>
            </div>
          </div>
        </div>
      </div>
    </div>
  );
};
