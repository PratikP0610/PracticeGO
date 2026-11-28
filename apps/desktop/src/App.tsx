import React, { useState, useEffect } from 'react';
import { Sidebar } from './components/navigation/Sidebar';
import { TopHeader } from './components/navigation/TopHeader';
import { DashboardPage } from './pages/DashboardPage';
import { PracticePage } from './pages/PracticePage';
import { QuestionBankPage } from './pages/QuestionBankPage';
import { StudyPlanPage } from './pages/StudyPlanPage';
import { SyllabusPage } from './pages/SyllabusPage';
import { AnalyticsPage } from './pages/AnalyticsPage';
import { AIGeneratePage } from './pages/AIGeneratePage';
import { SettingsPage } from './pages/SettingsPage';
import { NavPage, SubjectId } from './types';

export const App: React.FC = () => {
  const [currentPage, setCurrentPage] = useState<NavPage>('dashboard');
  const [activeSubject, setActiveSubject] = useState<SubjectId>('ips');
  const [isSidebarCollapsed, setIsSidebarCollapsed] = useState(false);

  // Sync with URL hash for direct navigation & testing
  useEffect(() => {
    const applyHash = () => {
      const hash = window.location.hash.replace('#', '');
      if (hash.startsWith('practice-maths')) {
        setCurrentPage('practice');
        setActiveSubject('maths');
      } else if (hash.startsWith('practice-web')) {
        setCurrentPage('practice');
        setActiveSubject('webdev');
      } else if (hash.startsWith('practice')) {
        setCurrentPage('practice');
        setActiveSubject('ips');
      } else if (['dashboard', 'bank', 'plan', 'syllabus', 'analytics', 'aigen', 'settings'].includes(hash)) {
        setCurrentPage(hash as NavPage);
      }
    };

    applyHash();
    window.addEventListener('hashchange', applyHash);
    return () => window.removeEventListener('hashchange', applyHash);
  }, []);

  const handleNavigate = (page: NavPage) => {
    setCurrentPage(page);
    window.location.hash = page;
  };

  const renderPage = () => {
    switch (currentPage) {
      case 'dashboard':
        return (
          <DashboardPage
            onNavigate={handleNavigate}
            onSelectSubject={(sub) => {
              setActiveSubject(sub);
              window.location.hash = sub === 'maths' ? 'practice-maths' : sub === 'webdev' ? 'practice-web' : 'practice';
            }}
          />
        );
      case 'practice':
        return (
          <PracticePage
            activeSubject={activeSubject}
            onSubjectChange={(sub) => {
              setActiveSubject(sub);
              window.location.hash = sub === 'maths' ? 'practice-maths' : sub === 'webdev' ? 'practice-web' : 'practice';
            }}
          />
        );
      case 'bank':
        return <QuestionBankPage />;
      case 'plan':
        return <StudyPlanPage />;
      case 'syllabus':
        return <SyllabusPage />;
      case 'analytics':
        return <AnalyticsPage />;
      case 'aigen':
        return <AIGeneratePage />;
      case 'settings':
        return <SettingsPage />;
      default:
        return (
          <DashboardPage
            onNavigate={handleNavigate}
            onSelectSubject={(sub) => {
              setActiveSubject(sub);
              window.location.hash = sub === 'maths' ? 'practice-maths' : 'practice';
            }}
          />
        );
    }
  };

  return (
    <div style={{ display: 'flex', width: '100vw', height: '100vh', overflow: 'hidden', backgroundColor: 'var(--bg-app)' }}>
      {/* Persistent Left Navigation Sidebar */}
      <Sidebar
        currentPage={currentPage}
        onNavigate={handleNavigate}
        isCollapsed={isSidebarCollapsed}
        onToggleCollapse={() => setIsSidebarCollapsed(!isSidebarCollapsed)}
      />

      {/* Main Workbench Pane */}
      <main style={{ flex: 1, display: 'flex', flexDirection: 'column', minWidth: 0, overflow: 'hidden', backgroundColor: 'var(--bg-app)' }}>
        <TopHeader />
        <div style={{ flex: 1, overflow: 'hidden', backgroundColor: 'var(--bg-app)' }}>
          {renderPage()}
        </div>
      </main>
    </div>
  );
};

export default App;
