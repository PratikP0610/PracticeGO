import React from 'react';
import { Play, Sparkles, BookOpen, RotateCcw } from 'lucide-react';
import { NavPage } from '../../types';

interface QuickActionsCardProps {
  onNavigate: (page: NavPage) => void;
}

export const QuickActionsCard: React.FC<QuickActionsCardProps> = ({ onNavigate }) => {
  const actions = [
    {
      id: 'practice',
      label: 'Practice\nNow',
      icon: Play,
      iconColor: 'var(--accent-teal)',
      onClick: () => onNavigate('practice')
    },
    {
      id: 'generate',
      label: 'Generate\nQuestions',
      icon: Sparkles,
      iconColor: 'var(--accent-teal)',
      onClick: () => onNavigate('aigen')
    },
    {
      id: 'syllabus',
      label: 'View\nSyllabus',
      icon: BookOpen,
      iconColor: 'var(--text-white)',
      onClick: () => onNavigate('syllabus')
    },
    {
      id: 'continue',
      label: 'Continue\nLast',
      icon: RotateCcw,
      iconColor: 'var(--accent-ips)',
      onClick: () => onNavigate('practice')
    }
  ];

  return (
    <div
      className="surface-card"
      style={{
        padding: '16px 18px',
        display: 'flex',
        flexDirection: 'column',
        justifyContent: 'space-between',
        minHeight: '145px'
      }}
    >
      <span
        style={{
          fontSize: '11px',
          fontWeight: 700,
          letterSpacing: '0.08em',
          color: 'var(--text-secondary)',
          textTransform: 'uppercase'
        }}
      >
        Quick Actions
      </span>

      <div style={{ display: 'grid', gridTemplateColumns: 'repeat(4, 1fr)', gap: '8px', marginTop: '10px' }}>
        {actions.map((act) => {
          const Icon = act.icon;
          return (
            <button
              key={act.id}
              onClick={act.onClick}
              style={{
                display: 'flex',
                flexDirection: 'column',
                alignItems: 'center',
                justifyContent: 'center',
                gap: '8px',
                padding: '10px 4px',
                backgroundColor: 'var(--bg-surface-elevated)',
                border: '1px solid var(--border-app)',
                borderRadius: 'var(--radius-md)',
                cursor: 'pointer',
                transition: 'all var(--transition-fast)',
                color: 'var(--text-main)',
                minHeight: '74px'
              }}
              onMouseEnter={(e) => {
                e.currentTarget.style.backgroundColor = 'var(--bg-surface-hover)';
                e.currentTarget.style.borderColor = 'var(--border-bright)';
                e.currentTarget.style.transform = 'translateY(-1px)';
              }}
              onMouseLeave={(e) => {
                e.currentTarget.style.backgroundColor = 'var(--bg-surface-elevated)';
                e.currentTarget.style.borderColor = 'var(--border-app)';
                e.currentTarget.style.transform = 'translateY(0)';
              }}
            >
              <div
                style={{
                  width: '26px',
                  height: '26px',
                  display: 'flex',
                  alignItems: 'center',
                  justifyContent: 'center'
                }}
              >
                <Icon size={17} color={act.iconColor} />
              </div>
              <span
                style={{
                  fontSize: '10px',
                  fontWeight: 600,
                  color: 'var(--text-secondary)',
                  textAlign: 'center',
                  lineHeight: 1.2,
                  whiteSpace: 'pre-line'
                }}
              >
                {act.label}
              </span>
            </button>
          );
        })}
      </div>
    </div>
  );
};
