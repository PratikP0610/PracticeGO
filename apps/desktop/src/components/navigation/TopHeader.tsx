import React from 'react';
import { Calendar, Bell, User } from 'lucide-react';
import { StudySessionTimer } from '../study/StudySessionTimer';

export const TopHeader: React.FC = () => {
  const formattedDate = "Tue, Nov 3, 2026";

  return (
    <header
      style={{
        height: 'var(--header-height)',
        padding: '0 24px',
        display: 'flex',
        alignItems: 'center',
        justifyContent: 'space-between',
        borderBottom: '1px solid var(--border-app)',
        backgroundColor: 'var(--bg-app)',
        flexShrink: 0
      }}
    >
      <div>
        <div style={{ display: 'flex', alignItems: 'baseline', gap: '4px' }}>
          <h1
            style={{
              fontSize: '22px',
              fontWeight: 700,
              color: 'var(--text-main)',
              letterSpacing: '-0.02em',
              lineHeight: 1.15
            }}
          >
            Good Afternoon, Pratik
          </h1>
          <span
            style={{
              color: 'var(--accent-teal)',
              fontWeight: 800,
              fontSize: '22px',
              textShadow: '0 0 10px var(--accent-teal-glow)',
              animation: 'blink 1s step-start infinite'
            }}
          >
            _
          </span>
        </div>
        <p
          style={{
            fontSize: '9.5px',
            fontWeight: 700,
            letterSpacing: '0.15em',
            color: 'var(--text-secondary)',
            marginTop: '2px',
            textTransform: 'uppercase'
          }}
        >
          PRACTICE &bull; SOLVE &bull; ANALYSE &bull; IMPROVE
        </p>
      </div>

      <div style={{ display: 'flex', alignItems: 'center', gap: '10px' }}>
        {/* Study Session Active Tracker */}
        <StudySessionTimer />

        {/* Date pill matching screenshot */}
        <div
          style={{
            display: 'flex',
            alignItems: 'center',
            gap: '7px',
            backgroundColor: 'var(--bg-surface-elevated)',
            padding: '5px 12px',
            borderRadius: 'var(--radius-full)',
            border: '1px solid var(--border-app)',
            fontSize: '11.5px',
            color: 'var(--text-secondary)'
          }}
        >
          <Calendar size={13} color="var(--text-secondary)" />
          <span style={{ fontFamily: 'var(--font-mono)' }}>{formattedDate}</span>
        </div>

        {/* Notifications */}
        <button
          className="btn-icon"
          title="Notifications"
          style={{
            position: 'relative',
            borderRadius: '50%',
            width: '32px',
            height: '32px',
            backgroundColor: 'var(--bg-surface-elevated)',
            border: '1px solid var(--border-app)',
            color: 'var(--text-secondary)'
          }}
        >
          <Bell size={15} />
          <span
            style={{
              position: 'absolute',
              top: '7px',
              right: '7px',
              width: '6px',
              height: '6px',
              borderRadius: '50%',
              backgroundColor: 'var(--accent-teal)'
            }}
          />
        </button>

        {/* Profile */}
        <button
          className="btn-icon"
          title="User Profile"
          style={{
            borderRadius: '50%',
            width: '32px',
            height: '32px',
            backgroundColor: 'var(--bg-surface-elevated)',
            border: '1px solid var(--border-bright)',
            color: 'var(--text-main)'
          }}
        >
          <User size={15} />
        </button>
      </div>
    </header>
  );
};
