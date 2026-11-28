import React, { useEffect, useState } from 'react';
import { getSessionQuote, Quote } from '../../data/quotes';

interface HeroQuoteBannerProps {
  quote?: {
    id?: string;
    text: string;
    author: string;
    tag?: string;
  };
}

export const HeroQuoteBanner: React.FC<HeroQuoteBannerProps> = ({ quote: propQuote }) => {
  const [quote, setQuote] = useState<Quote>(() => {
    if (propQuote) {
      return { id: propQuote.id || 'db-q', ...propQuote };
    }
    return getSessionQuote();
  });

  useEffect(() => {
    if (propQuote) {
      setQuote({ id: propQuote.id || 'db-q', ...propQuote });
    }
  }, [propQuote]);

  return (
    <div
      style={{
        position: 'relative',
        borderRadius: 'var(--radius-lg)',
        overflow: 'hidden',
        border: '1px solid var(--border-app)',
        backgroundColor: 'var(--bg-surface-primary)',
        height: '175px',
        display: 'flex',
        alignItems: 'center',
        padding: '20px 28px',
        boxShadow: '0 4px 18px rgba(0, 0, 0, 0.28)'
      }}
    >
      {/* Racing Car Background Image (Right side, preserved natural lighting and colors) */}
      <div
        style={{
          position: 'absolute',
          top: 0,
          right: 0,
          bottom: 0,
          width: '60%',
          pointerEvents: 'none',
          overflow: 'hidden',
          display: 'flex',
          justifyContent: 'flex-end',
          alignItems: 'center'
        }}
      >
        <img
          src="/assets/racing_car_right.png"
          alt="Engineering Workstation Visual"
          style={{
            height: '100%',
            width: '100%',
            objectFit: 'cover',
            objectPosition: 'left center',
            filter: 'brightness(1.06) contrast(1.04)',
            maskImage: 'linear-gradient(to right, transparent 0%, rgba(0,0,0,0.3) 14%, black 42%)',
            WebkitMaskImage: 'linear-gradient(to right, transparent 0%, rgba(0,0,0,0.3) 14%, black 42%)'
          }}
        />
      </div>

      {/* Quote Content (Left side, crisp, bold, highly legible) */}
      <div style={{ maxWidth: '52%', zIndex: 2, position: 'relative' }}>
        <div
          style={{
            fontSize: '34px',
            lineHeight: 1,
            color: 'var(--accent-teal)',
            fontWeight: 800,
            fontFamily: 'Georgia, serif',
            marginBottom: '-4px',
            textShadow: '0 0 14px var(--accent-teal-glow)'
          }}
        >
          “
        </div>
        <p
          style={{
            fontSize: '20px',
            fontWeight: 700,
            fontStyle: 'italic',
            letterSpacing: '-0.02em',
            color: 'var(--text-main)',
            lineHeight: 1.3,
            marginBottom: '8px'
          }}
        >
          {quote.text}
        </p>
        {quote.author && quote.author !== 'PracticeGO Philosophy' && (
          <div style={{ display: 'flex', alignItems: 'center', gap: '8px' }}>
            <span style={{ fontSize: '11.5px', color: 'var(--text-secondary)', fontWeight: 500 }}>
              &mdash; {quote.author}
            </span>
            {quote.tag && (
              <span
                style={{
                  fontSize: '9.5px',
                  padding: '2px 7px',
                  borderRadius: 'var(--radius-xs)',
                  backgroundColor: 'var(--bg-surface-elevated)',
                  border: '1px solid var(--border-app)',
                  color: 'var(--text-secondary)',
                  fontFamily: 'var(--font-mono)',
                  textTransform: 'uppercase'
                }}
              >
                {quote.tag}
              </span>
            )}
          </div>
        )}
      </div>
    </div>
  );
};
