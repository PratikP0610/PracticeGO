import React, { useState, useEffect } from 'react';
import {
  CheckSquare,
  Square,
  Code2,
  Sigma,
  Globe,
  Plus,
  Settings,
  Sparkles,
  RotateCcw
} from 'lucide-react';
import { api, DailyRoutine, DailyTargetTask, StudyRecommendation, RevisionItem } from '../services/api';

export const StudyPlanPage: React.FC = () => {
  const [selectedDate, setSelectedDate] = useState<string>(new Date().toISOString().split('T')[0]);
  const [routine, setRoutine] = useState<DailyRoutine | null>(null);
  const [recommendations, setRecommendations] = useState<StudyRecommendation[]>([]);
  const [revisions, setRevisions] = useState<RevisionItem[]>([]);
  const [, setLoading] = useState<boolean>(true);

  // Routine configuration modal
  const [showConfigModal, setShowConfigModal] = useState<boolean>(false);
  const [configTargetCount, setConfigTargetCount] = useState<number>(20);
  const [configTargetDuration, setConfigTargetDuration] = useState<number>(60);
  const [configSubjects, setConfigSubjects] = useState<string[]>(['ips', 'maths', 'webdev']);

  // Add task modal
  const [showAddTaskModal, setShowAddTaskModal] = useState<boolean>(false);
  const [newTaskTitle, setNewTaskTitle] = useState<string>('');
  const [newTaskSubject, setNewTaskSubject] = useState<string>('ips');
  const [newTaskCount, setNewTaskCount] = useState<number>(5);

  const loadData = async () => {
    setLoading(true);
    try {
      const [r, recs, revs] = await Promise.all([
        api.getDailyRoutine(selectedDate),
        api.getStudyRecommendations(8),
        api.getDueRevisions(10)
      ]);
      setRoutine(r);
      if (r) {
        setConfigTargetCount(r.target_count);
        setConfigTargetDuration(r.target_duration_minutes);
        setConfigSubjects(r.focus_subjects || ['ips', 'maths', 'webdev']);
      }
      setRecommendations(recs);
      setRevisions(revs);
    } catch (e) {
      console.error('Failed to load study plan', e);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    loadData();
  }, [selectedDate]);

  const toggleTask = async (task: DailyTargetTask) => {
    const updated = await api.updateRoutineTask(task.id, {
      is_completed: !task.is_completed,
      completed_count: !task.is_completed ? task.target_count : 0
    });
    if (updated && routine) {
      setRoutine({
        ...routine,
        tasks: routine.tasks.map((t) => (t.id === task.id ? updated : t)),
        completed_count: !task.is_completed
          ? routine.completed_count + 1
          : Math.max(0, routine.completed_count - 1)
      });
    }
  };

  const handleSaveConfig = async () => {
    const updated = await api.configureDailyRoutine({
      target_date: selectedDate,
      target_count: configTargetCount,
      target_duration_minutes: configTargetDuration,
      focus_subjects: configSubjects
    });
    if (updated) {
      setRoutine(updated);
      setShowConfigModal(false);
    }
  };

  const handleAddTask = async () => {
    if (!newTaskTitle.trim()) return;
    const task = await api.addRoutineTask({
      title: newTaskTitle.trim(),
      subject_id: newTaskSubject,
      target_count: newTaskCount
    });
    if (task && routine) {
      setRoutine({
        ...routine,
        tasks: [...routine.tasks, task]
      });
      setShowAddTaskModal(false);
      setNewTaskTitle('');
    }
  };

  const handlePostponeRevision = async (itemId: string) => {
    const updated = await api.postponeRevision(itemId, 1);
    if (updated) {
      setRevisions(revisions.filter((r) => r.id !== itemId));
    }
  };

  const handleCompleteRevision = async (itemId: string) => {
    const updated = await api.completeRevision(itemId);
    if (updated) {
      setRevisions(revisions.filter((r) => r.id !== itemId));
    }
  };

  const handleDismissRevision = async (itemId: string) => {
    const updated = await api.dismissRevision(itemId);
    if (updated) {
      setRevisions(revisions.filter((r) => r.id !== itemId));
    }
  };

  const getSubjectIcon = (subjectId?: string | null) => {
    if (subjectId === 'ips') return { icon: Code2, color: 'var(--accent-ips)' };
    if (subjectId === 'webdev') return { icon: Globe, color: 'var(--accent-web)' };
    return { icon: Sigma, color: 'var(--accent-maths)' };
  };

  // 7-day mini calendar centered around today
  const today = new Date();
  const calendarDays = Array.from({ length: 7 }, (_, i) => {
    const d = new Date(today);
    d.setDate(today.getDate() - 3 + i);
    const dateStr = d.toISOString().split('T')[0];
    const dayName = d.toLocaleDateString('en-US', { weekday: 'short' });
    const dayNum = d.getDate();
    return { dateStr, dayName, dayNum };
  });

  return (
    <div
      style={{
        padding: '20px 24px',
        overflowY: 'auto',
        height: 'calc(100vh - var(--header-height))',
        backgroundColor: 'var(--bg-app)',
        maxWidth: '960px',
        margin: '0 auto'
      }}
    >
      {/* Header */}
      <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', marginBottom: '18px' }}>
        <div>
          <h1 style={{ fontSize: '18px', fontWeight: 700, color: 'var(--text-main)', letterSpacing: '-0.01em' }}>
            Personalised Study Planner & Daily Routine
          </h1>
          <p style={{ fontSize: '11px', color: 'var(--text-secondary)', marginTop: '2px' }}>
            Intelligent recommendations derived from syllabus hierarchy, weak topics, and spaced revision intervals.
          </p>
        </div>

        <button
          onClick={() => setShowConfigModal(true)}
          className="btn-secondary"
          style={{
            display: 'flex',
            alignItems: 'center',
            gap: '6px',
            padding: '5px 12px',
            fontSize: '11.5px',
            borderRadius: 'var(--radius-md)'
          }}
        >
          <Settings size={13} />
          <span>Configure Routine</span>
        </button>
      </div>

      {/* Mini Calendar Bar */}
      <div
        className="surface-card"
        style={{
          padding: '14px 18px',
          marginBottom: '18px'
        }}
      >
        <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', marginBottom: '12px' }}>
          <span style={{ fontSize: '12px', fontWeight: 700, color: 'var(--text-main)', letterSpacing: '0.02em' }}>
            Daily Routine Tracker
          </span>
          <span style={{ fontSize: '11px', color: 'var(--accent-teal)', fontFamily: 'var(--font-mono)' }}>
            Target: {routine?.target_count || 20} Qs &bull; {routine?.target_duration_minutes || 60} mins
          </span>
        </div>

        {/* Days Row */}
        <div style={{ display: 'grid', gridTemplateColumns: 'repeat(7, 1fr)', gap: '8px' }}>
          {calendarDays.map((d) => {
            const isSelected = selectedDate === d.dateStr;
            return (
              <div
                key={d.dateStr}
                onClick={() => setSelectedDate(d.dateStr)}
                style={{
                  display: 'flex',
                  flexDirection: 'column',
                  alignItems: 'center',
                  padding: '8px 4px',
                  borderRadius: 'var(--radius-sm)',
                  border: isSelected ? '1px solid var(--accent-teal)' : '1px solid var(--border-app)',
                  backgroundColor: isSelected ? 'var(--accent-teal)' : 'var(--bg-surface-elevated)',
                  color: isSelected ? '#061617' : 'var(--text-secondary)',
                  cursor: 'pointer',
                  transition: 'all var(--transition-fast)'
                }}
              >
                <span style={{ fontSize: '9.5px', opacity: isSelected ? 0.9 : 0.7, marginBottom: '2px' }}>
                  {d.dayName}
                </span>
                <span style={{ fontSize: '13px', fontFamily: 'var(--font-mono)', fontWeight: 700 }}>
                  {d.dayNum}
                </span>
              </div>
            );
          })}
        </div>
      </div>

      {/* Routine Tasks */}
      <div className="surface-card" style={{ padding: '16px 18px', marginBottom: '20px' }}>
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '14px' }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: '8px' }}>
            <h3 style={{ fontSize: '13px', fontWeight: 600, color: 'var(--text-main)' }}>
              Practice Routine for {selectedDate}
            </h3>
            <span
              style={{
                fontSize: '10.5px',
                fontFamily: 'var(--font-mono)',
                backgroundColor: 'var(--bg-surface-elevated)',
                padding: '2px 8px',
                borderRadius: 'var(--radius-sm)',
                color: 'var(--accent-teal)'
              }}
            >
              {routine?.completed_count || 0}/{routine?.tasks.length || 0} completed
            </span>
          </div>

          <button
            onClick={() => setShowAddTaskModal(true)}
            style={{
              background: 'none',
              border: '1px solid var(--border-app)',
              borderRadius: 'var(--radius-sm)',
              padding: '3px 8px',
              fontSize: '11px',
              color: 'var(--accent-teal)',
              display: 'flex',
              alignItems: 'center',
              gap: '4px',
              cursor: 'pointer'
            }}
          >
            <Plus size={12} />
            <span>Add Task</span>
          </button>
        </div>

        {routine?.tasks && routine.tasks.length > 0 ? (
          <div style={{ display: 'flex', flexDirection: 'column', gap: '8px' }}>
            {routine.tasks.map((task) => {
              const { icon: Icon, color } = getSubjectIcon(task.subject_id);
              return (
                <div
                  key={task.id}
                  onClick={() => toggleTask(task)}
                  style={{
                    padding: '10px 14px',
                    borderRadius: 'var(--radius-md)',
                    backgroundColor: 'var(--bg-surface-elevated)',
                    border: '1px solid var(--border-app)',
                    display: 'flex',
                    alignItems: 'center',
                    justifyContent: 'space-between',
                    cursor: 'pointer',
                    transition: 'all 0.15s ease'
                  }}
                >
                  <div style={{ display: 'flex', alignItems: 'center', gap: '12px' }}>
                    <div>
                      {task.is_completed ? (
                        <CheckSquare size={16} color="var(--accent-teal)" />
                      ) : (
                        <Square size={16} color="var(--border-app)" />
                      )}
                    </div>
                    <div
                      style={{
                        width: '24px',
                        height: '24px',
                        borderRadius: 'var(--radius-sm)',
                        backgroundColor: 'var(--bg-app)',
                        display: 'flex',
                        alignItems: 'center',
                        justifyContent: 'center'
                      }}
                    >
                      <Icon size={13} color={color} />
                    </div>
                    <span
                      style={{
                        fontSize: '12.5px',
                        fontWeight: 600,
                        color: task.is_completed ? 'var(--text-subtle)' : 'var(--text-main)',
                        textDecoration: task.is_completed ? 'line-through' : 'none'
                      }}
                    >
                      {task.title}
                    </span>
                  </div>

                  <span
                    style={{
                      fontSize: '10.5px',
                      fontFamily: 'var(--font-mono)',
                      color: 'var(--text-secondary)',
                      backgroundColor: 'var(--bg-app)',
                      padding: '2px 8px',
                      borderRadius: 'var(--radius-sm)'
                    }}
                  >
                    {task.target_count} Qs
                  </span>
                </div>
              );
            })}
          </div>
        ) : (
          <div style={{ padding: '20px', textAlign: 'center', color: 'var(--text-subtle)', fontSize: '11.5px' }}>
            No routine tasks planned for this date. Click "Add Task" to create one.
          </div>
        )}
      </div>

      {/* Two columns: Recommendations & Spaced Revisions */}
      <div style={{ display: 'grid', gridTemplateColumns: '1.2fr 1fr', gap: '16px' }}>
        {/* Left: AI & Syllabus Recommendations */}
        <div className="surface-card" style={{ padding: '16px 18px' }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: '6px', marginBottom: '14px' }}>
            <Sparkles size={15} color="var(--accent-teal)" />
            <h3 style={{ fontSize: '13px', fontWeight: 600, color: 'var(--text-main)' }}>
              Intelligent Study Recommendations
            </h3>
          </div>

          {recommendations.length > 0 ? (
            <div style={{ display: 'flex', flexDirection: 'column', gap: '10px' }}>
              {recommendations.map((rec) => {
                const { icon: Icon, color } = getSubjectIcon(rec.subject_id);
                return (
                  <div
                    key={rec.id}
                    style={{
                      backgroundColor: 'var(--bg-surface-elevated)',
                      border: '1px solid var(--border-app)',
                      borderRadius: 'var(--radius-md)',
                      padding: '12px 14px'
                    }}
                  >
                    <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '6px' }}>
                      <div style={{ display: 'flex', alignItems: 'center', gap: '6px' }}>
                        <Icon size={13} color={color} />
                        <span style={{ fontSize: '12px', fontWeight: 700, color: 'var(--text-main)' }}>
                          {rec.topic_title}
                        </span>
                      </div>
                      <span
                        style={{
                          fontSize: '9.5px',
                          fontWeight: 700,
                          padding: '2px 6px',
                          borderRadius: 'var(--radius-sm)',
                          backgroundColor:
                            rec.priority === 'high'
                              ? 'rgba(239, 83, 80, 0.15)'
                              : rec.priority === 'medium'
                              ? 'rgba(233, 154, 61, 0.15)'
                              : 'rgba(38, 166, 154, 0.15)',
                          color:
                            rec.priority === 'high'
                              ? 'var(--status-error)'
                              : rec.priority === 'medium'
                              ? 'var(--accent-ips)'
                              : 'var(--accent-teal)'
                        }}
                      >
                        {rec.priority.toUpperCase()}
                      </span>
                    </div>

                    <p style={{ fontSize: '11px', color: 'var(--text-secondary)', marginBottom: '8px', lineHeight: 1.35 }}>
                      {rec.reason}
                    </p>

                    <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', fontSize: '10.5px' }}>
                      <div style={{ display: 'flex', gap: '10px', color: 'var(--text-subtle)' }}>
                        <span>⏱ ~{rec.suggested_duration_minutes}m</span>
                        {rec.prerequisites_met ? (
                          <span style={{ color: 'var(--status-success)' }}>✓ Prerequisites met</span>
                        ) : (
                          <span style={{ color: 'var(--accent-ips)' }}>⚠️ Prerequisites pending</span>
                        )}
                      </div>
                      <span style={{ fontSize: '10px', color: 'var(--text-subtle)', fontFamily: 'var(--font-mono)' }}>
                        Status: {rec.canonical_learning_status}
                      </span>
                    </div>
                  </div>
                );
              })}
            </div>
          ) : (
            <div style={{ padding: '30px', textAlign: 'center', color: 'var(--text-secondary)', fontSize: '11.5px' }}>
              All recommendations up to date. Keep practicing to discover new focus areas.
            </div>
          )}
        </div>

        {/* Right: Spaced Repetition Revision Queue */}
        <div className="surface-card" style={{ padding: '16px 18px' }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: '6px', marginBottom: '14px' }}>
            <RotateCcw size={14} color="var(--accent-ips)" />
            <h3 style={{ fontSize: '13px', fontWeight: 600, color: 'var(--text-main)' }}>
              Spaced Revision Queue
            </h3>
          </div>

          {revisions.length > 0 ? (
            <div style={{ display: 'flex', flexDirection: 'column', gap: '10px' }}>
              {revisions.map((item) => (
                <div
                  key={item.id}
                  style={{
                    backgroundColor: 'var(--bg-surface-elevated)',
                    border: '1px solid var(--border-app)',
                    borderRadius: 'var(--radius-md)',
                    padding: '10px 12px'
                  }}
                >
                  <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'baseline', marginBottom: '4px' }}>
                    <span style={{ fontSize: '12px', fontWeight: 600, color: 'var(--text-main)' }}>
                      {item.question_title}
                    </span>
                    <span style={{ fontSize: '9.5px', fontFamily: 'var(--font-mono)', color: 'var(--accent-ips)' }}>
                      +{item.interval_days}d interval
                    </span>
                  </div>

                  <p style={{ fontSize: '10.5px', color: 'var(--text-secondary)', marginBottom: '8px' }}>
                    {item.explanation || `Queued via ${item.reason.replace('_', ' ')} (review #${item.review_count})`}
                  </p>

                  <div style={{ display: 'flex', justifyContent: 'flex-end', gap: '6px' }}>
                    <button
                      onClick={() => handlePostponeRevision(item.id)}
                      style={{
                        background: 'none',
                        border: '1px solid var(--border-app)',
                        borderRadius: 'var(--radius-sm)',
                        padding: '2px 8px',
                        fontSize: '10px',
                        color: 'var(--text-secondary)',
                        cursor: 'pointer'
                      }}
                    >
                      Postpone 1d
                    </button>
                    <button
                      onClick={() => handleDismissRevision(item.id)}
                      style={{
                        background: 'none',
                        border: '1px solid var(--border-app)',
                        borderRadius: 'var(--radius-sm)',
                        padding: '2px 8px',
                        fontSize: '10px',
                        color: 'var(--status-error)',
                        cursor: 'pointer'
                      }}
                    >
                      Dismiss
                    </button>
                    <button
                      onClick={() => handleCompleteRevision(item.id)}
                      style={{
                        backgroundColor: 'var(--accent-teal)',
                        border: 'none',
                        borderRadius: 'var(--radius-sm)',
                        padding: '2px 8px',
                        fontSize: '10px',
                        color: '#061617',
                        fontWeight: 600,
                        cursor: 'pointer'
                      }}
                    >
                      Done
                    </button>
                  </div>
                </div>
              ))}
            </div>
          ) : (
            <div style={{ padding: '30px', textAlign: 'center', color: 'var(--text-subtle)', fontSize: '11.5px' }}>
              No revisions due for today. Great job staying consistent!
            </div>
          )}
        </div>
      </div>

      {/* Routine Config Modal */}
      {showConfigModal && (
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
              width: '400px',
              padding: '20px',
              borderRadius: 'var(--radius-lg)',
              border: '1px solid var(--border-bright)'
            }}
          >
            <h3 style={{ fontSize: '14px', fontWeight: 700, color: 'var(--text-main)', marginBottom: '14px' }}>
              Configure Daily Practice Routine
            </h3>

            <div style={{ marginBottom: '12px' }}>
              <label style={{ display: 'block', fontSize: '11px', color: 'var(--text-secondary)', marginBottom: '5px' }}>
                Daily Questions Target
              </label>
              <input
                type="number"
                min="5"
                max="100"
                value={configTargetCount}
                onChange={(e) => setConfigTargetCount(parseInt(e.target.value) || 20)}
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

            <div style={{ marginBottom: '16px' }}>
              <label style={{ display: 'block', fontSize: '11px', color: 'var(--text-secondary)', marginBottom: '5px' }}>
                Target Study Duration (Minutes)
              </label>
              <input
                type="number"
                min="10"
                max="360"
                step="5"
                value={configTargetDuration}
                onChange={(e) => setConfigTargetDuration(parseInt(e.target.value) || 60)}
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

            <div style={{ display: 'flex', justifyContent: 'flex-end', gap: '10px' }}>
              <button
                onClick={() => setShowConfigModal(false)}
                className="btn-secondary"
                style={{ padding: '6px 12px', fontSize: '11.5px' }}
              >
                Cancel
              </button>
              <button
                onClick={handleSaveConfig}
                className="btn-primary"
                style={{ padding: '6px 16px', fontSize: '11.5px' }}
              >
                Save Routine
              </button>
            </div>
          </div>
        </div>
      )}

      {/* Add Task Modal */}
      {showAddTaskModal && (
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
            <h3 style={{ fontSize: '14px', fontWeight: 700, color: 'var(--text-main)', marginBottom: '14px' }}>
              Add Daily Routine Task
            </h3>

            <div style={{ marginBottom: '12px' }}>
              <label style={{ display: 'block', fontSize: '11px', color: 'var(--text-secondary)', marginBottom: '5px' }}>
                Task Title
              </label>
              <input
                type="text"
                placeholder="e.g. Master Binary Search Trees & Arrays"
                value={newTaskTitle}
                onChange={(e) => setNewTaskTitle(e.target.value)}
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

            <div style={{ display: 'grid', gridTemplateColumns: '1.2fr 1fr', gap: '10px', marginBottom: '16px' }}>
              <div>
                <label style={{ display: 'block', fontSize: '11px', color: 'var(--text-secondary)', marginBottom: '5px' }}>
                  Subject
                </label>
                <select
                  value={newTaskSubject}
                  onChange={(e) => setNewTaskSubject(e.target.value)}
                  style={{
                    width: '100%',
                    backgroundColor: 'var(--bg-surface-elevated)',
                    border: '1px solid var(--border-app)',
                    borderRadius: 'var(--radius-md)',
                    padding: '6px 8px',
                    color: 'var(--text-main)',
                    fontSize: '12px'
                  }}
                >
                  <option value="ips">IPS — Java</option>
                  <option value="webdev">WebDev — JS</option>
                  <option value="maths">Mathematics</option>
                </select>
              </div>

              <div>
                <label style={{ display: 'block', fontSize: '11px', color: 'var(--text-secondary)', marginBottom: '5px' }}>
                  Target Qs
                </label>
                <input
                  type="number"
                  min="1"
                  max="50"
                  value={newTaskCount}
                  onChange={(e) => setNewTaskCount(parseInt(e.target.value) || 1)}
                  style={{
                    width: '100%',
                    backgroundColor: 'var(--bg-surface-elevated)',
                    border: '1px solid var(--border-app)',
                    borderRadius: 'var(--radius-md)',
                    padding: '6px 8px',
                    color: 'var(--text-main)',
                    fontSize: '12px',
                    boxSizing: 'border-box'
                  }}
                />
              </div>
            </div>

            <div style={{ display: 'flex', justifyContent: 'flex-end', gap: '10px' }}>
              <button
                onClick={() => setShowAddTaskModal(false)}
                className="btn-secondary"
                style={{ padding: '6px 12px', fontSize: '11.5px' }}
              >
                Cancel
              </button>
              <button
                onClick={handleAddTask}
                className="btn-primary"
                style={{ padding: '6px 16px', fontSize: '11.5px' }}
              >
                Add Task
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
};
