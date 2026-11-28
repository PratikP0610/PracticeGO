import React from 'react';
import { ArrowRight, Code, Globe, Sigma, Library } from 'lucide-react';
import { SubjectMeta, SubjectId } from '../../types';

interface SubjectCardProps {
  subject: SubjectMeta;
  onSelect: (id: SubjectId) => void;
}

export const SubjectCard: React.FC<SubjectCardProps> = ({ subject, onSelect }) => {
  const getSubjectIcon = () => {
    switch (subject.id) {
      case 'ips':
        return <Code size={17} color={subject.accentColor} />;
      case 'webdev':
        return <Globe size={17} color={subject.accentColor} />;
      case 'maths':
        return <Sigma size={17} color={subject.accentColor} />;
    }
  };

  return (
    <div
      className="surface-card"
      onClick={() => onSelect(subject.id)}
      style={{
        padding: '16px 18px',
        display: 'flex',
        flexDirection: 'column',
        justifyContent: 'space-between',
        minHeight: '145px',
        cursor: 'pointer'
      }}
    >
      {/* Top Header */}
      <div>
        <div style={{ display: 'flex', alignItems: 'center', gap: '9px', marginBottom: '3px' }}>
          <div
            style={{
              width: '28px',
              height: '28px',
              borderRadius: 'var(--radius-sm)',
              backgroundColor: `${subject.accentColor}1a`,
              border: `1px solid ${subject.accentColor}40`,
              display: 'flex',
              alignItems: 'center',
              justifyContent: 'center',
              flexShrink: 0
            }}
          >
            {getSubjectIcon()}
          </div>
          <div>
            <h3
              style={{
                fontSize: '13.5px',
                fontWeight: 700,
                letterSpacing: '0.03em',
                color: 'var(--text-main)',
                lineHeight: 1.15
              }}
            >
              {subject.name}
            </h3>
            <p style={{ fontSize: '10.5px', color: 'var(--text-secondary)', marginTop: '1px' }}>
              {subject.subtitle}
            </p>
          </div>
        </div>

        {/* Progress Bar & Percentage */}
        <div style={{ marginTop: '14px' }}>
          <div style={{ display: 'flex', justifyContent: 'flex-end', marginBottom: '5px' }}>
            <span
              style={{
                fontSize: '11.5px',
                fontWeight: 700,
                fontFamily: 'var(--font-mono)',
                color: 'var(--text-main)'
              }}
            >
              {subject.progressPercent}%
            </span>
          </div>
          <div
            style={{
              height: '5px',
              width: '100%',
              backgroundColor: 'var(--bg-surface-elevated)',
              borderRadius: 'var(--radius-full)',
              overflow: 'hidden'
            }}
          >
            <div
              style={{
                height: '100%',
                width: `${subject.progressPercent}%`,
                backgroundColor: subject.accentColor,
                borderRadius: 'var(--radius-full)',
                boxShadow: `0 0 6px ${subject.accentColor}77`,
                transition: 'width 0.6s ease'
              }}
            />
          </div>
        </div>
      </div>

      {/* Bottom Footer */}
      <div
        style={{
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'space-between',
          marginTop: '14px',
          paddingTop: '10px',
          borderTop: '1px solid var(--border-app)'
        }}
      >
        <div style={{ display: 'flex', alignItems: 'center', gap: '6px' }}>
          <Library size={13} color="var(--text-subtle)" />
          <span
            style={{
              fontSize: '11.5px',
              color: 'var(--text-secondary)',
              fontFamily: 'var(--font-mono)'
            }}
          >
            {subject.totalQuestions} Questions
          </span>
        </div>
        <div
          style={{
            width: '24px',
            height: '24px',
            borderRadius: 'var(--radius-sm)',
            backgroundColor: 'var(--bg-surface-elevated)',
            border: '1px solid var(--border-app)',
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'center',
            color: 'var(--text-secondary)'
          }}
        >
          <ArrowRight size={13} />
        </div>
      </div>
    </div>
  );
};
