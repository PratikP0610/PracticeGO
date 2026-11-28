import React, { useState, useEffect } from 'react';
import { Key, Shield, HardDrive, Download, Upload, AlertTriangle, CheckCircle2, RefreshCw, Database, Trash2, Info } from 'lucide-react';
import { INITIAL_QUOTA_STATUS } from '../data/seedData';
import { api, BackupItem, HealthData, GeminiConnectionTestResult } from '../services/api';

export const SettingsPage: React.FC = () => {
  const [apiKey, setApiKey] = useState('••••••••••••••••••••••••••••••••••••');
  const [consentGiven, setConsentGiven] = useState(true);
  const [healthStatus, setHealthStatus] = useState<HealthData | null>(null);
  const [geminiTestResult, setGeminiTestResult] = useState<GeminiConnectionTestResult | null>(null);
  const [isTestingGemini, setIsTestingGemini] = useState(false);
  const [backups, setBackups] = useState<BackupItem[]>([]);
  const [selectedBackupId, setSelectedBackupId] = useState<string>('');
  const [backupActionNotice, setBackupActionNotice] = useState<string | null>(null);
  const [isLoadingBackups, setIsLoadingBackups] = useState(false);
  const [keychainNotice, setKeychainNotice] = useState<string | null>(null);

  const [keySource, setKeySource] = useState<string>('none');

  useEffect(() => {
    loadBackups();
    testHealth();
    api.getApiKeyStatus().then((res) => {
      if (res && res.has_key) {
        setApiKey(res.preview);
        setKeySource(res.source || 'keychain');
        setKeychainNotice(`Active in ${res.storage}`);
      } else {
        setApiKey('');
        setKeySource('none');
        setKeychainNotice('No API key configured.');
      }
    });
  }, []);

  const testHealth = async () => {
    try {
      const data = await api.checkHealth();
      setHealthStatus(data);
    } catch {
      setHealthStatus(null);
    }
  };

  const handleTestGeminiConnection = async () => {
    setIsTestingGemini(true);
    setGeminiTestResult(null);
    try {
      const candidate = (apiKey && !apiKey.includes('••••') && apiKey.trim().length > 5) ? apiKey.trim() : undefined;
      const res = await api.testGeminiConnection(candidate);
      setGeminiTestResult(res);
      if (res.has_key && res.credential_source) {
        setKeySource(res.credential_source);
      }
    } catch (e: any) {
      setGeminiTestResult({
        success: false,
        code: 'NETWORK_UNAVAILABLE',
        has_key: false,
        credential_source: 'none',
        model: 'gemini-3.8-flash',
        is_quota_error: false,
        is_auth_error: false,
        error_message: e.message || 'Connection test failed'
      });
    } finally {
      setIsTestingGemini(false);
    }
  };

  const loadBackups = async () => {
    setIsLoadingBackups(true);
    try {
      const data = await api.getBackups();
      if (data) {
        setBackups(data);
        if (data.length > 0 && !selectedBackupId) {
          setSelectedBackupId(data[0].id);
        }
      }
    } catch {
      console.warn('Could not load backups');
    } finally {
      setIsLoadingBackups(false);
    }
  };

  const handleCreateBackup = async () => {
    setBackupActionNotice('Creating safe online backup...');
    try {
      const newBackup = await api.createBackup();
      if (newBackup) {
        setBackupActionNotice(`Backup created: ${newBackup.filename} (${(newBackup.file_size_bytes / 1024).toFixed(1)} KB)`);
        await loadBackups();
        setSelectedBackupId(newBackup.id);
      } else {
        setBackupActionNotice('Backup failed. Check backend logs.');
      }
    } catch {
      setBackupActionNotice('Error creating backup.');
    }
    setTimeout(() => setBackupActionNotice(null), 4000);
  };

  const handleSaveApiKey = async () => {
    if (!apiKey.trim() || apiKey.includes('••••')) {
      return;
    }
    setKeychainNotice('Storing securely in macOS Keychain / Local Vault...');
    setGeminiTestResult(null);
    try {
      const res = await api.configureApiKey(apiKey.trim());
      if (res && res.has_key) {
        setApiKey(res.preview);
        setKeySource(res.source || 'vault');
        setKeychainNotice(`Saved securely to ${res.storage} ✓`);
      } else {
        setKeychainNotice('Failed to configure API key.');
      }
    } catch {
      setKeychainNotice('Error communicating with keychain.');
    }
    setTimeout(() => setKeychainNotice(null), 5000);
  };

  const handleDeleteApiKey = async () => {
    if (!window.confirm('Remove Gemini API key from macOS Keychain and local vault?')) {
      return;
    }
    setKeychainNotice('Removing API key...');
    setGeminiTestResult(null);
    try {
      await api.deleteApiKey();
      setApiKey('');
      setKeySource('none');
      setKeychainNotice('Gemini API key removed ✓');
    } catch {
      setKeychainNotice('Error removing API key.');
    }
    setTimeout(() => setKeychainNotice(null), 4000);
  };

  const handleRestoreBackup = async () => {
    if (!selectedBackupId) {
      setBackupActionNotice('Please select a backup to restore.');
      return;
    }
    if (!window.confirm('Restore database from this backup? Existing records will be restored from snapshot.')) {
      return;
    }
    setBackupActionNotice('Verifying integrity and restoring...');
    try {
      const res = await api.restoreBackup(selectedBackupId);
      if (res && res.status === 'success') {
        setBackupActionNotice(`Restored successfully from ${res.restored_from}`);
        await testHealth();
      } else {
        setBackupActionNotice('Restoration failed.');
      }
    } catch {
      setBackupActionNotice('Restoration error.');
    }
    setTimeout(() => setBackupActionNotice(null), 4000);
  };

  const handleExportArchive = () => {
    window.open('http://127.0.0.1:8000/api/v1/backups/export', '_blank');
  };

  return (
    <div
      style={{
        padding: '24px 32px',
        overflowY: 'auto',
        height: 'calc(100vh - var(--header-height))',
        backgroundColor: 'var(--bg-app)',
        maxWidth: '820px',
        margin: '0 auto'
      }}
    >
      <div style={{ marginBottom: '22px' }}>
        <h1 style={{ fontSize: '18px', fontWeight: 700, color: 'var(--text-white)', letterSpacing: '-0.01em' }}>
          Settings & Local Persistence
        </h1>
        <p style={{ fontSize: '12px', color: 'var(--text-muted)', marginTop: '2px' }}>
          Manage Gemini Developer API credentials, rate ledger, and local term archives
        </p>
      </div>

      <div style={{ display: 'flex', flexDirection: 'column', gap: '20px' }}>
        {/* Gemini API Credentials */}
        <div className="surface-card" style={{ padding: '20px 24px' }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: '10px', marginBottom: '14px' }}>
            <Key size={16} color="var(--accent-teal)" />
            <h2 style={{ fontSize: '14px', fontWeight: 600, color: 'var(--text-main)' }}>
              Gemini API Credentials
            </h2>
          </div>

          <div style={{ marginBottom: '14px' }}>
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '6px' }}>
              <label style={{ fontSize: '11px', color: 'var(--text-secondary)' }}>
                API Key (Stored locally in macOS Keychain / Protected Storage)
              </label>
              {keySource !== 'none' && (
                <span className="badge badge-teal" style={{ fontSize: '10px' }}>
                  Source: {keySource.toUpperCase()}
                </span>
              )}
            </div>
            <div style={{ display: 'flex', gap: '8px' }}>
              <input
                type="password"
                value={apiKey}
                onChange={(e) => {
                  setApiKey(e.target.value);
                  setGeminiTestResult(null);
                  setKeychainNotice(null);
                }}
                placeholder="Enter Gemini API key (AIza... or AQ...)"
                style={{
                  flex: 1,
                  backgroundColor: 'var(--bg-surface-elevated)',
                  color: 'var(--text-main)',
                  border: '1px solid var(--border-app)',
                  borderRadius: 'var(--radius-md)',
                  padding: '8px 12px',
                  fontFamily: 'var(--font-mono)',
                  fontSize: '12.5px',
                  outline: 'none'
                }}
              />
              <button
                onClick={handleSaveApiKey}
                disabled={!apiKey.trim() || apiKey.includes('••••')}
                className="btn btn-secondary btn-sm"
                style={{ display: 'flex', alignItems: 'center', gap: '6px' }}
              >
                <Key size={12} />
                <span>Save Key</span>
              </button>
              {keySource !== 'none' && (
                <button
                  onClick={handleDeleteApiKey}
                  className="btn btn-secondary btn-sm"
                  style={{ display: 'flex', alignItems: 'center', gap: '6px', color: '#ef4444' }}
                  title="Remove API key from Keychain and local vault"
                >
                  <Trash2 size={12} />
                  <span>Remove</span>
                </button>
              )}
              <button
                onClick={handleTestGeminiConnection}
                disabled={isTestingGemini}
                className="btn btn-secondary btn-sm"
                style={{ display: 'flex', alignItems: 'center', gap: '6px' }}
              >
                <RefreshCw size={12} className={isTestingGemini ? 'animate-spin' : ''} />
                <span>Test Gemini 3.8 Flash</span>
              </button>
            </div>
            {keychainNotice && (
              <div style={{ marginTop: '8px', fontSize: '11px', color: 'var(--accent-teal)', fontFamily: 'var(--font-mono)', display: 'flex', alignItems: 'center', gap: '5px' }}>
                <CheckCircle2 size={13} />
                <span>{keychainNotice}</span>
              </div>
            )}
            {geminiTestResult && (
              <div
                style={{
                  marginTop: '8px',
                  fontSize: '11px',
                  display: 'flex',
                  alignItems: 'center',
                  gap: '6px',
                  padding: '6px 10px',
                  borderRadius: 'var(--radius-sm)',
                  backgroundColor: geminiTestResult.success
                    ? 'rgba(16, 185, 129, 0.1)'
                    : geminiTestResult.code === 'GEMINI_API_KEY_MISSING'
                    ? 'rgba(59, 130, 246, 0.1)'
                    : geminiTestResult.is_quota_error
                    ? 'rgba(245, 158, 11, 0.1)'
                    : 'rgba(239, 68, 68, 0.1)',
                  color: geminiTestResult.success
                    ? 'var(--status-success)'
                    : geminiTestResult.code === 'GEMINI_API_KEY_MISSING'
                    ? '#60a5fa'
                    : geminiTestResult.is_quota_error
                    ? '#f59e0b'
                    : '#ef4444',
                  border: `1px solid ${
                    geminiTestResult.success
                      ? 'rgba(16, 185, 129, 0.3)'
                      : geminiTestResult.code === 'GEMINI_API_KEY_MISSING'
                      ? 'rgba(59, 130, 246, 0.3)'
                      : geminiTestResult.is_quota_error
                      ? 'rgba(245, 158, 11, 0.3)'
                      : 'rgba(239, 68, 68, 0.3)'
                  }`
                }}
              >
                {geminiTestResult.success ? (
                  <CheckCircle2 size={13} />
                ) : geminiTestResult.code === 'GEMINI_API_KEY_MISSING' ? (
                  <Info size={13} />
                ) : (
                  <AlertTriangle size={13} />
                )}
                <span>
                  {geminiTestResult.success
                    ? geminiTestResult.message || `Connected to Google Gemini 3.8 Flash (${geminiTestResult.latency_ms}ms)`
                    : geminiTestResult.error_message || 'Gemini connection failed'}
                </span>
              </div>
            )}
            {healthStatus && (
              <div style={{ marginTop: '8px', fontSize: '11px', color: 'var(--text-muted)', display: 'flex', alignItems: 'center', gap: '5px' }}>
                <CheckCircle2 size={13} />
                <span>FastAPI backend loopback connected (v{healthStatus.version}) &bull; SQLite integrity: {healthStatus.database_integrity}</span>
              </div>
            )}
          </div>

          {/* Observed Model Quotas Card */}
          <div
            style={{
              backgroundColor: 'var(--bg-surface-elevated)',
              borderRadius: 'var(--radius-md)',
              padding: '12px 14px',
              border: '1px solid var(--border-app)',
              marginBottom: '14px'
            }}
          >
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '8px' }}>
              <span style={{ fontSize: '11.5px', fontWeight: 600, color: 'var(--text-main)' }}>
                Active Free-Tier Models & Observed Quota
              </span>
              <span className="badge badge-teal" style={{ fontSize: '10px' }}>₹0 Expenditure Enforced</span>
            </div>

            <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: '10px', fontSize: '11.5px', fontFamily: 'var(--font-mono)' }}>
              <div style={{ padding: '8px', backgroundColor: 'var(--bg-surface-primary)', border: '1px solid var(--border-app)', borderRadius: 'var(--radius-sm)' }}>
                <div style={{ color: 'var(--accent-teal)', fontWeight: 600 }}>{INITIAL_QUOTA_STATUS.primaryModel}</div>
                <div style={{ color: 'var(--text-secondary)', fontSize: '10.5px', marginTop: '2px' }}>
                  Limit: 5 RPM &bull; 20 RPD &bull; Resets Midnight Pacific
                </div>
              </div>

              <div style={{ padding: '8px', backgroundColor: 'var(--bg-surface-primary)', border: '1px solid var(--border-app)', borderRadius: 'var(--radius-sm)' }}>
                <div style={{ color: 'var(--accent-web)', fontWeight: 600 }}>{INITIAL_QUOTA_STATUS.secondaryModel}</div>
                <div style={{ color: 'var(--text-secondary)', fontSize: '10.5px', marginTop: '2px' }}>
                  Limit: 15 RPM &bull; 500 RPD &bull; Resets Midnight Pacific
                </div>
              </div>
            </div>
          </div>

          {/* Locked Free Tier Switch */}
          <div style={{ display: 'flex', alignItems: 'center', gap: '10px', padding: '10px 14px', backgroundColor: 'var(--accent-teal-muted)', borderRadius: 'var(--radius-md)', border: '1px solid rgba(25, 198, 179, 0.35)' }}>
            <Shield size={16} color="var(--accent-teal)" style={{ flexShrink: 0 }} />
            <div style={{ fontSize: '11.5px', color: 'var(--text-main)' }}>
              <strong style={{ color: 'var(--accent-teal)' }}>FREE_TIER_ONLY Policy Active:</strong> Paid model routing and automatic billing upgrades are permanently blocked.
            </div>
          </div>
        </div>

        {/* Data Privacy & Free Tier Terms Consent */}
        <div className="surface-card" style={{ padding: '20px 24px' }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: '10px', marginBottom: '12px' }}>
            <CheckCircle2 size={16} color="var(--accent-ips)" />
            <h2 style={{ fontSize: '14px', fontWeight: 600, color: 'var(--text-main)' }}>
              Academic Privacy & AI Data Consent
            </h2>
          </div>

          <p style={{ fontSize: '11.5px', color: 'var(--text-secondary)', lineHeight: 1.6, marginBottom: '12px' }}>
            All original PDFs, class notes, and student code attempts remain stored locally on your Mac. Excerpts are only sent to Gemini Free-Tier API after your explicit approval.
          </p>

          <label style={{ display: 'flex', alignItems: 'center', gap: '8px', cursor: 'pointer', fontSize: '12px', color: 'var(--text-main)' }}>
            <input
              type="checkbox"
              checked={consentGiven}
              onChange={(e) => setConsentGiven(e.target.checked)}
              style={{ accentColor: 'var(--accent-teal)', width: '15px', height: '15px' }}
            />
            <span>I authorize sending minimal, approved syllabus excerpts to Gemini Free-tier API.</span>
          </label>
        </div>

        {/* Local Storage & Backup Recovery */}
        <div className="surface-card" style={{ padding: '20px 24px' }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: '10px', marginBottom: '12px' }}>
            <HardDrive size={16} color="var(--text-main)" />
            <h2 style={{ fontSize: '14px', fontWeight: 600, color: 'var(--text-main)' }}>
              Local SQLite Database & Term Backups
            </h2>
          </div>

          <div style={{ fontSize: '11.5px', color: 'var(--text-secondary)', marginBottom: '14px' }}>
            Database location:{' '}
            <code style={{ color: 'var(--accent-teal)', backgroundColor: 'var(--bg-surface-elevated)', border: '1px solid var(--border-app)', padding: '2px 6px', borderRadius: '4px' }}>
              ~/Library/Application Support/PracticeGO/practicego.sqlite
            </code>
          </div>

          {/* Backup Action Bar */}
          <div style={{ display: 'flex', flexWrap: 'wrap', gap: '10px', alignItems: 'center', marginBottom: '16px' }}>
            <button onClick={handleCreateBackup} className="btn btn-secondary btn-sm" style={{ display: 'flex', alignItems: 'center', gap: '6px' }}>
              <Database size={13} />
              <span>Create New Backup</span>
            </button>
            <button onClick={handleExportArchive} className="btn btn-secondary btn-sm" style={{ display: 'flex', alignItems: 'center', gap: '6px' }}>
              <Download size={13} />
              <span>Export Term Archive (.zip)</span>
            </button>
            <button
              onClick={handleRestoreBackup}
              disabled={backups.length === 0}
              className="btn btn-secondary btn-sm"
              style={{ display: 'flex', alignItems: 'center', gap: '6px' }}
            >
              <Upload size={13} />
              <span>Restore from Backup</span>
            </button>
          </div>

          {backupActionNotice && (
            <div
              style={{
                padding: '8px 12px',
                borderRadius: 'var(--radius-sm)',
                backgroundColor: 'var(--bg-surface-elevated)',
                border: '1px solid var(--border-bright)',
                color: 'var(--accent-teal)',
                fontSize: '11.5px',
                fontFamily: 'var(--font-mono)',
                marginBottom: '14px'
              }}
            >
              {backupActionNotice}
            </div>
          )}

          {/* Backups List */}
          <div>
            <div style={{ fontSize: '11px', fontWeight: 600, color: 'var(--text-secondary)', marginBottom: '8px', textTransform: 'uppercase' }}>
              Available Snapshots ({backups.length})
            </div>
            {backups.length === 0 ? (
              <div style={{ fontSize: '11px', color: 'var(--text-dim)', fontStyle: 'italic' }}>
                {isLoadingBackups ? 'Loading snapshots...' : 'No manual backups created yet. Click "Create New Backup" above.'}
              </div>
            ) : (
              <div style={{ display: 'flex', flexDirection: 'column', gap: '6px', maxHeight: '140px', overflowY: 'auto' }}>
                {backups.map((b) => (
                  <label
                    key={b.id}
                    style={{
                      display: 'flex',
                      alignItems: 'center',
                      justifyContent: 'space-between',
                      padding: '6px 10px',
                      borderRadius: 'var(--radius-xs)',
                      backgroundColor: selectedBackupId === b.id ? 'var(--bg-surface-hover)' : 'var(--bg-surface-primary)',
                      border: selectedBackupId === b.id ? '1px solid var(--accent-teal)' : '1px solid var(--border-app)',
                      cursor: 'pointer',
                      fontSize: '11.5px',
                      fontFamily: 'var(--font-mono)'
                    }}
                  >
                    <div style={{ display: 'flex', alignItems: 'center', gap: '8px' }}>
                      <input
                        type="radio"
                        name="backup"
                        checked={selectedBackupId === b.id}
                        onChange={() => setSelectedBackupId(b.id)}
                        style={{ accentColor: 'var(--accent-teal)' }}
                      />
                      <span style={{ color: 'var(--text-main)' }}>{b.filename}</span>
                    </div>
                    <span style={{ color: 'var(--text-secondary)', fontSize: '10.5px' }}>
                      {(b.file_size_bytes / 1024).toFixed(1)} KB &bull; {b.created_at.slice(0, 19).replace('T', ' ')}
                    </span>
                  </label>
                ))}
              </div>
            )}
          </div>
        </div>

        {/* Danger Zone */}
        <div style={{ borderRadius: 'var(--radius-lg)', padding: '16px 20px', border: '1px solid rgba(229, 72, 77, 0.3)', backgroundColor: 'rgba(229, 72, 77, 0.03)' }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: '8px', color: 'var(--status-error)', marginBottom: '6px' }}>
            <AlertTriangle size={15} />
            <h3 style={{ fontSize: '13px', fontWeight: 600 }}>Danger Zone</h3>
          </div>
          <p style={{ fontSize: '11.5px', color: 'var(--text-muted)', marginBottom: '10px' }}>
            Clearing semester history is irreversible and requires explicit confirmation.
          </p>
          <button className="btn btn-outline btn-sm" style={{ borderColor: 'var(--status-error)', color: 'var(--status-error)' }}>
            Clear All Practice Data...
          </button>
        </div>
      </div>
    </div>
  );
};
