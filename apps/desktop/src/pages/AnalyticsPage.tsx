import React, { useState, useEffect } from 'react';
import { Target, BarChart2, Clock, AlertTriangle, RefreshCw } from 'lucide-react';
import { api, OverallAnalytics, SubjectDetailedAnalytics, TopicPerformanceMetric } from '../services/api';

export const AnalyticsPage: React.FC = () => {
  const [, setLoading] = useState<boolean>(true);
  const [overall, setOverall] = useState<OverallAnalytics | null>(null);
  const [ipsData, setIpsData] = useState<SubjectDetailedAnalytics | null>(null);
  const [webData, setWebData] = useState<SubjectDetailedAnalytics | null>(null);
  const [mathsData, setMathsData] = useState<SubjectDetailedAnalytics | null>(null);
  const [weakTopics, setWeakTopics] = useState<TopicPerformanceMetric[]>([]);
  const [timeRange, setTimeRange] = useState<string>('7d');

  const loadAnalytics = async () => {
    setLoading(true);
    try {
      const [ov, ips, web, maths, wt] = await Promise.all([
        api.getOverallAnalytics(),
        api.getSubjectAnalytics('ips'),
        api.getSubjectAnalytics('webdev'),
        api.getSubjectAnalytics('maths'),
        api.getWeakTopics()
      ]);
      setOverall(ov);
      setIpsData(ips);
      setWebData(web);
      setMathsData(maths);
      setWeakTopics(wt);
    } catch (e) {
      console.error('Failed to load analytics', e);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    loadAnalytics();
  }, [timeRange]);

  // Aggregate questions solved and overall accuracy across subjects
  const totalSolved = (ipsData?.accepted_submissions || 0) + (webData?.accepted_submissions || 0) + (mathsData?.accepted_submissions || 0);
  const totalSubmissions = (ipsData?.total_submissions || 0) + (webData?.total_submissions || 0) + (mathsData?.total_submissions || 0);
  const overallAccuracy = totalSubmissions > 0 ? Math.round((totalSolved / totalSubmissions) * 100) : null;
  const studyHours = overall ? overall.total_active_study_hours.toFixed(1) : '0.0';
  const completedSessions = overall ? overall.total_sessions_completed : 0;

  const statTiles = [
    {
      title: 'Questions Solved',
      value: `${totalSolved}`,
      sub: `${totalSubmissions} attempted`,
      icon: Target,
      iconColor: 'var(--accent-ips)'
    },
    {
      title: 'Overall Accuracy',
      value: overallAccuracy !== null ? `${overallAccuracy}%` : '—',
      sub: overallAccuracy !== null ? 'Measured' : 'No attempt data',
      icon: BarChart2,
      iconColor: 'var(--accent-teal)'
    },
    {
      title: 'Active Study Time',
      value: `${studyHours} hrs`,
      sub: `${completedSessions} sessions`,
      icon: Clock,
      iconColor: 'var(--accent-web)'
    },
    {
      title: 'Weak Topics Flagged',
      value: `${weakTopics.filter((w) => w.performance_band === 'critical_review' || w.performance_band === 'needs_practice').length}`,
      sub: `${weakTopics.length} evaluated`,
      icon: AlertTriangle,
      iconColor: 'var(--status-error)'
    }
  ];

  const weeklyBars = overall?.weekly_consistency || [];
  const maxMins = Math.max(...weeklyBars.map((b) => b.active_minutes), 30);

  return (
    <div
      style={{
        padding: '20px 24px',
        overflowY: 'auto',
        height: 'calc(100vh - var(--header-height))',
        backgroundColor: 'var(--bg-app)'
      }}
    >
      {/* Header */}
      <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', marginBottom: '20px' }}>
        <div>
          <h1 style={{ fontSize: '18px', fontWeight: 700, color: 'var(--text-main)', letterSpacing: '-0.01em' }}>
            Learning Analytics & Performance Intelligence
          </h1>
          <p style={{ fontSize: '11px', color: 'var(--text-secondary)', marginTop: '2px' }}>
            Measured student execution performance across Java, JavaScript, and Mathematics.
          </p>
        </div>

        <div style={{ display: 'flex', alignItems: 'center', gap: '10px' }}>
          <button
            onClick={loadAnalytics}
            className="btn-icon"
            title="Refresh analytics"
            style={{
              borderRadius: 'var(--radius-sm)',
              width: '28px',
              height: '28px',
              border: '1px solid var(--border-app)',
              backgroundColor: 'var(--bg-surface-elevated)',
              color: 'var(--text-secondary)'
            }}
          >
            <RefreshCw size={13} />
          </button>
          <select
            value={timeRange}
            onChange={(e) => setTimeRange(e.target.value)}
            style={{
              backgroundColor: 'var(--bg-surface-elevated)',
              color: 'var(--text-main)',
              border: '1px solid var(--border-app)',
              borderRadius: 'var(--radius-md)',
              padding: '5px 12px',
              fontSize: '11.5px',
              fontWeight: 600,
              outline: 'none',
              cursor: 'pointer'
            }}
          >
            <option value="7d">Last 7 Days</option>
            <option value="30d">Last 30 Days</option>
            <option value="all">Full Academic Term</option>
          </select>
        </div>
      </div>

      {/* 4 Stat Tiles */}
      <div style={{ display: 'grid', gridTemplateColumns: 'repeat(4, 1fr)', gap: '14px', marginBottom: '18px' }}>
        {statTiles.map((tile, i) => {
          const Icon = tile.icon;
          return (
            <div
              key={i}
              className="surface-card"
              style={{
                padding: '14px 16px',
                display: 'flex',
                alignItems: 'center',
                gap: '14px'
              }}
            >
              <div
                style={{
                  width: '36px',
                  height: '36px',
                  borderRadius: 'var(--radius-md)',
                  backgroundColor: 'var(--bg-surface-elevated)',
                  border: '1px solid var(--border-app)',
                  display: 'flex',
                  alignItems: 'center',
                  justifyContent: 'center',
                  flexShrink: 0
                }}
              >
                <Icon size={18} color={tile.iconColor} />
              </div>
              <div>
                <div style={{ fontSize: '18px', fontWeight: 700, fontFamily: 'var(--font-mono)', color: 'var(--text-main)', lineHeight: 1.1 }}>
                  {tile.value}
                </div>
                <div style={{ fontSize: '11px', color: 'var(--text-secondary)', marginTop: '2px' }}>
                  {tile.title}
                </div>
                <div style={{ fontSize: '9.5px', color: 'var(--text-subtle)', marginTop: '1px' }}>
                  {tile.sub}
                </div>
              </div>
            </div>
          );
        })}
      </div>

      {/* Charts & Subject Breakdown Grid */}
      <div style={{ display: 'grid', gridTemplateColumns: '1.1fr 1fr', gap: '16px', marginBottom: '18px' }}>
        {/* Left: Per-Subject Performance & Error Diagnostic */}
        <div
          className="surface-card"
          style={{
            padding: '18px 20px',
            display: 'flex',
            flexDirection: 'column',
            gap: '14px'
          }}
        >
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
            <h3 style={{ fontSize: '13px', fontWeight: 600, color: 'var(--text-main)' }}>
              Subject Breakdown & Error Intelligence
            </h3>
            <span style={{ fontSize: '10.5px', color: 'var(--text-subtle)' }}>
              Syntax / Runtime / Repeated Mistakes
            </span>
          </div>

          {/* Subject Cards */}
          <div style={{ display: 'flex', flexDirection: 'column', gap: '10px' }}>
            {/* IPS Java */}
            <div
              style={{
                backgroundColor: 'var(--bg-surface-elevated)',
                border: '1px solid var(--border-app)',
                borderRadius: 'var(--radius-md)',
                padding: '12px 14px'
              }}
            >
              <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '6px' }}>
                <div style={{ display: 'flex', alignItems: 'center', gap: '6px' }}>
                  <span style={{ width: '8px', height: '8px', borderRadius: '50%', backgroundColor: 'var(--accent-ips)' }} />
                  <span style={{ fontSize: '12px', fontWeight: 700, color: 'var(--text-main)' }}>IPS — Java Programming</span>
                </div>
                <span style={{ fontFamily: 'var(--font-mono)', fontWeight: 700, fontSize: '12px', color: 'var(--accent-ips)' }}>
                  {ipsData?.accuracy_percent !== null && ipsData?.accuracy_percent !== undefined ? `${Math.round(ipsData.accuracy_percent)}%` : '—'}
                </span>
              </div>
              <div style={{ display: 'grid', gridTemplateColumns: 'repeat(4, 1fr)', gap: '6px', fontSize: '10.5px', color: 'var(--text-secondary)' }}>
                <div>Attempted: <span style={{ fontFamily: 'var(--font-mono)', color: 'var(--text-main)' }}>{ipsData?.total_submissions || 0}</span></div>
                <div>Accepted: <span style={{ fontFamily: 'var(--font-mono)', color: 'var(--status-success)' }}>{ipsData?.accepted_submissions || 0}</span></div>
                <div>Compile Errs: <span style={{ fontFamily: 'var(--font-mono)', color: 'var(--status-error)' }}>{ipsData?.compilation_syntax_errors || 0}</span></div>
                <div>Runtime Errs: <span style={{ fontFamily: 'var(--font-mono)', color: 'var(--accent-ips)' }}>{ipsData?.runtime_errors || 0}</span></div>
              </div>
            </div>

            {/* WebDev JavaScript */}
            <div
              style={{
                backgroundColor: 'var(--bg-surface-elevated)',
                border: '1px solid var(--border-app)',
                borderRadius: 'var(--radius-md)',
                padding: '12px 14px'
              }}
            >
              <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '6px' }}>
                <div style={{ display: 'flex', alignItems: 'center', gap: '6px' }}>
                  <span style={{ width: '8px', height: '8px', borderRadius: '50%', backgroundColor: 'var(--accent-web)' }} />
                  <span style={{ fontSize: '12px', fontWeight: 700, color: 'var(--text-main)' }}>Web Development — JavaScript</span>
                </div>
                <span style={{ fontFamily: 'var(--font-mono)', fontWeight: 700, fontSize: '12px', color: 'var(--accent-web)' }}>
                  {webData?.accuracy_percent !== null && webData?.accuracy_percent !== undefined ? `${Math.round(webData.accuracy_percent)}%` : '—'}
                </span>
              </div>
              <div style={{ display: 'grid', gridTemplateColumns: 'repeat(4, 1fr)', gap: '6px', fontSize: '10.5px', color: 'var(--text-secondary)' }}>
                <div>Attempted: <span style={{ fontFamily: 'var(--font-mono)', color: 'var(--text-main)' }}>{webData?.total_submissions || 0}</span></div>
                <div>Accepted: <span style={{ fontFamily: 'var(--font-mono)', color: 'var(--status-success)' }}>{webData?.accepted_submissions || 0}</span></div>
                <div>Syntax Errs: <span style={{ fontFamily: 'var(--font-mono)', color: 'var(--status-error)' }}>{webData?.compilation_syntax_errors || 0}</span></div>
                <div>Runtime Errs: <span style={{ fontFamily: 'var(--font-mono)', color: 'var(--accent-web)' }}>{webData?.runtime_errors || 0}</span></div>
              </div>
            </div>

            {/* Maths */}
            <div
              style={{
                backgroundColor: 'var(--bg-surface-elevated)',
                border: '1px solid var(--border-app)',
                borderRadius: 'var(--radius-md)',
                padding: '12px 14px'
              }}
            >
              <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '6px' }}>
                <div style={{ display: 'flex', alignItems: 'center', gap: '6px' }}>
                  <span style={{ width: '8px', height: '8px', borderRadius: '50%', backgroundColor: 'var(--accent-maths)' }} />
                  <span style={{ fontSize: '12px', fontWeight: 700, color: 'var(--text-main)' }}>Mathematics — Discrete & Algorithmic</span>
                </div>
                <span style={{ fontFamily: 'var(--font-mono)', fontWeight: 700, fontSize: '12px', color: 'var(--accent-maths)' }}>
                  {mathsData?.accuracy_percent !== null && mathsData?.accuracy_percent !== undefined ? `${Math.round(mathsData.accuracy_percent)}%` : '—'}
                </span>
              </div>
              <div style={{ display: 'grid', gridTemplateColumns: 'repeat(4, 1fr)', gap: '6px', fontSize: '10.5px', color: 'var(--text-secondary)' }}>
                <div>MCQs Solved: <span style={{ fontFamily: 'var(--font-mono)', color: 'var(--text-main)' }}>{mathsData?.total_submissions || 0}</span></div>
                <div>Correct: <span style={{ fontFamily: 'var(--font-mono)', color: 'var(--status-success)' }}>{mathsData?.accepted_submissions || 0}</span></div>
                <div>Incorrect: <span style={{ fontFamily: 'var(--font-mono)', color: 'var(--status-error)' }}>{mathsData?.incorrect_submissions || 0}</span></div>
                <div>Unanswered: <span style={{ fontFamily: 'var(--font-mono)', color: 'var(--text-subtle)' }}>{mathsData?.unanswered_mcqs_count || 0}</span></div>
              </div>
            </div>
          </div>
        </div>

        {/* Right: Weekly Study Consistency Chart */}
        <div
          className="surface-card"
          style={{
            padding: '18px 20px',
            display: 'flex',
            flexDirection: 'column',
            justifyContent: 'space-between'
          }}
        >
          <div>
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '14px' }}>
              <h3 style={{ fontSize: '13px', fontWeight: 600, color: 'var(--text-main)' }}>
                Daily Active Study Consistency
              </h3>
              <span style={{ fontSize: '10.5px', color: 'var(--accent-teal)' }}>
                Minutes per day
              </span>
            </div>

            <div style={{ display: 'flex', height: '160px', alignItems: 'flex-end', justifyContent: 'space-between', gap: '8px', paddingBottom: '4px' }}>
              {weeklyBars.map((bar, i) => {
                const heightPercent = maxMins > 0 ? Math.min(100, Math.round((bar.active_minutes / maxMins) * 100)) : 0;
                return (
                  <div key={i} style={{ flex: 1, display: 'flex', flexDirection: 'column', alignItems: 'center', height: '100%', justifyContent: 'flex-end' }}>
                    <span style={{ fontSize: '9px', color: 'var(--text-subtle)', fontFamily: 'var(--font-mono)', marginBottom: '4px' }}>
                      {bar.active_minutes > 0 ? `${bar.active_minutes}m` : ''}
                    </span>
                    <div
                      style={{
                        width: '100%',
                        height: `${Math.max(4, heightPercent)}%`,
                        backgroundColor: bar.active_minutes > 0 ? 'var(--accent-teal)' : 'var(--bg-surface-elevated)',
                        borderRadius: '3px 3px 0 0',
                        transition: 'height 0.4s ease',
                        boxShadow: bar.active_minutes > 0 ? '0 0 8px rgba(38, 166, 154, 0.25)' : 'none'
                      }}
                      title={`${bar.date} (${bar.day}): ${bar.active_minutes} mins, ${bar.questions_attempted} attempts`}
                    />
                    <span style={{ fontSize: '10px', color: 'var(--text-subtle)', marginTop: '8px', whiteSpace: 'nowrap' }}>
                      {bar.day}
                    </span>
                  </div>
                );
              })}
            </div>
          </div>

          <div style={{ borderTop: '1px solid var(--border-app)', paddingTop: '10px', fontSize: '10.5px', color: 'var(--text-secondary)', display: 'flex', justifyContent: 'space-between' }}>
            <span>Weekly Target: 60 mins/day</span>
            <span style={{ color: 'var(--accent-teal)', fontWeight: 600 }}>Active Routine Linked</span>
          </div>
        </div>
      </div>

      {/* Weak Topics & Revision Priority Table */}
      <div className="surface-card" style={{ padding: '18px 20px' }}>
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '14px' }}>
          <div>
            <h3 style={{ fontSize: '13px', fontWeight: 600, color: 'var(--text-main)' }}>
              Topic Performance & Multi-Criteria Weak Topic Detection
            </h3>
            <p style={{ fontSize: '10.5px', color: 'var(--text-subtle)', marginTop: '2px' }}>
              Minimum 3 attempts required for performance evaluation. Canonical status is strictly preserved.
            </p>
          </div>
          <div style={{ display: 'flex', gap: '8px', fontSize: '10px' }}>
            <span style={{ padding: '2px 8px', borderRadius: '4px', backgroundColor: 'rgba(239, 83, 80, 0.15)', color: 'var(--status-error)' }}>
              Critical Review (&lt;40%)
            </span>
            <span style={{ padding: '2px 8px', borderRadius: '4px', backgroundColor: 'rgba(233, 154, 61, 0.15)', color: 'var(--accent-ips)' }}>
              Needs Practice (&lt;70%)
            </span>
            <span style={{ padding: '2px 8px', borderRadius: '4px', backgroundColor: 'rgba(92, 107, 115, 0.2)', color: 'var(--text-secondary)' }}>
              Insufficient Data (&lt;3 attempts)
            </span>
          </div>
        </div>

        {weakTopics.length === 0 ? (
          <div style={{ padding: '30px', textAlign: 'center', color: 'var(--text-secondary)', fontSize: '12px' }}>
            No topics evaluated yet. Begin practicing to populate topic intelligence.
          </div>
        ) : (
          <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: '11.5px' }}>
            <thead>
              <tr style={{ borderBottom: '1px solid var(--border-app)', textAlign: 'left', color: 'var(--text-subtle)', fontSize: '10.5px' }}>
                <th style={{ padding: '8px 10px' }}>TOPIC</th>
                <th style={{ padding: '8px 10px' }}>SUBJECT</th>
                <th style={{ padding: '8px 10px' }}>CANONICAL STATUS</th>
                <th style={{ padding: '8px 10px' }}>ATTEMPTS</th>
                <th style={{ padding: '8px 10px' }}>ACCURACY</th>
                <th style={{ padding: '8px 10px' }}>DIAGNOSTIC BAND</th>
                <th style={{ padding: '8px 10px' }}>REVISION PRIORITY</th>
              </tr>
            </thead>
            <tbody>
              {weakTopics.map((topic) => {
                let bandBadgeColor = 'var(--text-secondary)';
                let bandBg = 'rgba(92, 107, 115, 0.15)';
                let bandLabel = 'Insufficient Data';

                if (topic.performance_band === 'critical_review') {
                  bandBadgeColor = 'var(--status-error)';
                  bandBg = 'rgba(239, 83, 80, 0.15)';
                  bandLabel = 'Critical Review';
                } else if (topic.performance_band === 'needs_practice') {
                  bandBadgeColor = 'var(--accent-ips)';
                  bandBg = 'rgba(233, 154, 61, 0.15)';
                  bandLabel = 'Needs Practice';
                } else if (topic.performance_band === 'proficient') {
                  bandBadgeColor = 'var(--status-success)';
                  bandBg = 'rgba(38, 166, 154, 0.15)';
                  bandLabel = 'Proficient';
                }

                return (
                  <tr key={topic.topic_id} style={{ borderBottom: '1px solid var(--border-app)' }}>
                    <td style={{ padding: '10px 10px', fontWeight: 600, color: 'var(--text-main)' }}>
                      {topic.topic_title}
                    </td>
                    <td style={{ padding: '10px 10px', color: 'var(--text-secondary)', textTransform: 'uppercase', fontSize: '10px', fontFamily: 'var(--font-mono)' }}>
                      {topic.subject_id}
                    </td>
                    <td style={{ padding: '10px 10px', color: 'var(--text-secondary)', fontSize: '11px' }}>
                      <code style={{ fontSize: '10.5px' }}>{topic.canonical_learning_status}</code>
                    </td>
                    <td style={{ padding: '10px 10px', fontFamily: 'var(--font-mono)', color: 'var(--text-main)' }}>
                      {topic.correct_attempts} / {topic.total_attempts}
                    </td>
                    <td style={{ padding: '10px 10px', fontFamily: 'var(--font-mono)', fontWeight: 600 }}>
                      {topic.accuracy_percent !== null ? `${Math.round(topic.accuracy_percent)}%` : <span style={{ color: 'var(--text-subtle)' }}>N/A (&lt;3)</span>}
                    </td>
                    <td style={{ padding: '10px 10px' }}>
                      <span
                        style={{
                          backgroundColor: bandBg,
                          color: bandBadgeColor,
                          padding: '3px 8px',
                          borderRadius: 'var(--radius-sm)',
                          fontSize: '10.5px',
                          fontWeight: 600
                        }}
                      >
                        {bandLabel}
                      </span>
                    </td>
                    <td style={{ padding: '10px 10px' }}>
                      <span
                        style={{
                          fontWeight: 600,
                          fontSize: '11px',
                          color: topic.recommended_priority === 'high' ? 'var(--status-error)' : topic.recommended_priority === 'medium' ? 'var(--accent-ips)' : 'var(--text-secondary)'
                        }}
                      >
                        {topic.recommended_priority.toUpperCase()}
                      </span>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        )}
      </div>
    </div>
  );
};
