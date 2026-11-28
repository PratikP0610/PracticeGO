import React from 'react';
import {
  LayoutDashboard,
  Code2,
  Library,
  Calendar,
  BarChart3,
  BookOpen,
  Sparkles,
  Settings,
  ChevronLeft,
  ChevronRight
} from 'lucide-react';
import { NavPage } from '../../types';

interface SidebarProps {
  currentPage: NavPage;
  onNavigate: (page: NavPage) => void;
  isCollapsed?: boolean;
  onToggleCollapse?: () => void;
}

export const Sidebar: React.FC<SidebarProps> = ({
  currentPage,
  onNavigate,
  isCollapsed = false,
  onToggleCollapse
}) => {
  const navItems: Array<{ page: NavPage; label: string; icon: React.FC<{ size?: number; className?: string }> }> = [
    { page: 'dashboard', label: 'Dashboard', icon: LayoutDashboard },
    { page: 'practice', label: 'Practice', icon: Code2 },
    { page: 'bank', label: 'Question Bank', icon: Library },
    { page: 'plan', label: 'Study Plan', icon: Calendar },
    { page: 'analytics', label: 'Analytics', icon: BarChart3 },
    { page: 'syllabus', label: 'Syllabus', icon: BookOpen },
    { page: 'aigen', label: 'AI Generate', icon: Sparkles }
  ];

  return (
    <aside
      style={{
        width: isCollapsed ? 'var(--sidebar-collapsed-width)' : 'var(--sidebar-width)',
        backgroundColor: 'var(--bg-sidebar)',
        borderRight: '1px solid var(--border-app)',
        display: 'flex',
        flexDirection: 'column',
        justifyContent: 'space-between',
        padding: isCollapsed ? '16px 8px' : '16px 12px',
        flexShrink: 0,
        height: '100%',
        zIndex: 20,
        transition: 'width var(--transition-normal)',
        position: 'relative'
      }}
    >
      <div>
        {/* macOS Traffic Lights */}
        <div style={{ padding: '0 4px 18px 4px', display: 'flex', alignItems: 'center', justifyContent: 'space-between' }}>
          <div className="mac-dots">
            <span className="mac-dot mac-dot-red" />
            <span className="mac-dot mac-dot-yellow" />
            <span className="mac-dot mac-dot-green" />
          </div>

          {onToggleCollapse && (
            <button
              onClick={onToggleCollapse}
              className="btn-icon"
              style={{ width: '22px', height: '22px', border: 'none', background: 'transparent' }}
              title={isCollapsed ? 'Expand sidebar' : 'Collapse to slim rail'}
            >
              {isCollapsed ? <ChevronRight size={13} color="var(--text-subtle)" /> : <ChevronLeft size={13} color="var(--text-subtle)" />}
            </button>
          )}
        </div>

        {/* Brand Header */}
        <div
          onClick={() => onNavigate('dashboard')}
          style={{
            padding: isCollapsed ? '4px 0 20px 0' : '0 6px 20px 6px',
            display: 'flex',
            alignItems: 'center',
            gap: '10px',
            cursor: 'pointer',
            justifyContent: isCollapsed ? 'center' : 'flex-start'
          }}
        >
          {/* Logo Mark: Sharp Geometric Teal Polygon */}
          <div
            style={{
              width: '26px',
              height: '26px',
              flexShrink: 0,
              display: 'flex',
              alignItems: 'center',
              justifyContent: 'center'
            }}
          >
            <svg width="24" height="24" viewBox="0 0 24 24" fill="none">
              <path
                d="M4 3h11a5 5 0 0 1 5 5c0 3-2 5-5 5H9v8H4V3z"
                fill="#19c6b3"
              />
              <path
                d="M9 7h6a2 2 0 0 1 0 4H9V7z"
                fill="#141c21"
              />
              <polygon points="17,3 21,3 15,13 11,13" fill="#20d8c2" opacity="0.85" />
            </svg>
          </div>

          {!isCollapsed && (
            <div>
              <div style={{ fontWeight: 700, fontSize: '15px', letterSpacing: '-0.02em', color: 'var(--text-white)', lineHeight: 1.1 }}>
                PracticeGO
              </div>
              <div
                style={{
                  fontSize: '9.5px',
                  fontFamily: 'var(--font-mono)',
                  color: 'var(--text-subtle)',
                  fontWeight: 500,
                  marginTop: '2px'
                }}
              >
                v1.0.0
              </div>
            </div>
          )}
        </div>

        {/* Navigation Items */}
        <nav style={{ display: 'flex', flexDirection: 'column', gap: '4px' }}>
          {navItems.map((item) => {
            const isActive = currentPage === item.page;
            const Icon = item.icon;
            return (
              <button
                key={item.page}
                onClick={() => onNavigate(item.page)}
                title={isCollapsed ? item.label : undefined}
                style={{
                  display: 'flex',
                  alignItems: 'center',
                  gap: '11px',
                  padding: isCollapsed ? '9px 0' : '8px 12px',
                  justifyContent: isCollapsed ? 'center' : 'flex-start',
                  borderRadius: 'var(--radius-md)',
                  border: isActive ? '1px solid var(--accent-teal)' : '1px solid transparent',
                  backgroundColor: isActive ? 'var(--accent-teal)' : 'transparent',
                  color: isActive ? '#061617' : 'var(--text-secondary)',
                  fontSize: '12.5px',
                  fontWeight: isActive ? 700 : 500,
                  cursor: 'pointer',
                  transition: 'all var(--transition-fast)',
                  textAlign: 'left',
                  width: '100%'
                }}
                onMouseEnter={(e) => {
                  if (!isActive) {
                    e.currentTarget.style.backgroundColor = 'var(--bg-surface-hover)';
                    e.currentTarget.style.color = 'var(--text-main)';
                  }
                }}
                onMouseLeave={(e) => {
                  if (!isActive) {
                    e.currentTarget.style.backgroundColor = 'transparent';
                    e.currentTarget.style.color = 'var(--text-secondary)';
                  }
                }}
              >
                <Icon size={16} />
                {!isCollapsed && <span>{item.label}</span>}
              </button>
            );
          })}
        </nav>
      </div>

      {/* Settings at Bottom */}
      <div style={{ borderTop: '1px solid var(--border-app)', paddingTop: '10px' }}>
        <button
          onClick={() => onNavigate('settings')}
          title={isCollapsed ? 'Settings' : undefined}
          style={{
            display: 'flex',
            alignItems: 'center',
            gap: '11px',
            padding: isCollapsed ? '9px 0' : '8px 12px',
            justifyContent: isCollapsed ? 'center' : 'flex-start',
            borderRadius: 'var(--radius-md)',
            border: currentPage === 'settings' ? '1px solid var(--accent-teal)' : '1px solid transparent',
            backgroundColor: currentPage === 'settings' ? 'var(--accent-teal)' : 'transparent',
            color: currentPage === 'settings' ? '#061617' : 'var(--text-secondary)',
            fontSize: '12.5px',
            fontWeight: currentPage === 'settings' ? 700 : 500,
            cursor: 'pointer',
            transition: 'all var(--transition-fast)',
            textAlign: 'left',
            width: '100%'
          }}
          onMouseEnter={(e) => {
            if (currentPage !== 'settings') {
              e.currentTarget.style.backgroundColor = 'var(--bg-surface-hover)';
              e.currentTarget.style.color = 'var(--text-main)';
            }
          }}
          onMouseLeave={(e) => {
            if (currentPage !== 'settings') {
              e.currentTarget.style.backgroundColor = 'transparent';
              e.currentTarget.style.color = 'var(--text-secondary)';
            }
          }}
        >
          <Settings size={16} />
          {!isCollapsed && <span>Settings</span>}
        </button>
      </div>
    </aside>
  );
};
