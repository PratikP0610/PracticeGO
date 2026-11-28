import React from 'react';
import { Flag, Check } from 'lucide-react';
import { DailyTargetState } from '../../types';

interface TodayTargetCardProps {
  targetState: DailyTargetState;
}

export const TodayTargetCard: React.FC<TodayTargetCardProps> = ({ targetState }) => {
  const { targetCount, completedCount, tasks } = targetState;
  const percentage = Math.min(100, Math.round((completedCount / targetCount) * 100));

  // Circular progress calculations
  const radius = 35;
  const circumference = 2 * Math.PI * radius;
  const strokeDashoffset = circumference - (percentage / 100) * circumference;

  return (
    <div
      className="surface-card"
      style={{
        padding: '16px 20px',
        display: 'flex',
        flexDirection: 'column',
        justifyContent: 'space-between',
        height: '175px'
      }}
    >
      <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between' }}>
        <span
          style={{
            fontSize: '11px',
            fontWeight: 700,
            letterSpacing: '0.08em',
            color: 'var(--text-secondary)',
            textTransform: 'uppercase'
          }}
        >
          Today's Target
        </span>
        {/* Checkered Flag Icon matching reference */}
        <div style={{ color: 'var(--text-secondary)', display: 'flex', alignItems: 'center' }}>
          <Flag size={15} />
        </div>
      </div>

      <div style={{ display: 'flex', alignItems: 'center', gap: '18px' }}>
        {/* Circular Progress Ring */}
        <div style={{ position: 'relative', width: '86px', height: '86px', flexShrink: 0 }}>
          <svg width="86" height="86" viewBox="0 0 86 86" style={{ transform: 'rotate(-90deg)' }}>
            <circle
              cx="43"
              cy="43"
              r={radius}
              stroke="var(--bg-surface-elevated)"
              strokeWidth="7"
              fill="transparent"
            />
            <circle
              cx="43"
              cy="43"
              r={radius}
              stroke="var(--accent-teal)"
              strokeWidth="7"
              fill="transparent"
              strokeDasharray={circumference}
              strokeDashoffset={strokeDashoffset}
              strokeLinecap="round"
              style={{
                transition: 'stroke-dashoffset 0.6s ease',
                filter: 'drop-shadow(0 0 4px var(--accent-teal-glow))'
              }}
            />
          </svg>
          <div
            style={{
              position: 'absolute',
              inset: 0,
              display: 'flex',
              flexDirection: 'column',
              alignItems: 'center',
              justifyContent: 'center',
              textAlign: 'center'
            }}
          >
            <span
              style={{
                fontSize: '16px',
                fontWeight: 700,
                color: 'var(--text-main)',
                fontFamily: 'var(--font-mono)',
                lineHeight: 1
              }}
            >
              {completedCount}/{targetCount}
            </span>
            <span
              style={{
                fontSize: '8.5px',
                color: 'var(--text-subtle)',
                fontWeight: 700,
                letterSpacing: '0.06em',
                marginTop: '3px'
              }}
            >
              COMPLETED
            </span>
          </div>
        </div>

        {/* Tasks Checklist */}
        <div style={{ display: 'flex', flexDirection: 'column', gap: '8px', flex: 1 }}>
          {tasks.map((task) => (
            <div
              key={task.id}
              style={{
                display: 'flex',
                alignItems: 'center',
                gap: '8px',
                fontSize: '12px',
                color: task.isCompleted ? 'var(--text-main)' : 'var(--text-secondary)'
              }}
            >
              {task.isCompleted ? (
                <div
                  style={{
                    width: '15px',
                    height: '15px',
                    borderRadius: '50%',
                    backgroundColor: 'var(--status-success)',
                    display: 'flex',
                    alignItems: 'center',
                    justifyContent: 'center',
                    flexShrink: 0
                  }}
                >
                  <Check size={10} color="#051c0e" strokeWidth={3} />
                </div>
              ) : (
                <div
                  style={{
                    width: '15px',
                    height: '15px',
                    borderRadius: '50%',
                    border: '1.5px solid var(--border-app)',
                    backgroundColor: 'var(--bg-surface-elevated)',
                    flexShrink: 0
                  }}
                />
              )}
              <span style={{ fontWeight: task.isCompleted ? 600 : 400 }}>
                {task.title}
              </span>
            </div>
          ))}
        </div>
      </div>
    </div>
  );
};
