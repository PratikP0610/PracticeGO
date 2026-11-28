import React, { useState, useEffect, useCallback } from 'react';
import {
  ChevronRight,
  Upload,
  Check,
  X,
  AlertTriangle,
  Layers,
  BookOpen,
  Info,
  Sparkles,
  FileText,
  ArrowLeft
} from 'lucide-react';
import { SubjectId } from '../types';
import {
  api,
  BackendTopic,
  BackendMaterial,
  DocumentHierarchyData,
  StagedTopicsResponse,
  BatchTopicApprovalRequest,
  ApprovedTopic,
  ApprovedSubtopic,
  TopicProvenanceResponse
} from '../services/api';
import { OCRReviewWorkspace } from '../components/OCRReviewWorkspace';

// ============================================================================
// Memoized Components for Render Optimization (Phase 8 Directive)
// ============================================================================

interface CurriculumTopicCardProps {
  topic: BackendTopic;
  isExpanded: boolean;
  onToggleExpand: (id: string) => void;
  onOpenProvenance: (id: string) => void;
}

const CurriculumTopicCard = React.memo<CurriculumTopicCardProps>(({
  topic,
  isExpanded,
  onToggleExpand,
  onOpenProvenance
}) => {
  const completedCount = topic.completed_questions || 0;
  const totalCount = topic.total_questions || 0;

  const getStatusBadge = () => {
    if (topic.learning_status === 'mastered') {
      return (
        <div style={{ display: 'flex', alignItems: 'center', gap: '6px', color: 'var(--status-success)', fontFamily: 'var(--font-mono)', fontSize: '11.5px', fontWeight: 700 }}>
          <span>✓</span>
          <span>{completedCount}/{totalCount}</span>
        </div>
      );
    }
    if (topic.learning_status === 'currently_learning') {
      return (
        <div style={{ display: 'flex', alignItems: 'center', gap: '6px', color: 'var(--accent-ips)', fontFamily: 'var(--font-mono)', fontSize: '11.5px', fontWeight: 700 }}>
          <span style={{ width: '8px', height: '8px', borderRadius: '50%', border: '2px solid var(--accent-ips)' }} />
          <span>{completedCount}/{totalCount}</span>
        </div>
      );
    }
    return (
      <div style={{ display: 'flex', alignItems: 'center', gap: '6px', color: 'var(--text-dim)', fontFamily: 'var(--font-mono)', fontSize: '11.5px' }}>
        <span style={{ width: '8px', height: '8px', borderRadius: '50%', border: '1.5px solid var(--border-bright)' }} />
        <span>{completedCount}/{totalCount}</span>
      </div>
    );
  };

  return (
    <div
      className="surface-card"
      style={{
        overflow: 'hidden',
        border: isExpanded ? '1px solid var(--border-bright)' : '1px solid var(--border-app)'
      }}
    >
      {(topic.unit_title || topic.chapter_title) && (
        <div
          style={{
            padding: '4px 18px',
            backgroundColor: 'rgba(255, 255, 255, 0.02)',
            borderBottom: '1px solid var(--border-app)',
            display: 'flex',
            alignItems: 'center',
            gap: '8px',
            fontSize: '11px',
            color: 'var(--text-dim)'
          }}
        >
          {topic.unit_title && (
            <span style={{ fontWeight: 600, color: 'var(--accent-teal)' }}>
              {topic.unit_title}
            </span>
          )}
          {topic.unit_title && topic.chapter_title && <span>&bull;</span>}
          {topic.chapter_title && (
            <span style={{ color: 'var(--text-secondary)' }}>
              {topic.chapter_title}
            </span>
          )}
        </div>
      )}

      <div
        onClick={() => onToggleExpand(topic.id)}
        style={{
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'space-between',
          padding: '12px 18px',
          cursor: 'pointer'
        }}
      >
        <div style={{ display: 'flex', alignItems: 'center', gap: '10px' }}>
          <ChevronRight
            size={14}
            color="var(--text-secondary)"
            style={{
              transform: isExpanded ? 'rotate(90deg)' : 'none',
              transition: 'transform var(--transition-fast)'
            }}
          />
          <div>
            <span style={{ fontSize: '13px', fontWeight: 600, color: 'var(--text-main)' }}>
              {topic.title}
            </span>
            {topic.description && (
              <p style={{ margin: '2px 0 0 0', fontSize: '11.5px', color: 'var(--text-dim)' }}>
                {topic.description}
              </p>
            )}
          </div>
        </div>

        <div style={{ display: 'flex', alignItems: 'center', gap: '12px' }}>
          <button
            onClick={(e) => {
              e.stopPropagation();
              onOpenProvenance(topic.id);
            }}
            title="Inspect Source Provenance"
            style={{
              background: 'transparent',
              border: 'none',
              cursor: 'pointer',
              padding: '4px',
              color: 'var(--text-dim)',
              display: 'flex',
              alignItems: 'center',
              gap: '4px',
              fontSize: '10.5px'
            }}
          >
            <Info size={13} />
            <span>Source</span>
          </button>
          {getStatusBadge()}
        </div>
      </div>

      {isExpanded && (
        <div
          style={{
            padding: '8px 18px 14px 40px',
            display: 'flex',
            flexDirection: 'column',
            gap: '6px',
            borderTop: '1px solid var(--border-app)',
            backgroundColor: 'rgba(0, 0, 0, 0.15)'
          }}
        >
          {topic.subtopics && topic.subtopics.length > 0 ? (
            topic.subtopics.map((sub, i) => (
              <div
                key={sub.id || i}
                style={{
                  padding: '6px 12px',
                  backgroundColor: 'var(--bg-surface-elevated)',
                  borderRadius: 'var(--radius-sm)',
                  fontSize: '11.5px',
                  color: 'var(--text-secondary)',
                  display: 'flex',
                  alignItems: 'center',
                  justifyContent: 'space-between',
                  border: '1px solid var(--border-app)'
                }}
              >
                <div style={{ display: 'flex', alignItems: 'center', gap: '8px' }}>
                  <span style={{ color: 'var(--accent-teal)' }}>&bull;</span>
                  <span style={{ color: 'var(--text-main)' }}>{sub.title}</span>
                </div>
                {sub.source_page && (
                  <span
                    style={{
                      fontSize: '10px',
                      color: 'var(--text-dim)',
                      backgroundColor: 'rgba(255, 255, 255, 0.04)',
                      padding: '2px 6px',
                      borderRadius: '4px',
                      fontFamily: 'var(--font-mono)'
                    }}
                  >
                    Page {sub.source_page}
                  </span>
                )}
              </div>
            ))
          ) : (
            <div style={{ fontSize: '11.5px', color: 'var(--text-dim)', fontStyle: 'italic', padding: '4px 0' }}>
              No subtopics defined.
            </div>
          )}
        </div>
      )}
    </div>
  );
});

interface StagedTopicCardProps {
  top: any;
  isApproved: boolean;
  onToggleApprove: (tempId: string, checked: boolean) => void;
  titleValue: string;
  onTitleChange: (tempId: string, val: string) => void;
  isLinkedToExisting: boolean;
  onToggleLinkToExisting: (tempId: string, checked: boolean) => void;
  approvedSubtopicKeys: Set<string>;
  onToggleSubtopic: (key: string, checked: boolean) => void;
  editedSubtopicTitles: Record<string, string>;
  onSubtopicTitleChange: (key: string, val: string) => void;
}

