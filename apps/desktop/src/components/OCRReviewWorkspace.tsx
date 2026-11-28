import React, { useState, useEffect } from 'react';
import {
  X,
  ChevronLeft,
  ChevronRight,
  CheckCircle2,
  AlertTriangle,
  Code,
  Edit3,
  Sparkles,
  ArrowRight
} from 'lucide-react';
import {
  api,
  OCRDocumentReview,
  OCRPageReviewDetail,
  OCRRegion
} from '../services/api';

interface OCRReviewWorkspaceProps {
  documentId: string;
  documentTitle: string;
  onClose: () => void;
  onProceedToExtraction: () => void;
}

export const OCRReviewWorkspace: React.FC<OCRReviewWorkspaceProps> = ({
  documentId,
  documentTitle,
  onClose,
  onProceedToExtraction
}) => {
  const [docReview, setDocReview] = useState<OCRDocumentReview | null>(null);
  const [currentPage, setCurrentPage] = useState<number>(1);
  const [pageDetail, setPageDetail] = useState<OCRPageReviewDetail | null>(null);
  const [selectedRegionIndex, setSelectedRegionIndex] = useState<number>(1);
  const [loading, setLoading] = useState<boolean>(true);
  const [pageLoading, setPageLoading] = useState<boolean>(false);
  const [actionFeedback, setActionFeedback] = useState<string | null>(null);

  // Correction editor state
  const [editText, setEditText] = useState<string>('');
  const [editClassification, setEditClassification] = useState<string>('');
  const [isSaving, setIsSaving] = useState<boolean>(false);

  // Load document review overview
  const loadDocReview = async () => {
    setLoading(true);
    const res = await api.getDocumentReview(documentId);
    setDocReview(res);
    setLoading(false);
  };

  useEffect(() => {
    loadDocReview();
  }, [documentId]);

  // Load page detail on page change
  const loadPageDetail = async (pageNum: number) => {
    setPageLoading(true);
    const detail = await api.getPageReview(documentId, pageNum);
    setPageDetail(detail);
    if (detail && detail.regions.length > 0) {
      setSelectedRegionIndex(detail.regions[0].region_index);
      setEditText(detail.regions[0].effective_text);
      setEditClassification(detail.regions[0].effective_classification);
    } else {
      setSelectedRegionIndex(1);
      setEditText('');
      setEditClassification('');
    }
    setPageLoading(false);
  };

  useEffect(() => {
    if (docReview && docReview.has_ocr_run) {
      loadPageDetail(currentPage);
    }
  }, [docReview, currentPage]);

  const selectedRegion: OCRRegion | undefined = pageDetail?.regions.find(
    (r) => r.region_index === selectedRegionIndex
  );

  useEffect(() => {
    if (selectedRegion) {
      setEditText(selectedRegion.effective_text);
      setEditClassification(selectedRegion.effective_classification);
      setActionFeedback(null);
    }
  }, [selectedRegion]);

  const handleAction = async (action: 'accept' | 'edit' | 'mark_unreadable' | 'mark_incorrect_classification') => {
    if (!selectedRegion) return;
    setIsSaving(true);
    try {
      await api.recordRegionCorrection(
        documentId,
        selectedRegion.id,
        action,
        action === 'edit' ? editText : undefined,
        action === 'mark_incorrect_classification' ? editClassification : undefined
      );
      setActionFeedback(`Region ${selectedRegion.region_index} marked as ${action}.`);
      // Reload page and review stats
      await loadPageDetail(currentPage);
      const updatedDoc = await api.getDocumentReview(documentId);
      setDocReview(updatedDoc);
    } catch (e: any) {
      setActionFeedback(`Error: ${e.message}`);
    } finally {
      setIsSaving(false);
    }
  };

  const getTypeColor = (type: string) => {
    switch (type) {
      case 'code':
        return '#38bdf8'; // sky blue
      case 'mathematical_notation':
        return '#facc15'; // yellow
      case 'handwritten_text':
        return '#fb923c'; // orange
      case 'diagram_or_graph':
        return '#c084fc'; // purple
      case 'printed_text':
        return '#4ade80'; // emerald green
      case 'mixed':
        return '#f472b6'; // pink
      default:
        return '#94a3b8'; // slate
    }
  };

  const totalPages = docReview?.latest_run?.total_pages || 1;

  if (loading) {
    return (
      <div style={{ padding: '40px', textAlign: 'center', color: 'var(--text-secondary)' }}>
        <p>Loading document recognition workspace...</p>
      </div>
    );
  }

  if (!docReview?.has_ocr_run) {
    return (
      <div style={{ padding: '40px', textAlign: 'center' }}>
        <AlertTriangle size={36} color="var(--accent-amber)" style={{ margin: '0 auto 12px auto' }} />
        <h3 style={{ fontSize: '16px', color: 'var(--text-white)', marginBottom: '8px' }}>
          No OCR Recognition Found
        </h3>
        <p style={{ fontSize: '13px', color: 'var(--text-secondary)', maxWidth: '450px', margin: '0 auto 20px auto' }}>
          This document has not been processed with local OCR yet.
        </p>
        <button onClick={onClose} className="btn btn-outline btn-sm">
          Back
        </button>
      </div>
    );
  }

  const progress = docReview.review_progress;
  const percentReviewed = progress && progress.total_regions > 0
    ? Math.round(((progress.total_regions - progress.pending_count) / progress.total_regions) * 100)
    : 0;

  return (
    <div style={{ display: 'flex', flexDirection: 'column', height: '82vh', backgroundColor: 'var(--bg-surface)' }}>
      {/* Top Workspace Header */}
      <div
        style={{
          padding: '12px 20px',
          borderBottom: '1px solid var(--border-app)',
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'space-between',
          backgroundColor: 'var(--bg-surface-elevated)'
        }}
      >
        <div style={{ display: 'flex', alignItems: 'center', gap: '12px' }}>
          <Sparkles size={18} color="var(--accent-teal)" />
          <div>
            <h2 style={{ fontSize: '14px', fontWeight: 700, color: 'var(--text-white)', margin: 0 }}>
              Academic Content Workspace — {documentTitle}
            </h2>
            <div style={{ fontSize: '11px', color: 'var(--text-dim)', marginTop: '2px' }}>
              Engine: {docReview.latest_run?.engine} {docReview.latest_run?.engine_version} @ {docReview.latest_run?.dpi} DPI
              {' • '}
              {progress?.total_regions || 0} regions detected ({percentReviewed}% reviewed)
            </div>
          </div>
        </div>

        <div style={{ display: 'flex', alignItems: 'center', gap: '10px' }}>
          <button
            onClick={onProceedToExtraction}
            className="btn btn-primary btn-sm"
            style={{ display: 'flex', alignItems: 'center', gap: '6px' }}
          >
            <span>Proceed to Syllabus Extraction</span>
            <ArrowRight size={14} />
          </button>
          <button
            onClick={onClose}
            style={{ background: 'transparent', border: 'none', color: 'var(--text-dim)', cursor: 'pointer' }}
          >
            <X size={18} />
          </button>
        </div>
      </div>

      {/* Main Dual-Pane Inspection Body */}
      <div style={{ display: 'flex', flex: 1, overflow: 'hidden' }}>
        {/* Left Column: Visual Page Canvas & Bounding Box Overlays */}
        <div
          style={{
            flex: '1 1 55%',
            display: 'flex',
            flexDirection: 'column',
            borderRight: '1px solid var(--border-app)',
            backgroundColor: '#0c0e12'
          }}
        >
          {/* Page Pagination Controls */}
          <div
            style={{
              padding: '8px 16px',
              borderBottom: '1px solid var(--border-app)',
              display: 'flex',
              alignItems: 'center',
              justifyContent: 'space-between',
              backgroundColor: 'var(--bg-surface-elevated)'
            }}
          >
            <div style={{ display: 'flex', alignItems: 'center', gap: '8px' }}>
              <button
                disabled={currentPage <= 1 || pageLoading}
                onClick={() => setCurrentPage((p) => Math.max(1, p - 1))}
                className="btn btn-outline btn-sm"
                style={{ padding: '4px 8px' }}
              >
                <ChevronLeft size={14} />
              </button>
              <span style={{ fontSize: '12px', fontWeight: 600, color: 'var(--text-main)' }}>
                Page {currentPage} of {totalPages}
              </span>
              <button
                disabled={currentPage >= totalPages || pageLoading}
                onClick={() => setCurrentPage((p) => Math.min(totalPages, p + 1))}
                className="btn btn-outline btn-sm"
                style={{ padding: '4px 8px' }}
              >
                <ChevronRight size={14} />
              </button>
            </div>

            <div style={{ fontSize: '11px', color: 'var(--text-dim)' }}>
              {pageDetail?.regions.length || 0} regions on this page
            </div>
          </div>

          {/* Visual Canvas Area */}
          <div
            style={{
              flex: 1,
              overflow: 'auto',
              display: 'flex',
              justifyContent: 'center',
              alignItems: 'flex-start',
              padding: '20px',
              position: 'relative'
            }}
          >
            {pageLoading ? (
              <div style={{ color: 'var(--text-dim)', marginTop: '40px', fontSize: '13px' }}>
                Rendering page {currentPage}...
              </div>
            ) : (
              <div
                style={{
                  position: 'relative',
                  display: 'inline-block',
                  boxShadow: '0 8px 24px rgba(0,0,0,0.6)',
                  borderRadius: '4px',
                  overflow: 'hidden'
                }}
              >
                {/* On-Demand Page Image */}
                <img
                  src={api.getPageImageUrl(documentId, currentPage)}
                  alt={`Page ${currentPage}`}
                  style={{
                    display: 'block',
                    maxWidth: '100%',
                    maxHeight: '68vh',
                    objectFit: 'contain'
                  }}
                />

                {/* Region Bounding Box Overlays */}
                {pageDetail?.regions.map((reg) => {
                  const isSelected = reg.region_index === selectedRegionIndex;
                  const color = getTypeColor(reg.effective_classification);
                  // Vision lower-left to top-left percentage:
                  // box_x = left, (1 - box_y - box_height) = top
                  const leftPct = reg.box_x * 100;
                  const topPct = (1.0 - reg.box_y - reg.box_height) * 100;
                  const widthPct = reg.box_width * 100;
                  const heightPct = reg.box_height * 100;

                  return (
                    <div
                      key={reg.id}
                      onClick={() => setSelectedRegionIndex(reg.region_index)}
                      style={{
                        position: 'absolute',
                        left: `${leftPct}%`,
                        top: `${topPct}%`,
                        width: `${widthPct}%`,
                        height: `${heightPct}%`,
                        border: isSelected ? `2.5px solid ${color}` : `1.5px solid ${color}88`,
                        backgroundColor: isSelected ? `${color}25` : `${color}08`,
                        cursor: 'pointer',
                        transition: 'all 0.15s ease',
                        boxSizing: 'border-box'
                      }}
                      title={`Region #${reg.region_index} (${reg.effective_classification})`}
                    >
                      <span
                        style={{
                          position: 'absolute',
                          top: '-18px',
                          left: '0',
                          backgroundColor: color,
                          color: '#000',
                          fontSize: '9px',
                          fontWeight: 700,
                          padding: '1px 4px',
                          borderRadius: '2px',
                          lineHeight: '12px'
                        }}
                      >
                        #{reg.region_index} {reg.effective_classification.replace('_', ' ')}
                      </span>
                    </div>
                  );
                })}
              </div>
            )}
          </div>
        </div>

        {/* Right Column: Region Inspector & Student Correction Workspace */}
        <div
          style={{
            flex: '1 1 45%',
            display: 'flex',
            flexDirection: 'column',
            backgroundColor: 'var(--bg-surface-elevated)',
            overflowY: 'auto',
            padding: '16px'
          }}
        >
          {selectedRegion ? (
            <div style={{ display: 'flex', flexDirection: 'column', gap: '14px' }}>
              {/* Region Header */}
              <div
                style={{
                  display: 'flex',
                  alignItems: 'center',
                  justifyContent: 'space-between',
                  paddingBottom: '12px',
                  borderBottom: '1px solid var(--border-app)'
                }}
              >
                <div>
                  <div style={{ display: 'flex', alignItems: 'center', gap: '8px' }}>
                    <span
                      style={{
                        fontSize: '11px',
                        fontWeight: 700,
                        backgroundColor: getTypeColor(selectedRegion.effective_classification),
                        color: '#000',
                        padding: '2px 8px',
                        borderRadius: '3px',
                        textTransform: 'uppercase'
                      }}
                    >
                      {selectedRegion.effective_classification.replace('_', ' ')}
                    </span>
                    <h3 style={{ fontSize: '14px', fontWeight: 700, color: 'var(--text-white)', margin: 0 }}>
                      Region #{selectedRegion.region_index} (Page {currentPage})
                    </h3>
                  </div>
                  <div style={{ fontSize: '11px', color: 'var(--text-dim)', marginTop: '4px' }}>
                    Status: <span style={{ color: 'var(--text-main)', fontWeight: 600 }}>{selectedRegion.review_status}</span>
                    {' • '}
                    {selectedRegion.line_count} lines
                  </div>
                </div>

                {/* Quick Classification Corrector */}
                <select
                  value={editClassification}
                  onChange={(e) => {
                    setEditClassification(e.target.value);
                    handleAction('mark_incorrect_classification');
                  }}
                  style={{
                    padding: '4px 8px',
                    fontSize: '11px',
                    backgroundColor: 'var(--bg-surface)',
                    color: 'var(--text-main)',
                    border: '1px solid var(--border-app)',
                    borderRadius: 'var(--radius-sm)'
                  }}
                >
                  <option value="printed_text">printed_text</option>
                  <option value="handwritten_text">handwritten_text</option>
                  <option value="code">code</option>
                  <option value="mathematical_notation">mathematical_notation</option>
                  <option value="diagram_or_graph">diagram_or_graph</option>
                  <option value="mixed">mixed</option>
                  <option value="unknown">unknown</option>
                </select>
              </div>

              {/* Warning Banners for High Risk Content */}
              {selectedRegion.effective_classification === 'handwritten_text' && (
                <div
                  style={{
                    padding: '10px 12px',
                    backgroundColor: 'rgba(251, 146, 60, 0.12)',
                    border: '1px solid rgba(251, 146, 60, 0.35)',
                    borderRadius: 'var(--radius-sm)',
                    display: 'flex',
                    alignItems: 'flex-start',
                    gap: '10px'
                  }}
                >
                  <AlertTriangle size={16} color="#fb923c" style={{ flexShrink: 0, marginTop: '2px' }} />
                  <div style={{ fontSize: '11.5px', color: '#fed7aa', lineHeight: '1.4' }}>
                    <strong>Handwriting Verification Recommended:</strong> Apple Vision confidence does not guarantee
                    correctness (~50% word error rate). Please verify and correct the transcribed text below before syllabus extraction.
                  </div>
                </div>
              )}

              {/* Specialized Content Hints (Code Suggestions) */}
              {selectedRegion.specialized_analysis?.code?.suggestions &&
                selectedRegion.specialized_analysis.code.suggestions.length > 0 && (
                  <div
                    style={{
                      padding: '10px 12px',
                      backgroundColor: 'rgba(56, 189, 248, 0.10)',
                      border: '1px solid rgba(56, 189, 248, 0.3)',
                      borderRadius: 'var(--radius-sm)'
                    }}
                  >
                    <div style={{ display: 'flex', alignItems: 'center', gap: '6px', marginBottom: '6px' }}>
                      <Code size={14} color="#38bdf8" />
                      <span style={{ fontSize: '11px', fontWeight: 700, color: '#38bdf8' }}>
                        Syntax Repair Suggestion
                      </span>
                    </div>
                    {selectedRegion.specialized_analysis.code.suggestions.map((sug, idx) => (
                      <div key={idx} style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: '8px' }}>
                        <span style={{ fontSize: '11.5px', color: 'var(--text-secondary)' }}>
                          {sug.reason}
                        </span>
                        <button
                          onClick={() => setEditText(sug.suggested_snippet)}
                          className="btn btn-outline btn-sm"
                          style={{ fontSize: '10px', padding: '2px 8px' }}
                        >
                          Apply
                        </button>
                      </div>
                    ))}
                  </div>
                )}

              {/* High-Res Region Image Crop Preview */}
              <div>
                <label style={{ display: 'block', fontSize: '11px', fontWeight: 600, color: 'var(--text-secondary)', marginBottom: '4px' }}>
                  Original Document Region:
                </label>
                <div
                  style={{
                    backgroundColor: '#0c0e12',
                    border: '1px solid var(--border-app)',
                    borderRadius: 'var(--radius-sm)',
                    padding: '8px',
                    textAlign: 'center',
                    maxHeight: '160px',
                    overflow: 'auto'
                  }}
                >
                  <img
                    src={api.getRegionCropUrl(documentId, currentPage, selectedRegion.region_index)}
                    alt="Region Crop"
                    style={{ maxWidth: '100%', maxHeight: '140px', objectFit: 'contain' }}
                  />
                </div>
              </div>

              {/* Machine-Generated Raw OCR (Read-only, strictly preserved) */}
              <div>
                <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', marginBottom: '4px' }}>
                  <label style={{ fontSize: '11px', fontWeight: 600, color: 'var(--text-secondary)' }}>
                    Machine-Generated Raw OCR (Read-Only):
                  </label>
                  <span style={{ fontSize: '10px', color: 'var(--text-dim)', fontStyle: 'italic' }}>
                    Preserved immutably
                  </span>
                </div>
                <div
                  style={{
                    padding: '8px 10px',
                    backgroundColor: 'var(--bg-surface)',
                    border: '1px solid var(--border-app)',
                    borderRadius: 'var(--radius-sm)',
                    fontSize: '11.5px',
                    fontFamily: 'var(--font-mono)',
                    color: 'var(--text-dim)',
                    maxHeight: '90px',
                    overflowY: 'auto',
                    whiteSpace: 'pre-wrap'
                  }}
                >
                  {selectedRegion.raw_text || '(Empty)'}
                </div>
              </div>

              {/* Student Correction Editor */}
              <div>
                <label style={{ display: 'block', fontSize: '11px', fontWeight: 600, color: 'var(--text-secondary)', marginBottom: '4px' }}>
                  Confirmed / Corrected Text (Used for Syllabus & Knowledge):
                </label>
                <textarea
                  rows={5}
                  value={editText}
                  onChange={(e) => setEditText(e.target.value)}
                  style={{
                    width: '100%',
                    padding: '10px',
                    backgroundColor: 'var(--bg-surface)',
                    border: '1px solid var(--border-focus)',
                    borderRadius: 'var(--radius-sm)',
                    fontSize: '12px',
                    fontFamily: selectedRegion.effective_classification === 'code' ? 'var(--font-mono)' : 'inherit',
                    color: 'var(--text-white)'
                  }}
                />
              </div>

              {/* Action Toolbar */}
              <div style={{ display: 'flex', gap: '8px', flexWrap: 'wrap', paddingTop: '6px' }}>
                <button
                  disabled={isSaving}
                  onClick={() => handleAction('accept')}
                  className="btn btn-outline btn-sm"
                  style={{ display: 'flex', alignItems: 'center', gap: '4px' }}
                >
                  <CheckCircle2 size={13} color="var(--accent-teal)" />
                  <span>Accept OCR</span>
                </button>

                <button
                  disabled={isSaving || editText === selectedRegion.effective_text}
                  onClick={() => handleAction('edit')}
                  className="btn btn-primary btn-sm"
                  style={{ display: 'flex', alignItems: 'center', gap: '4px' }}
                >
                  <Edit3 size={13} />
                  <span>Save Correction</span>
                </button>

                <button
                  disabled={isSaving}
                  onClick={() => handleAction('mark_unreadable')}
                  className="btn btn-outline btn-sm"
                  style={{ color: 'var(--accent-red)', borderColor: 'rgba(239, 68, 68, 0.3)' }}
                >
                  Mark Unreadable
                </button>
              </div>

              {actionFeedback && (
                <div style={{ fontSize: '11px', color: 'var(--accent-teal)', marginTop: '4px' }}>
                  {actionFeedback}
                </div>
              )}
            </div>
          ) : (
            <div style={{ textAlign: 'center', padding: '40px', color: 'var(--text-dim)' }}>
              Select a region on the left to inspect or correct.
            </div>
          )}
        </div>
      </div>
    </div>
  );
};