const StagedTopicCard = React.memo<StagedTopicCardProps>(({
  top,
  isApproved,
  onToggleApprove,
  titleValue,
  onTitleChange,
  isLinkedToExisting,
  onToggleLinkToExisting,
  approvedSubtopicKeys,
  onToggleSubtopic,
  editedSubtopicTitles,
  onSubtopicTitleChange
}) => {
  return (
    <div
      style={{
        padding: '14px',
        backgroundColor: isApproved ? 'var(--bg-surface-elevated)' : 'rgba(255, 255, 255, 0.01)',
        borderRadius: 'var(--radius-sm)',
        border: isApproved ? '1px solid var(--border-bright)' : '1px solid var(--border-app)',
        opacity: isApproved ? 1 : 0.6,
        transition: 'all var(--transition-fast)'
      }}
    >
      <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', marginBottom: '8px' }}>
        <div style={{ display: 'flex', alignItems: 'center', gap: '8px', fontSize: '11px', color: 'var(--accent-teal)' }}>
          {top.unit_title && <span>{top.unit_title}</span>}
          {top.unit_title && top.chapter_title && <span>&bull;</span>}
          {top.chapter_title && <span style={{ color: 'var(--text-secondary)' }}>{top.chapter_title}</span>}
        </div>

        <div style={{ display: 'flex', alignItems: 'center', gap: '6px' }}>
          {top.is_uncertain ? (
            <span
              style={{
                fontSize: '10px',
                fontWeight: 600,
                padding: '2px 6px',
                borderRadius: '3px',
                backgroundColor: 'rgba(245, 158, 11, 0.15)',
                color: '#f59e0b',
                border: '1px solid rgba(245, 158, 11, 0.3)',
                display: 'flex',
                alignItems: 'center',
                gap: '4px'
              }}
            >
              <AlertTriangle size={10} />
              Needs Review ({Math.round((top.confidence_score ?? 0.65) * 100)}%)
            </span>
          ) : (
            <span
              style={{
                fontSize: '10px',
                fontWeight: 600,
                padding: '2px 6px',
                borderRadius: '3px',
                backgroundColor: 'rgba(16, 185, 129, 0.15)',
                color: '#10b981',
                border: '1px solid rgba(16, 185, 129, 0.3)',
                display: 'flex',
                alignItems: 'center',
                gap: '4px'
              }}
            >
              <Check size={10} />
              High Confidence ({Math.round((top.confidence_score ?? 0.95) * 100)}%)
            </span>
          )}
        </div>
      </div>

      {top.is_uncertain && top.flag_reason && (
        <div
          style={{
            fontSize: '11px',
            color: '#f59e0b',
            backgroundColor: 'rgba(245, 158, 11, 0.08)',
            padding: '4px 8px',
            borderRadius: '4px',
            marginBottom: '8px'
          }}
        >
          <strong>Note:</strong> {top.flag_reason}
        </div>
      )}

      <div style={{ display: 'flex', alignItems: 'center', gap: '10px', marginBottom: '8px' }}>
        <input
          type="checkbox"
          checked={isApproved}
          onChange={(e) => onToggleApprove(top.temp_id, e.target.checked)}
          style={{ cursor: 'pointer', width: '15px', height: '15px' }}
        />
        <input
          type="text"
          value={titleValue}
          onChange={(e) => onTitleChange(top.temp_id, e.target.value)}
          style={{
            flex: 1,
            padding: '6px 10px',
            backgroundColor: 'rgba(0, 0, 0, 0.3)',
            border: '1px solid var(--border-app)',
            borderRadius: 'var(--radius-sm)',
            color: 'var(--text-white)',
            fontSize: '13px',
            fontWeight: 600
          }}
        />
        {top.source_pages && top.source_pages.length > 0 && (
          <span
            style={{
              fontSize: '10.5px',
              color: 'var(--text-dim)',
              backgroundColor: 'rgba(255, 255, 255, 0.04)',
              padding: '3px 8px',
              borderRadius: '4px',
              fontFamily: 'var(--font-mono)'
            }}
          >
            p. {top.source_pages.join(', ')}
          </span>
        )}
      </div>

      {top.source_snippet && (
        <div
          style={{
            fontSize: '11px',
            color: 'var(--text-dim)',
            fontStyle: 'italic',
            margin: '0 0 8px 25px',
            overflow: 'hidden',
            textOverflow: 'ellipsis',
            whiteSpace: 'nowrap'
          }}
          title={top.source_snippet}
        >
          Context: "{top.source_snippet}"
        </div>
      )}

      {top.is_potential_duplicate && (
        <div
          style={{
            margin: '8px 0 10px 25px',
            padding: '6px 10px',
            backgroundColor: 'rgba(234, 179, 8, 0.1)',
            border: '1px solid rgba(234, 179, 8, 0.3)',
            borderRadius: '4px',
            fontSize: '11px',
            color: '#facc15'
          }}
        >
          <div style={{ fontWeight: 600 }}>{top.duplicate_reason}</div>
          {top.matched_topic_id && !top.has_existing_attempts && (
            <label style={{ display: 'flex', alignItems: 'center', gap: '6px', marginTop: '4px', cursor: 'pointer' }}>
              <input
                type="checkbox"
                checked={isLinkedToExisting}
                onChange={(e) => onToggleLinkToExisting(top.temp_id, e.target.checked)}
              />
              <span>Link citations to existing topic instead of creating duplicate</span>
            </label>
          )}
        </div>
      )}

      {top.subtopics && top.subtopics.length > 0 && (
        <div style={{ marginLeft: '25px', display: 'flex', flexDirection: 'column', gap: '6px' }}>
          <span style={{ fontSize: '11px', color: 'var(--text-dim)', fontWeight: 500 }}>
            Subtopics ({top.subtopics.length}):
          </span>
          {top.subtopics.map((sub: any, sIdx: number) => {
            const k = `${top.temp_id}_sub_${sIdx}`;
            const isSubApproved = approvedSubtopicKeys.has(k);

            return (
              <div
                key={k}
                style={{
                  display: 'flex',
                  alignItems: 'center',
                  gap: '8px',
                  fontSize: '11.5px'
                }}
              >
                <input
                  type="checkbox"
                  disabled={!isApproved}
                  checked={isSubApproved && isApproved}
                  onChange={(e) => onToggleSubtopic(k, e.target.checked)}
                  style={{ cursor: 'pointer' }}
                />
                <input
                  type="text"
                  disabled={!isApproved}
                  value={editedSubtopicTitles[k] ?? sub.title}
                  onChange={(e) => onSubtopicTitleChange(k, e.target.value)}
                  style={{
                    flex: 1,
                    padding: '4px 8px',
                    backgroundColor: 'rgba(0, 0, 0, 0.2)',
                    border: '1px solid var(--border-app)',
                    borderRadius: 'var(--radius-sm)',
                    color: isApproved ? 'var(--text-secondary)' : 'var(--text-dim)',
                    fontSize: '11.5px'
                  }}
                />
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
});

export const SyllabusPage: React.FC = () => {
  const [selectedSubject, setSelectedSubject] = useState<SubjectId>('ips');
  const [expandedTopicId, setExpandedTopicId] = useState<string>('');
  const [topics, setTopics] = useState<BackendTopic[]>([]);
  const [loading, setLoading] = useState<boolean>(true);

  // PDF-Centric Primary State
  const [subjectMaterials, setSubjectMaterials] = useState<BackendMaterial[]>([]);
  const [selectedDocumentId, setSelectedDocumentId] = useState<string | null>(null);
  const [documentHierarchy, setDocumentHierarchy] = useState<DocumentHierarchyData | null>(null);
  const [isLoadingHierarchy, setIsLoadingHierarchy] = useState<boolean>(false);

  // Modal / Review Workflow State
  const [isModalOpen, setIsModalOpen] = useState<boolean>(false);
  const [materials, setMaterials] = useState<BackendMaterial[]>([]);
  const [selectedMaterialId, setSelectedMaterialId] = useState<string>('');
  const [uploadFile, setUploadFile] = useState<File | null>(null);
  const [pasteNotes, setPasteNotes] = useState<string>('');
  const [pasteTitle, setPasteTitle] = useState<string>('');
  const [ingestMode, setIngestMode] = useState<'existing' | 'upload' | 'text'>('existing');
  const [isProcessing, setIsProcessing] = useState<boolean>(false);

  // Staged Review State
  const [stagedResponse, setStagedResponse] = useState<StagedTopicsResponse | null>(null);
  const [approvedTopicIds, setApprovedTopicIds] = useState<Set<string>>(new Set());
  const [approvedSubtopicKeys, setApprovedSubtopicKeys] = useState<Set<string>>(new Set());
  const [editedTitles, setEditedTitles] = useState<Record<string, string>>({});
  const [editedDescriptions, setEditedDescriptions] = useState<Record<string, string>>({});
  const [editedSubtopicTitles, setEditedSubtopicTitles] = useState<Record<string, string>>({});
  const [linkToExisting, setLinkToExisting] = useState<Record<string, boolean>>({});
  const [showUnclassified, setShowUnclassified] = useState<boolean>(false);

  // OCR Review Workspace State
  const [reviewingDocumentId, setReviewingDocumentId] = useState<string | null>(null);
  const [reviewingDocumentTitle, setReviewingDocumentTitle] = useState<string>('');

  // Provenance Viewer State
  const [viewingProvenanceId, setViewingProvenanceId] = useState<string | null>(null);
  const [provenanceData, setProvenanceData] = useState<TopicProvenanceResponse | null>(null);
  const [provenanceLoading, setProvenanceLoading] = useState<boolean>(false);

  // Notification Toast
  const [feedback, setFeedback] = useState<{ type: 'success' | 'error'; message: string } | null>(null);

  // Load topics from database
  const loadTopics = async (subj: SubjectId) => {
    setLoading(true);
    const res = await api.getTopics(subj);
    if (res && res.length > 0) {
      setTopics(res);
      if (!expandedTopicId && res.length > 0) {
        setExpandedTopicId(res[0].id);
      }
    } else {
      setTopics([]);
    }
    setLoading(false);
  };

  const loadMaterialsAndHierarchy = async (subj: SubjectId) => {
    try {
      const mats = await api.getMaterials(subj);
      const pdfs = (mats || []).filter(m => m.filename.toLowerCase().endsWith('.pdf'));
      setSubjectMaterials(pdfs);
      if (selectedDocumentId) {
        const exists = pdfs.some(p => p.id === selectedDocumentId);
        if (exists) {
          handleSelectDocument(selectedDocumentId);
        } else {
          setSelectedDocumentId(null);
          setDocumentHierarchy(null);
        }
      }
    } catch (e: any) {
      console.warn("Could not load subject materials:", e);
    }
  };

  const handleSelectDocument = async (docId: string) => {
    setSelectedDocumentId(docId);
    setIsLoadingHierarchy(true);
    setFeedback(null);
    try {
      const data = await api.getDocumentHierarchy(docId);
      setDocumentHierarchy(data);
    } catch (e: any) {
      setFeedback({ type: 'error', message: `Failed to load document hierarchy: ${e.message}` });
    } finally {
      setIsLoadingHierarchy(false);
    }
  };

  useEffect(() => {
    loadTopics(selectedSubject);
    loadMaterialsAndHierarchy(selectedSubject);
  }, [selectedSubject]);

  // Load materials when modal opens
  const openImportModal = async () => {
    setIsModalOpen(true);
    setStagedResponse(null);
    setFeedback(null);
    const mats = await api.getMaterials(selectedSubject);
    if (mats && mats.length > 0) {
      setMaterials(mats);
      setSelectedMaterialId(mats[0].id);
      setIngestMode('existing');
    } else {
      setMaterials([]);
      setIngestMode('upload');
    }
  };

  // OCR Review Workspace Triggers
  const handleOpenOCRWorkspace = async (docId: string, docTitle?: string) => {
    setIsProcessing(true);
    setFeedback(null);
    try {
      let rev = await api.getDocumentReview(docId);
      if (!rev?.has_ocr_run) {
        setFeedback({ type: 'success', message: 'Running native Apple Vision OCR on document pages...' });
        await api.runDocumentOCR(docId);
        rev = await api.getDocumentReview(docId);
      }
      setReviewingDocumentId(docId);
      setReviewingDocumentTitle(docTitle || 'Study Material');
      setIsModalOpen(false);
    } catch (e: any) {
      setFeedback({ type: 'error', message: `OCR initiation failed: ${e.message}` });
    } finally {
      setIsProcessing(false);
    }
  };

  const handleProceedFromOCRToSyllabus = async () => {
    if (!reviewingDocumentId) return;
    const docId = reviewingDocumentId;
    setReviewingDocumentId(null);
    setIsProcessing(true);
    setFeedback(null);
    try {
      const staged = await api.extractDocumentTopics(docId);
      if (!staged) {
        setFeedback({ type: 'error', message: 'Topic extraction failed for this document.' });
        setIsProcessing(false);
        return;
      }
      setStagedResponse(staged);
      setSelectedMaterialId(docId);

      const topicIds = new Set<string>();
      const subKeys = new Set<string>();
      const initialTitles: Record<string, string> = {};
      const initialDescs: Record<string, string> = {};
      const initialSubTitles: Record<string, string> = {};

      staged.topics.forEach((t) => {
        // High-confidence genuine topics selected by default; flagged/uncertain left for student discretion
        const isHighConfidence = !t.is_uncertain && (t.confidence_score ?? 1.0) >= 0.7;
        if (isHighConfidence) {
          topicIds.add(t.temp_id);
        }
        initialTitles[t.temp_id] = t.title;
        initialDescs[t.temp_id] = t.description || '';
        t.subtopics.forEach((s, sIdx) => {
          const k = `${t.temp_id}_sub_${sIdx}`;
          if (isHighConfidence) {
            subKeys.add(k);
          }
          initialSubTitles[k] = s.title;
        });
      });

      setApprovedTopicIds(topicIds);
      setApprovedSubtopicKeys(subKeys);
      setEditedTitles(initialTitles);
      setEditedDescriptions(initialDescs);
      setEditedSubtopicTitles(initialSubTitles);
      setIsModalOpen(true);
    } catch (err: any) {
      setFeedback({ type: 'error', message: err.message });
    } finally {
      setIsProcessing(false);
    }
  };

  // Ingest or select material and extract topics
  const handleExtract = async () => {
    setIsProcessing(true);
    setFeedback(null);
    let docId = selectedMaterialId;

    try {
      if (ingestMode === 'upload') {
        if (!uploadFile) {
          setFeedback({ type: 'error', message: 'Please select a PDF, TXT, or MD file to upload.' });
          setIsProcessing(false);
          return;
        }
        try {
          const uploaded = await api.uploadMaterial(uploadFile, selectedSubject);
          if (!uploaded || !uploaded.id) {
            setFeedback({ type: 'error', message: 'Upload failed: Server did not return document record.' });
            setIsProcessing(false);
            return;
          }
          docId = uploaded.id;
        } catch (uploadErr: any) {
          setFeedback({ type: 'error', message: `Upload failed: ${uploadErr.message || 'Unknown network error'}` });
          setIsProcessing(false);
          return;
        }
      } else if (ingestMode === 'text') {
        if (!pasteNotes.trim() || !pasteTitle.trim()) {
          setFeedback({ type: 'error', message: 'Please enter both notes title and content.' });
          setIsProcessing(false);
          return;
        }
        try {
          const textDoc = await api.ingestTextMaterial(selectedSubject, pasteTitle.trim(), pasteNotes.trim());
          if (!textDoc || !textDoc.id) {
            setFeedback({ type: 'error', message: 'Ingestion failed: Server did not return document record.' });
            setIsProcessing(false);
            return;
          }
          docId = textDoc.id;
        } catch (textErr: any) {
          setFeedback({ type: 'error', message: `Notes ingestion failed: ${textErr.message || 'Unknown network error'}` });
          setIsProcessing(false);
          return;
        }
      }

      if (!docId) {
        setFeedback({ type: 'error', message: 'No study material selected.' });
        setIsProcessing(false);
        return;
      }

      // Extract topics
      let staged: StagedTopicsResponse;
      try {
        staged = await api.extractDocumentTopics(docId);
        if (!staged) {
          setFeedback({ type: 'error', message: 'Topic extraction failed: No syllabus structure returned.' });
          setIsProcessing(false);
          return;
        }
        setStagedResponse(staged);
      } catch (extractErr: any) {
        setFeedback({ type: 'error', message: `Topic extraction failed: ${extractErr.message || 'Parsing error'}` });
        setIsProcessing(false);
        return;
      }
      // Select all topics and subtopics by default
      const topicIds = new Set<string>();
      const subKeys = new Set<string>();
      const initialTitles: Record<string, string> = {};
      const initialDescs: Record<string, string> = {};
      const initialSubTitles: Record<string, string> = {};

      staged.topics.forEach((t) => {
        // High-confidence genuine topics selected by default; flagged/uncertain left for student discretion
        const isHighConfidence = !t.is_uncertain && (t.confidence_score ?? 1.0) >= 0.7;
        if (isHighConfidence) {
          topicIds.add(t.temp_id);
        }
        initialTitles[t.temp_id] = t.title;
        initialDescs[t.temp_id] = t.description || '';
        t.subtopics.forEach((s, sIdx) => {
          const k = `${t.temp_id}_sub_${sIdx}`;
          if (isHighConfidence) {
            subKeys.add(k);
          }
          initialSubTitles[k] = s.title;
        });
      });

      setApprovedTopicIds(topicIds);
      setApprovedSubtopicKeys(subKeys);
      setEditedTitles(initialTitles);
      setEditedDescriptions(initialDescs);
      setEditedSubtopicTitles(initialSubTitles);
    } catch (err: any) {
      setFeedback({ type: 'error', message: `Extraction error: ${err.message || 'Unknown error'}` });
    } finally {
      setIsProcessing(false);
    }
  };

  // Submit batch approval
  const handleBatchApprove = async () => {
    if (isProcessing) return; // Guard against concurrent or repeated clicks
    if (!stagedResponse) return;

    setIsProcessing(true);
    setFeedback(null);

    const approvedTopicsList: ApprovedTopic[] = [];
    const rejectedTempIds: string[] = [];

    stagedResponse.topics.forEach((t) => {
      if (!approvedTopicIds.has(t.temp_id)) {
        rejectedTempIds.push(t.temp_id);
        return;
      }

      const subs: ApprovedSubtopic[] = [];
      t.subtopics.forEach((s, sIdx) => {
        const k = `${t.temp_id}_sub_${sIdx}`;
        if (approvedSubtopicKeys.has(k)) {
          subs.push({
            title: editedSubtopicTitles[k] || s.title,
            raw_text: s.raw_text,
            source_page: s.source_page,
            source_chunk_id: s.source_chunk_id,
            sort_order: s.sort_order
          });
        }
      });

      approvedTopicsList.push({
        temp_id: t.temp_id,
        existing_topic_id: linkToExisting[t.temp_id] ? t.matched_topic_id : undefined,
        title: editedTitles[t.temp_id] || t.title,
        unit_title: t.unit_title,
        chapter_title: t.chapter_title,
        description: editedDescriptions[t.temp_id] || t.description,
        learning_status: 'not_started',
        sort_order: t.sort_order,
        explicit_prerequisites: t.explicit_prerequisites,
        subtopics: subs,
        source_pages: t.source_pages,
        source_chunk_ids: t.source_chunk_ids,
        source_snippet: t.source_snippet,
        unit_source_page: t.unit_source_page,
        unit_source_chunk_id: t.unit_source_chunk_id,
        unit_source_snippet: t.unit_source_snippet,
        chapter_source_page: t.chapter_source_page,
        chapter_source_chunk_id: t.chapter_source_chunk_id,
        chapter_source_snippet: t.chapter_source_snippet,
        confidence_score: t.confidence_score
      });
    });

    // Frontend validation: reject empty batch before sending network request
    if (approvedTopicsList.length === 0) {
      setFeedback({
        type: 'error',
        message: 'No topics are selected for approval. Please select at least one topic.'
      });
      setIsProcessing(false);
      return;
    }

    const payload: BatchTopicApprovalRequest = {
      document_id: stagedResponse.document_id,
      subject_id: stagedResponse.subject_id,
      topics: approvedTopicsList,
      rejected_temp_ids: rejectedTempIds
    };

    try {
      const res = await api.batchApproveTopics(payload);
      if (res && res.success && res.approved_topics_count > 0) {
        setFeedback({
          type: 'success',
          message: `Successfully saved ${res.approved_topics_count} topics and ${res.created_subtopics_count + res.reused_subtopics_count} subtopics to ${selectedSubject.toUpperCase()} syllabus.`
        });
        // Reload topics and close modal
        await loadTopics(selectedSubject);
        await loadMaterialsAndHierarchy(selectedSubject);
        setTimeout(() => {
          setIsModalOpen(false);
          setStagedResponse(null);
        }, 1500);
      } else {
        setFeedback({
          type: 'error',
          message: 'Batch approval failed: No topics were saved to the syllabus.'
        });
      }
    } catch (err: any) {
      setFeedback({
        type: 'error',
        message: `Batch approval failed: ${err.message || 'An unexpected error occurred'}`
      });
    } finally {
      setIsProcessing(false);
    }
  };

  // Inspect provenance
  const openProvenance = async (topicId: string) => {
    setViewingProvenanceId(topicId);
    setProvenanceLoading(true);
    const prov = await api.getTopicProvenance(topicId);
    setProvenanceData(prov);
    setProvenanceLoading(false);
  };

  // Performance-optimized stable callback handlers
  const handleToggleExpand = useCallback((id: string) => {
    setExpandedTopicId((prev) => (prev === id ? '' : id));
  }, []);

  const handleOpenProvenance = useCallback((id: string) => {
    openProvenance(id);
  }, []);

  const handleToggleApproveTopic = useCallback((tempId: string, checked: boolean) => {
    setApprovedTopicIds((prev) => {
      const next = new Set(prev);
      if (checked) next.add(tempId);
      else next.delete(tempId);
      return next;
    });
  }, []);

  const handleTitleChange = useCallback((tempId: string, val: string) => {
    setEditedTitles((prev) => ({ ...prev, [tempId]: val }));
  }, []);

  const handleToggleLinkToExisting = useCallback((tempId: string, checked: boolean) => {
    setLinkToExisting((prev) => ({ ...prev, [tempId]: checked }));
  }, []);

  const handleToggleSubtopic = useCallback((k: string, checked: boolean) => {
    setApprovedSubtopicKeys((prev) => {
      const next = new Set(prev);
      if (checked) next.add(k);
      else next.delete(k);
      return next;
    });
  }, []);

  const handleSubtopicTitleChange = useCallback((k: string, val: string) => {
    setEditedSubtopicTitles((prev) => ({ ...prev, [k]: val }));
  }, []);

  return (
    <div
      style={{
        padding: '20px 24px',
        overflowY: 'auto',
        height: 'calc(100vh - var(--header-height))',
        backgroundColor: 'var(--bg-app)',
        maxWidth: '860px',
        margin: '0 auto'
      }}
    >
      {/* Header */}
      <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', marginBottom: '20px' }}>
        <div>
          <h1 style={{ fontSize: '18px', fontWeight: 700, color: 'var(--text-white)', letterSpacing: '-0.01em', margin: 0 }}>
            Syllabus
          </h1>
          <p style={{ fontSize: '12px', color: 'var(--text-dim)', margin: '4px 0 0 0' }}>
            Structured 4-level academic hierarchy: Units &rarr; Chapters &rarr; Topics &rarr; Subtopics
          </p>
        </div>

        <button
          onClick={openImportModal}
          className="btn btn-outline btn-sm"
          style={{ borderColor: 'var(--border-bright)' }}
        >
          <Upload size={13} />
          <span>Import PDF / Notes</span>
        </button>
      </div>

      {/* Global Toast Feedback */}
      {feedback && (
        <div
          style={{
            padding: '10px 14px',
            borderRadius: 'var(--radius-sm)',
            fontSize: '12px',
            marginBottom: '16px',
            display: 'flex',
            alignItems: 'center',
            gap: '8px',
            backgroundColor: feedback.type === 'success' ? 'rgba(66, 189, 134, 0.12)' : 'rgba(239, 68, 68, 0.12)',
            border: `1px solid ${feedback.type === 'success' ? 'var(--status-success)' : '#ef4444'}`,
            color: feedback.type === 'success' ? 'var(--status-success)' : '#f87171'
          }}
        >
          {feedback.type === 'success' ? <Check size={14} /> : <AlertTriangle size={14} />}
          <span>{feedback.message}</span>
        </div>
      )}

      {/* Subject Tabs */}
      <div style={{ display: 'flex', gap: '6px', marginBottom: '18px' }}>
        {(['ips', 'webdev', 'maths'] as const).map((sub) => {
          const isActive = selectedSubject === sub;
          const labels: Record<string, string> = {
            ips: 'IPS — Java',
            webdev: 'Web Dev',
            maths: 'Mathematics'
          };
          return (
            <button
              key={sub}
              onClick={() => setSelectedSubject(sub)}
              style={{
                padding: '5px 14px',
                borderRadius: 'var(--radius-full)',
                fontSize: '11.5px',
                fontWeight: isActive ? 700 : 500,
                cursor: 'pointer',
                border: isActive ? '1px solid var(--accent-teal)' : '1px solid var(--border-app)',
                backgroundColor: isActive ? 'var(--accent-teal)' : 'var(--bg-surface-elevated)',
                color: isActive ? '#061617' : 'var(--text-secondary)',
                transition: 'all var(--transition-fast)'
              }}
            >
              {labels[sub]}
            </button>
          );
        })}
      </div>

      {/* PDF Materials Collection Section */}
      <div style={{ marginBottom: '22px' }}>
        <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', marginBottom: '10px' }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: '8px' }}>
            <FileText size={15} color="var(--accent-teal)" />
            <span style={{ fontSize: '12.5px', fontWeight: 700, color: 'var(--text-white)', textTransform: 'uppercase', letterSpacing: '0.05em' }}>
              Academic Study Materials ({subjectMaterials.length} PDFs)
            </span>
          </div>
          {selectedDocumentId && (
            <button
              onClick={() => {
                setSelectedDocumentId(null);
                setDocumentHierarchy(null);
              }}
              className="btn btn-outline btn-xs"
              style={{ display: 'flex', alignItems: 'center', gap: '4px', fontSize: '11px' }}
            >
              <ArrowLeft size={12} />
              <span>Show All Subject Topics</span>
            </button>
          )}
        </div>

        {subjectMaterials.length === 0 ? (
          <div
            className="surface-card"
            style={{
              padding: '20px',
              textAlign: 'center',
              border: '1px dashed var(--border-app)',
              backgroundColor: 'rgba(255, 255, 255, 0.01)'
            }}
          >
            <p style={{ fontSize: '12px', color: 'var(--text-dim)', margin: '0 0 10px 0' }}>
              No academic PDFs uploaded for {selectedSubject.toUpperCase()} yet.
            </p>
            <button onClick={openImportModal} className="btn btn-primary btn-xs">
              <Upload size={12} />
              <span>Upload Syllabus PDF</span>
            </button>
          </div>
        ) : (
          <div
            style={{
              display: 'grid',
              gridTemplateColumns: 'repeat(auto-fill, minmax(240px, 1fr))',
              gap: '10px'
            }}
          >
            {subjectMaterials.map((pdf) => {
              const isSelected = selectedDocumentId === pdf.id;
              return (
                <div
                  key={pdf.id}
                  onClick={() => handleSelectDocument(pdf.id)}
                  className="surface-card"
                  style={{
                    padding: '12px 14px',
                    borderRadius: 'var(--radius-md)',
                    backgroundColor: isSelected ? 'rgba(24, 182, 164, 0.12)' : 'var(--bg-surface-elevated)',
                    border: isSelected ? '1px solid var(--accent-teal)' : '1px solid var(--border-app)',
                    cursor: 'pointer',
                    display: 'flex',
                    flexDirection: 'column',
                    gap: '6px',
                    transition: 'all var(--transition-fast)'
                  }}
                >
                  <div style={{ display: 'flex', alignItems: 'center', gap: '8px' }}>
                    <FileText size={16} color="var(--accent-teal)" style={{ flexShrink: 0 }} />
                    <span
                      style={{
                        fontSize: '12.5px',
                        fontWeight: 600,
                        color: 'var(--text-white)',
                        overflow: 'hidden',
                        textOverflow: 'ellipsis',
                        whiteSpace: 'nowrap'
                      }}
                      title={pdf.filename}
                    >
                      {pdf.filename}
                    </span>
                  </div>
                  <div style={{ display: 'flex', alignItems: 'center', gap: '8px', fontSize: '11px', color: 'var(--text-dim)' }}>
                    <span>{pdf.page_count} pages</span>
                    <span>&bull;</span>
                    <span>{new Date(pdf.created_at).toLocaleDateString()}</span>
                  </div>
                  <div style={{ display: 'flex', gap: '6px', marginTop: '4px' }}>
                    <button
                      type="button"
                      onClick={(e) => {
                        e.stopPropagation();
                        handleSelectDocument(pdf.id);
                      }}
                      className={`btn btn-xs ${isSelected ? 'btn-primary' : 'btn-secondary'}`}
                      style={{ fontSize: '10.5px', padding: '3px 8px' }}
                    >
                      {isSelected ? 'Inspecting' : 'Inspect Hierarchy'}
                    </button>
                    <button
                      type="button"
                      onClick={(e) => {
                        e.stopPropagation();
                        handleOpenOCRWorkspace(pdf.id, pdf.filename);
                      }}
                      className="btn btn-outline btn-xs"
                      style={{ fontSize: '10.5px', padding: '3px 8px' }}
                    >
                      Review OCR
                    </button>
                  </div>
                </div>
              );
            })}

            {/* Quick Upload Action Card */}
            <div
              onClick={openImportModal}
              style={{
                padding: '12px 14px',
                borderRadius: 'var(--radius-md)',
                border: '1px dashed var(--border-app)',
                backgroundColor: 'rgba(255, 255, 255, 0.02)',
                cursor: 'pointer',
                display: 'flex',
                flexDirection: 'column',
                alignItems: 'center',
                justifyContent: 'center',
                gap: '6px',
                minHeight: '85px'
              }}
            >
              <Upload size={16} color="var(--accent-teal)" />
              <span style={{ fontSize: '11.5px', color: 'var(--accent-teal)', fontWeight: 600 }}>
                + Upload New PDF
              </span>
            </div>
          </div>
        )}
      </div>

      {/* Selected Document Academic Hierarchy View */}
      {selectedDocumentId && documentHierarchy ? (
        <div style={{ display: 'flex', flexDirection: 'column', gap: '14px' }}>
          {/* Document Hierarchy Banner */}
          <div
            className="surface-card"
            style={{
              padding: '12px 16px',
              backgroundColor: 'rgba(24, 182, 164, 0.08)',
              border: '1px solid rgba(24, 182, 164, 0.3)',
              borderRadius: 'var(--radius-md)',
              display: 'flex',
              alignItems: 'center',
              justifyContent: 'space-between'
            }}
          >
            <div>
              <div style={{ display: 'flex', alignItems: 'center', gap: '8px' }}>
                <FileText size={16} color="var(--accent-teal)" />
                <span style={{ fontSize: '13px', fontWeight: 700, color: 'var(--text-white)' }}>
                  Document Hierarchy: {documentHierarchy.filename}
                </span>
              </div>
              <div style={{ fontSize: '11px', color: 'var(--text-muted)', marginTop: '2px' }}>
                Hierarchy: PDF Document &rarr; Unit &rarr; Chapter &rarr; Topic &rarr; Subtopic &bull; ({documentHierarchy.total_topics} Topics, {documentHierarchy.total_subtopics} Subtopics)
              </div>
            </div>
            <div style={{ display: 'flex', gap: '6px' }}>
              <button
                onClick={() => handleOpenOCRWorkspace(documentHierarchy.document_id, documentHierarchy.filename)}
                className="btn btn-secondary btn-xs"
              >
                Review OCR
              </button>
            </div>
          </div>

          {isLoadingHierarchy ? (
            <div style={{ padding: '30px 0', textAlign: 'center', color: 'var(--text-dim)', fontSize: '13px' }}>
              Loading document hierarchy...
            </div>
          ) : documentHierarchy.units.length === 0 ? (
            <div className="surface-card" style={{ padding: '28px', textAlign: 'center' }}>
              <p style={{ fontSize: '12px', color: 'var(--text-dim)', margin: '0 0 12px 0' }}>
                No academic topics have been extracted and approved for this PDF yet.
              </p>
              <button
                onClick={() => {
                  setSelectedMaterialId(documentHierarchy.document_id);
                  setIngestMode('existing');
                  setIsModalOpen(true);
                }}
                className="btn btn-primary btn-sm"
              >
                Extract Topics from this PDF
              </button>
            </div>
          ) : (
            documentHierarchy.units.map((unit, uIdx) => (
              <div
                key={uIdx}
                className="surface-card"
                style={{
                  borderRadius: 'var(--radius-md)',
                  border: '1px solid var(--border-app)',
                  overflow: 'hidden'
                }}
              >
                {/* Unit Header */}
                <div
                  style={{
                    padding: '8px 16px',
                    backgroundColor: 'rgba(24, 182, 164, 0.05)',
                    borderBottom: '1px solid var(--border-app)',
                    display: 'flex',
                    alignItems: 'center',
                    gap: '8px',
                    fontSize: '12px',
                    fontWeight: 700,
                    color: 'var(--accent-teal)'
                  }}
                >
                  <Layers size={14} />
                  <span>{unit.unit_title}</span>
                </div>

                {/* Chapters inside Unit */}
                <div style={{ padding: '12px 16px', display: 'flex', flexDirection: 'column', gap: '12px' }}>
                  {unit.chapters.map((chap, cIdx) => (
                    <div key={cIdx} style={{ display: 'flex', flexDirection: 'column', gap: '8px' }}>
                      <div
                        style={{
                          fontSize: '11.5px',
                          fontWeight: 600,
                          color: 'var(--text-secondary)',
                          paddingBottom: '4px',
                          borderBottom: '1px solid rgba(255, 255, 255, 0.05)',
                          display: 'flex',
                          alignItems: 'center',
                          gap: '6px'
                        }}
                      >
                        <span style={{ color: 'var(--accent-teal)' }}>&bull;</span>
                        <span>{chap.chapter_title}</span>
                      </div>

                      {/* Topics inside Chapter */}
                      <div style={{ display: 'flex', flexDirection: 'column', gap: '6px', paddingLeft: '8px' }}>
                        {chap.topics.map((t) => (
                          <div
                            key={t.id}
                            style={{
                              padding: '10px 14px',
                              backgroundColor: 'var(--bg-surface-elevated)',
                              borderRadius: 'var(--radius-sm)',
                              border: '1px solid var(--border-app)',
                              display: 'flex',
                              flexDirection: 'column',
                              gap: '6px'
                            }}
                          >
                            <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between' }}>
                              <span style={{ fontSize: '12.5px', fontWeight: 600, color: 'var(--text-white)' }}>
                                {t.title}
                              </span>
                              <div style={{ display: 'flex', alignItems: 'center', gap: '8px' }}>
                                {t.source_pages && t.source_pages.length > 0 && (
                                  <span
                                    style={{
                                      fontSize: '10px',
                                      color: 'var(--text-dim)',
                                      backgroundColor: 'rgba(255, 255, 255, 0.04)',
                                      padding: '2px 6px',
                                      borderRadius: '4px',
                                      fontFamily: 'var(--font-mono)'
                                    }}
                                  >
                                    p. {t.source_pages.join(', ')}
                                  </span>
                                )}
                                <span
                                  style={{
                                    fontSize: '10px',
                                    padding: '2px 6px',
                                    borderRadius: '4px',
                                    fontWeight: 600,
                                    textTransform: 'uppercase',
                                    backgroundColor: t.learning_status === 'mastered'
                                      ? 'rgba(16, 185, 129, 0.15)'
                                      : 'rgba(255, 255, 255, 0.05)',
                                    color: t.learning_status === 'mastered'
                                      ? 'var(--status-success)'
                                      : 'var(--text-dim)'
                                  }}
                                >
                                  {t.learning_status}
                                </span>
                              </div>
                            </div>

                            {t.subtopics && t.subtopics.length > 0 && (
                              <div style={{ display: 'flex', flexWrap: 'wrap', gap: '6px', marginTop: '4px' }}>
                                {t.subtopics.map((sub) => (
                                  <span
                                    key={sub.id}
                                    style={{
                                      fontSize: '11px',
                                      padding: '2px 8px',
                                      borderRadius: 'var(--radius-sm)',
                                      backgroundColor: 'rgba(0, 0, 0, 0.25)',
                                      color: 'var(--text-secondary)',
                                      border: '1px solid var(--border-app)'
                                    }}
                                  >
                                    &bull; {sub.title}
                                  </span>
                                ))}
                              </div>
                            )}
                          </div>
                        ))}
                      </div>
                    </div>
                  ))}
                </div>
              </div>
            ))
          )}
        </div>
      ) : (
        /* Cumulative Curriculum Topics Tree */
        <div>
          <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', marginBottom: '10px' }}>
            <span style={{ fontSize: '12.5px', fontWeight: 700, color: 'var(--text-secondary)', textTransform: 'uppercase', letterSpacing: '0.05em' }}>
              All Approved Curriculum Topics ({topics.length})
            </span>
          </div>

          {loading ? (
            <div style={{ padding: '40px 0', textAlign: 'center', color: 'var(--text-dim)', fontSize: '13px' }}>
              Loading syllabus...
            </div>
          ) : topics.length === 0 ? (
            <div className="surface-card" style={{ padding: '36px 20px', textAlign: 'center' }}>
              <BookOpen size={28} color="var(--text-dim)" style={{ margin: '0 auto 12px auto' }} />
              <h3 style={{ fontSize: '14px', fontWeight: 600, color: 'var(--text-white)', marginBottom: '6px' }}>
                No topics found for this subject
              </h3>
              <p style={{ fontSize: '12px', color: 'var(--text-secondary)', marginBottom: '16px' }}>
                Import your syllabus PDF or lecture notes to extract structured Units, Chapters, and Topics.
              </p>
              <button onClick={openImportModal} className="btn btn-primary btn-sm">
                <Upload size={13} />
                <span>Import Study Material</span>
              </button>
            </div>
          ) : (
            <div style={{ display: 'flex', flexDirection: 'column', gap: '10px' }}>
              {topics.map((topic) => (
                <CurriculumTopicCard
                  key={topic.id}
                  topic={topic}
                  isExpanded={expandedTopicId === topic.id}
                  onToggleExpand={handleToggleExpand}
                  onOpenProvenance={handleOpenProvenance}
                />
              ))}
            </div>
          )}
        </div>
      )}

      {/* Review & Approval Modal */}
      {isModalOpen && (
        <div
          style={{
            position: 'fixed',
            inset: 0,
            backgroundColor: 'rgba(0, 0, 0, 0.75)',
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'center',
            zIndex: 1000,
            padding: '20px'
          }}
        >
          <div
            className="surface-card"
            style={{
              width: '100%',
              maxWidth: '780px',
              maxHeight: '90vh',
              display: 'flex',
              flexDirection: 'column',
              borderRadius: 'var(--radius-md)',
              border: '1px solid var(--border-bright)',
              overflow: 'hidden'
            }}
          >
            {/* Modal Header */}
            <div
              style={{
                padding: '16px 20px',
                borderBottom: '1px solid var(--border-app)',
                display: 'flex',
                alignItems: 'center',
                justifyContent: 'space-between'
              }}
            >
              <div style={{ display: 'flex', alignItems: 'center', gap: '10px' }}>
                <Layers size={18} color="var(--accent-teal)" />
                <h2 style={{ fontSize: '15px', fontWeight: 700, color: 'var(--text-white)', margin: 0 }}>
                  {stagedResponse ? 'Review & Approve Extracted Syllabus' : 'Import Syllabus Material'}
                </h2>
              </div>
              <button
                onClick={() => setIsModalOpen(false)}
                style={{ background: 'transparent', border: 'none', color: 'var(--text-dim)', cursor: 'pointer' }}
              >
                <X size={16} />
              </button>
            </div>

            {/* Modal Body */}
            <div style={{ padding: '20px', overflowY: 'auto', flex: 1 }}>
              {/* Step 1: Input / Selection View */}
              {!stagedResponse ? (
                <div>
                  <div style={{ display: 'flex', gap: '8px', marginBottom: '16px' }}>
                    <button
                      onClick={() => setIngestMode('existing')}
                      className={`btn btn-sm ${ingestMode === 'existing' ? 'btn-primary' : 'btn-outline'}`}
                    >
                      Uploaded Materials
                    </button>
                    <button
                      onClick={() => setIngestMode('upload')}
                      className={`btn btn-sm ${ingestMode === 'upload' ? 'btn-primary' : 'btn-outline'}`}
                    >
                      Upload File (PDF/TXT/MD)
                    </button>
                    <button
                      onClick={() => setIngestMode('text')}
                      className={`btn btn-sm ${ingestMode === 'text' ? 'btn-primary' : 'btn-outline'}`}
                    >
                      Paste Notes
                    </button>
                  </div>

                  {ingestMode === 'existing' && (
                    <div>
                      {materials.length === 0 ? (
                        <p style={{ fontSize: '12px', color: 'var(--text-dim)', fontStyle: 'italic' }}>
                          No materials found for this subject. Switch to "Upload File" to upload your syllabus.
                        </p>
                      ) : (
                        <div>
                          <label style={{ display: 'block', fontSize: '12px', color: 'var(--text-secondary)', marginBottom: '6px' }}>
                            Select Document to Extract:
                          </label>
                          <select
                            value={selectedMaterialId}
                            onChange={(e) => setSelectedMaterialId(e.target.value)}
                            style={{
                              width: '100%',
                              padding: '8px 12px',
                              backgroundColor: 'var(--bg-surface-elevated)',
                              border: '1px solid var(--border-app)',
                              borderRadius: 'var(--radius-sm)',
                              color: 'var(--text-main)',
                              fontSize: '13px'
                            }}
                          >
                            {materials.map((m) => (
                              <option key={m.id} value={m.id}>
                                {m.filename} ({m.page_count} pages, {m.mime_type})
                              </option>
                            ))}
                          </select>
                          <div style={{ marginTop: '12px' }}>
                            <button
                              type="button"
                              onClick={() => {
                                const mat = materials.find((m) => m.id === selectedMaterialId);
                                if (mat) handleOpenOCRWorkspace(mat.id, mat.filename);
                              }}
                              className="btn btn-outline btn-sm"
                              style={{ display: 'flex', alignItems: 'center', gap: '6px' }}
                            >
                              <Sparkles size={13} color="var(--accent-teal)" />
                              <span>Review OCR & Content Regions</span>
                            </button>
                          </div>
                        </div>
                      )}
                    </div>
                  )}

                  {ingestMode === 'upload' && (
                    <div>
                      <label style={{ display: 'block', fontSize: '12px', color: 'var(--text-secondary)', marginBottom: '6px' }}>
                        Choose Study Material File:
                      </label>
                      <input
                        type="file"
                        accept=".pdf,.txt,.md"
                        onChange={(e) => setUploadFile(e.target.files ? e.target.files[0] : null)}
                        style={{
                          width: '100%',
                          padding: '10px',
                          backgroundColor: 'var(--bg-surface-elevated)',
                          border: '1px solid var(--border-app)',
                          borderRadius: 'var(--radius-sm)',
                          color: 'var(--text-main)',
                          fontSize: '12.5px'
                        }}
                      />
                    </div>
                  )}

                  {ingestMode === 'text' && (
                    <div style={{ display: 'flex', flexDirection: 'column', gap: '10px' }}>
                      <div>
                        <label style={{ display: 'block', fontSize: '12px', color: 'var(--text-secondary)', marginBottom: '4px' }}>
                          Material Title:
                        </label>
                        <input
                          type="text"
                          value={pasteTitle}
                          onChange={(e) => setPasteTitle(e.target.value)}
                          placeholder="e.g. Unit 2 Lecture Notes"
                          style={{
                            width: '100%',
                            padding: '8px 12px',
                            backgroundColor: 'var(--bg-surface-elevated)',
                            border: '1px solid var(--border-app)',
                            borderRadius: 'var(--radius-sm)',
                            color: 'var(--text-main)',
                            fontSize: '12.5px'
                          }}
                        />
                      </div>
                      <div>
                        <label style={{ display: 'block', fontSize: '12px', color: 'var(--text-secondary)', marginBottom: '4px' }}>
                          Text or Markdown Content:
                        </label>
                        <textarea
                          rows={8}
                          value={pasteNotes}
                          onChange={(e) => setPasteNotes(e.target.value)}
                          placeholder="Paste syllabus text containing Units, Chapters, Topics, and bullet points..."
                          style={{
                            width: '100%',
                            padding: '10px',
                            backgroundColor: 'var(--bg-surface-elevated)',
                            border: '1px solid var(--border-app)',
                            borderRadius: 'var(--radius-sm)',
                            color: 'var(--text-main)',
                            fontSize: '12px',
                            fontFamily: 'var(--font-mono)'
                          }}
                        />
                      </div>
                    </div>
                  )}
                </div>
              ) : (
                /* Step 2: Student Review & Staged Topics View */
                <div style={{ display: 'flex', flexDirection: 'column', gap: '14px' }}>
                  {/* Summary Bar */}
                  <div
                    style={{
                      padding: '10px 14px',
                      backgroundColor: 'rgba(255, 255, 255, 0.03)',
                      borderRadius: 'var(--radius-sm)',
                      display: 'flex',
                      alignItems: 'center',
                      justifyContent: 'space-between',
                      fontSize: '12px',
                      border: '1px solid var(--border-app)'
                    }}
                  >
                    <div>
                      <span style={{ color: 'var(--text-secondary)' }}>Source: </span>
                      <strong style={{ color: 'var(--text-white)' }}>{stagedResponse.document_filename}</strong>
                    </div>
                    <div style={{ display: 'flex', gap: '12px', color: 'var(--accent-teal)' }}>
                      <span>{approvedTopicIds.size} / {stagedResponse.total_topics_found} Topics Approved</span>
                      <span>{approvedSubtopicKeys.size} / {stagedResponse.total_subtopics_found} Subtopics</span>
                    </div>
                  </div>

                  {/* Unclassified / Ambiguous Content Section */}
                  {stagedResponse.unclassified_content && stagedResponse.unclassified_content.length > 0 && (
                    <div
                      style={{
                        padding: '10px 14px',
                        backgroundColor: 'rgba(234, 179, 8, 0.08)',
                        border: '1px solid rgba(234, 179, 8, 0.25)',
                        borderRadius: 'var(--radius-sm)',
                        fontSize: '12px'
                      }}
                    >
                      <div
                        onClick={() => setShowUnclassified(!showUnclassified)}
                        style={{
                          display: 'flex',
                          alignItems: 'center',
                          justifyContent: 'space-between',
                          cursor: 'pointer',
                          color: '#facc15'
                        }}
                      >
                        <div style={{ display: 'flex', alignItems: 'center', gap: '8px' }}>
                          <AlertTriangle size={14} />
                          <span style={{ fontWeight: 600 }}>
                            {stagedResponse.unclassified_content.length} Ambiguous or Administrative items omitted
                          </span>
                        </div>
                        <span style={{ fontSize: '11px', textDecoration: 'underline' }}>
                          {showUnclassified ? 'Hide' : 'Review'}
                        </span>
                      </div>
                      {showUnclassified && (
                        <div style={{ marginTop: '10px', display: 'flex', flexDirection: 'column', gap: '6px' }}>
                          {stagedResponse.unclassified_content.map((item, idx) => (
                            <div
                              key={idx}
                              style={{
                                padding: '6px 10px',
                                backgroundColor: 'rgba(0, 0, 0, 0.2)',
                                borderRadius: '4px',
                                fontSize: '11.5px',
                                color: 'var(--text-secondary)'
                              }}
                            >
                              <div style={{ color: 'var(--text-white)', fontWeight: 500 }}>"{item.text_snippet}"</div>
                              <div style={{ fontSize: '10.5px', color: 'var(--text-dim)', marginTop: '2px' }}>
                                Reason: {item.reason} {item.page_number ? `(Page ${item.page_number})` : ''}
                              </div>
                            </div>
                          ))}
                        </div>
                      )}
                    </div>
                  )}

                  {/* Staged Topics List or Clear Empty State */}
                  {stagedResponse.topics.length === 0 ? (
                    <div
                      style={{
                        padding: '32px 20px',
                        textAlign: 'center',
                        backgroundColor: 'rgba(234, 179, 8, 0.05)',
                        border: '1px solid rgba(234, 179, 8, 0.25)',
                        borderRadius: 'var(--radius-sm)',
                        display: 'flex',
                        flexDirection: 'column',
                        alignItems: 'center',
                        gap: '12px'
                      }}
                    >
                      <AlertTriangle size={28} color="#facc15" />
                      <div>
                        <h4 style={{ fontSize: '14px', fontWeight: 600, color: 'var(--text-white)', margin: '0 0 6px 0' }}>
                          No Extractable Syllabus Topics Found
                        </h4>
                        <p style={{ fontSize: '12px', color: 'var(--text-secondary)', maxWidth: '480px', margin: '0 auto', lineHeight: '1.5' }}>
                          {stagedResponse.diagnostic_message || `No text headings, units, or topics were detected in ${stagedResponse.document_filename}. This typically occurs if the file consists of scanned images, handwritten notes, or lacks an embedded text layer.`}
                        </p>
                      </div>
                      <div style={{ fontSize: '11px', color: 'var(--text-dim)', marginTop: '4px' }}>
                        Local OCR recognition is required to extract structure from image-based materials.
                      </div>
                      <button
                        type="button"
                        onClick={() => handleOpenOCRWorkspace(stagedResponse.document_id, stagedResponse.document_filename)}
                        className="btn btn-primary btn-sm"
                        style={{ marginTop: '12px', display: 'flex', alignItems: 'center', gap: '6px' }}
                      >
                        <Sparkles size={14} />
                        <span>Run Native Local OCR & Review Content</span>
                      </button>
                    </div>
                  ) : (
                    <>
                      {/* Extraction Quality & Student Review Controls */}
                      <div
                        style={{
                          display: 'flex',
                          alignItems: 'center',
                          justifyContent: 'space-between',
                          padding: '10px 14px',
                          backgroundColor: 'rgba(255, 255, 255, 0.03)',
                          borderRadius: 'var(--radius-sm)',
                          border: '1px solid var(--border-app)',
                          marginBottom: '12px',
                          flexWrap: 'wrap',
                          gap: '8px'
                        }}
                      >
                        <div style={{ display: 'flex', alignItems: 'center', gap: '12px', fontSize: '12px' }}>
                          <span style={{ color: 'var(--text-white)', fontWeight: 600 }}>
                            Candidate Topics ({stagedResponse.topics.length})
                          </span>
                          <span style={{ color: '#10b981', display: 'flex', alignItems: 'center', gap: '4px' }}>
                            <Check size={13} />
                            {stagedResponse.topics.filter(t => !t.is_uncertain && (t.confidence_score ?? 1.0) >= 0.7).length} High Confidence
                          </span>
                          {stagedResponse.topics.filter(t => t.is_uncertain || (t.confidence_score ?? 1.0) < 0.7).length > 0 && (
                            <span style={{ color: '#f59e0b', display: 'flex', alignItems: 'center', gap: '4px' }}>
                              <AlertTriangle size={13} />
                              {stagedResponse.topics.filter(t => t.is_uncertain || (t.confidence_score ?? 1.0) < 0.7).length} Needs Review
                            </span>
                          )}
                        </div>

                        <div style={{ display: 'flex', alignItems: 'center', gap: '8px' }}>
                          <button
                            type="button"
                            onClick={() => {
                              const highConfIds = new Set<string>();
                              const highConfSubKeys = new Set<string>();
                              stagedResponse.topics.forEach((t) => {
                                if (!t.is_uncertain && (t.confidence_score ?? 1.0) >= 0.7) {
                                  highConfIds.add(t.temp_id);
                                  t.subtopics.forEach((_, sIdx) => highConfSubKeys.add(`${t.temp_id}_sub_${sIdx}`));
                                }
                              });
                              setApprovedTopicIds(highConfIds);
                              setApprovedSubtopicKeys(highConfSubKeys);
                            }}
                            className="btn btn-secondary btn-xs"
                            style={{ fontSize: '11px', padding: '3px 8px' }}
                          >
                            Select High Confidence
                          </button>
                          <button
                            type="button"
                            onClick={() => {
                              const allIds = new Set(stagedResponse.topics.map(t => t.temp_id));
                              const allSubs = new Set<string>();
                              stagedResponse.topics.forEach(t => t.subtopics.forEach((_, sIdx) => allSubs.add(`${t.temp_id}_sub_${sIdx}`)));
                              setApprovedTopicIds(allIds);
                              setApprovedSubtopicKeys(allSubs);
                            }}
                            className="btn btn-secondary btn-xs"
                            style={{ fontSize: '11px', padding: '3px 8px' }}
                          >
                            Select All
                          </button>
                          <button
                            type="button"
                            onClick={() => {
                              setApprovedTopicIds(new Set());
                              setApprovedSubtopicKeys(new Set());
                            }}
                            className="btn btn-secondary btn-xs"
                            style={{ fontSize: '11px', padding: '3px 8px' }}
                          >
                            Deselect All
                          </button>
                        </div>
                      </div>

                      <div style={{ display: 'flex', flexDirection: 'column', gap: '12px' }}>
                        {stagedResponse.topics.map((top) => (
                          <StagedTopicCard
                            key={top.temp_id}
                            top={top}
                            isApproved={approvedTopicIds.has(top.temp_id)}
                            onToggleApprove={handleToggleApproveTopic}
                            titleValue={editedTitles[top.temp_id] ?? top.title}
                            onTitleChange={handleTitleChange}
                            isLinkedToExisting={!!linkToExisting[top.temp_id]}
                            onToggleLinkToExisting={handleToggleLinkToExisting}
                            approvedSubtopicKeys={approvedSubtopicKeys}
                            onToggleSubtopic={handleToggleSubtopic}
                            editedSubtopicTitles={editedSubtopicTitles}
                            onSubtopicTitleChange={handleSubtopicTitleChange}
                          />
                        ))}
                      </div>

                      {approvedTopicIds.size === 0 && (
                        <div
                          style={{
                            padding: '10px 14px',
                            textAlign: 'center',
                            fontSize: '12px',
                            color: '#facc15',
                            backgroundColor: 'rgba(234, 179, 8, 0.08)',
                            borderRadius: 'var(--radius-sm)',
                            border: '1px solid rgba(234, 179, 8, 0.25)'
                          }}
                        >
                          All topics are currently unselected. Check at least one topic above to enable approval.
                        </div>
                      )}
                    </>
                  )}
                </div>
              )}
            </div>

            {/* Modal Footer */}
            <div
              style={{
                padding: '14px 20px',
                borderTop: '1px solid var(--border-app)',
                display: 'flex',
                alignItems: 'center',
                justifyContent: 'space-between',
                backgroundColor: 'rgba(0, 0, 0, 0.2)'
              }}
            >
              {!stagedResponse ? (
                <>
                  <button onClick={() => setIsModalOpen(false)} className="btn btn-outline btn-sm">
                    Cancel
                  </button>
                  <button
                    onClick={handleExtract}
                    disabled={isProcessing}
                    className="btn btn-primary btn-sm"
                  >
                    {isProcessing ? 'Extracting...' : 'Extract Syllabus Topics'}
                  </button>
                </>
              ) : (
                <>
                  <button
                    onClick={() => setStagedResponse(null)}
                    disabled={isProcessing}
                    className="btn btn-outline btn-sm"
                  >
                    Back to Materials
                  </button>
                  <div style={{ display: 'flex', gap: '8px' }}>
                    <button
                      onClick={() => setIsModalOpen(false)}
                      disabled={isProcessing}
                      className="btn btn-outline btn-sm"
                    >
                      Discard
                    </button>
                    <button
                      onClick={handleBatchApprove}
                      disabled={isProcessing || approvedTopicIds.size === 0}
                      className="btn btn-primary btn-sm"
                      title={approvedTopicIds.size === 0 ? "Select at least one topic to approve and save" : "Save selected topics to syllabus"}
                    >
                      <Check size={13} />
                      <span>{isProcessing ? 'Persisting...' : `Approve & Save (${approvedTopicIds.size} Topics)`}</span>
                    </button>
                  </div>
                </>
              )}
            </div>
          </div>
        </div>
      )}

      {/* Provenance Viewer Modal */}
      {viewingProvenanceId && (
        <div
          style={{
            position: 'fixed',
            inset: 0,
            backgroundColor: 'rgba(0, 0, 0, 0.75)',
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'center',
            zIndex: 1000,
            padding: '20px'
          }}
        >
          <div
            className="surface-card"
            style={{
              width: '100%',
              maxWidth: '620px',
              maxHeight: '85vh',
              display: 'flex',
              flexDirection: 'column',
              borderRadius: 'var(--radius-md)',
              border: '1px solid var(--border-bright)',
              overflow: 'hidden'
            }}
          >
            <div
              style={{
                padding: '16px 20px',
                borderBottom: '1px solid var(--border-app)',
                display: 'flex',
                alignItems: 'center',
                justifyContent: 'space-between'
              }}
            >
              <div style={{ display: 'flex', alignItems: 'center', gap: '8px' }}>
                <Info size={16} color="var(--accent-teal)" />
                <h3 style={{ fontSize: '14px', fontWeight: 700, color: 'var(--text-white)', margin: 0 }}>
                  Source Provenance & Citations
                </h3>
              </div>
              <button
                onClick={() => setViewingProvenanceId(null)}
                style={{ background: 'transparent', border: 'none', color: 'var(--text-dim)', cursor: 'pointer' }}
              >
                <X size={15} />
              </button>
            </div>

            <div style={{ padding: '20px', overflowY: 'auto', flex: 1, fontSize: '12px' }}>
              {provenanceLoading ? (
                <div style={{ textAlign: 'center', color: 'var(--text-dim)', padding: '20px' }}>
                  Loading provenance details...
                </div>
              ) : !provenanceData ? (
                <div style={{ textAlign: 'center', color: 'var(--text-dim)', padding: '20px' }}>
                  No source document provenance linked to this topic yet.
                </div>
              ) : (
                <div style={{ display: 'flex', flexDirection: 'column', gap: '14px' }}>
                  <div>
                    <span style={{ color: 'var(--text-dim)' }}>Topic: </span>
                    <strong style={{ color: 'var(--text-white)' }}>{provenanceData.topic_title}</strong>
                    {provenanceData.unit_title && (
                      <div style={{ color: 'var(--accent-teal)', marginTop: '4px' }}>
                        Unit: {provenanceData.unit_title}
                      </div>
                    )}
                    {provenanceData.chapter_title && (
                      <div style={{ color: 'var(--text-secondary)' }}>
                        Chapter: {provenanceData.chapter_title}
                      </div>
                    )}
                  </div>

                  <div style={{ borderTop: '1px solid var(--border-app)', paddingTop: '10px' }}>
                    <h4 style={{ fontSize: '12px', fontWeight: 600, color: 'var(--text-main)', marginBottom: '8px' }}>
                      Linked Source Documents ({provenanceData.documents.length}):
                    </h4>
                    {provenanceData.documents.map((d, idx) => (
                      <div
                        key={idx}
                        style={{
                          padding: '10px',
                          backgroundColor: 'var(--bg-surface-elevated)',
                          borderRadius: 'var(--radius-sm)',
                          border: '1px solid var(--border-app)',
                          marginBottom: '8px'
                        }}
                      >
                        <div style={{ fontWeight: 600, color: 'var(--text-white)', display: 'flex', justifyContent: 'space-between' }}>
                          <span>{d.document_filename || d.document_id}</span>
                          {d.source_pages && d.source_pages.length > 0 && (
                            <span style={{ color: 'var(--accent-teal)', fontFamily: 'var(--font-mono)' }}>
                              Page {d.source_pages.join(', ')}
                            </span>
                          )}
                        </div>
                        {d.source_snippet && (
                          <div style={{ fontStyle: 'italic', color: 'var(--text-dim)', marginTop: '4px', fontSize: '11px' }}>
                            "{d.source_snippet}"
                          </div>
                        )}
                      </div>
                    ))}
                  </div>

                  {provenanceData.subtopics && provenanceData.subtopics.length > 0 && (
                    <div style={{ borderTop: '1px solid var(--border-app)', paddingTop: '10px' }}>
                      <h4 style={{ fontSize: '12px', fontWeight: 600, color: 'var(--text-main)', marginBottom: '8px' }}>
                        Subtopic Citations ({provenanceData.subtopics.length}):
                      </h4>
                      {provenanceData.subtopics.map((s, idx) => (
                        <div
                          key={idx}
                          style={{
                            padding: '6px 10px',
                            backgroundColor: 'rgba(255, 255, 255, 0.02)',
                            borderRadius: '4px',
                            marginBottom: '6px',
                            display: 'flex',
                            justifyContent: 'space-between',
                            alignItems: 'center'
                          }}
                        >
                          <div>
                            <span style={{ color: 'var(--text-white)' }}>{s.subtopic_title}</span>
                            {s.raw_text && (
                              <div style={{ fontSize: '10.5px', color: 'var(--text-dim)', fontStyle: 'italic' }}>
                                {s.raw_text}
                              </div>
                            )}
                          </div>
                          {s.source_page && (
                            <span style={{ fontSize: '10.5px', color: 'var(--text-secondary)', fontFamily: 'var(--font-mono)' }}>
                              Page {s.source_page}
                            </span>
                          )}
                        </div>
                      ))}
                    </div>
                  )}
                </div>
              )}
            </div>

            <div
              style={{
                padding: '12px 20px',
                borderTop: '1px solid var(--border-app)',
                display: 'flex',
                justifyContent: 'flex-end',
                backgroundColor: 'rgba(0, 0, 0, 0.2)'
              }}
            >
              <button onClick={() => setViewingProvenanceId(null)} className="btn btn-outline btn-sm">
                Close
              </button>
            </div>
          </div>
        </div>
      )}

      {/* OCR Review and Correction Workspace Modal Overlay */}
      {reviewingDocumentId && (
        <div
          style={{
            position: 'fixed',
            top: 0,
            left: 0,
            right: 0,
            bottom: 0,
            backgroundColor: 'rgba(0, 0, 0, 0.8)',
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'center',
            zIndex: 1000,
            backdropFilter: 'blur(4px)',
            padding: '20px'
          }}
        >
          <div
            style={{
              width: '94vw',
              maxWidth: '1350px',
              backgroundColor: 'var(--bg-surface)',
              borderRadius: 'var(--radius-md)',
              border: '1px solid var(--border-app)',
              overflow: 'hidden',
              boxShadow: '0 24px 48px rgba(0, 0, 0, 0.85)'
            }}
          >
            <OCRReviewWorkspace
              documentId={reviewingDocumentId}
              documentTitle={reviewingDocumentTitle}
              onClose={() => setReviewingDocumentId(null)}
              onProceedToExtraction={handleProceedFromOCRToSyllabus}
            />
          </div>
        </div>
      )}
    </div>
  );
};
