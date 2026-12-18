import React, { useState, useEffect, useRef } from 'react';
import {
  Folder,
  FileText,
  FileCode,
  Image as ImageIcon,
  Film,
  Archive,
  Upload,
  Download,
  FolderPlus,
  CornerLeftUp,
  XCircle,
  AlertTriangle,
  CheckCircle2,
  Shield,
  Smartphone,
  KeyRound,
  Globe,
  Trash2,
  PauseCircle,
  PlayCircle,
  Lock,
  RefreshCw,
  Monitor,
  Unplug,
  Activity,
  RotateCcw,
  FileUp,
  Eye,
  EyeOff,
  ChevronRight,
} from 'lucide-react';
import { apiClient, ConnectionPreference, StoredCredentials } from '../api/client';
import { consumeSharedAndroidFile } from '../api/nativeBridge';
import { InstantQRSection } from './InstantQRSection';

const BLOCKED_UPLOAD_EXTENSIONS = new Set([
  '.scr',
  '.pif',
  '.com',
  '.hta',
  '.cpl',
  '.msc',
  '.lnk',
  '.url',
]);

const MAX_UPLOAD_BYTES = 2 * 1024 * 1024 * 1024; // 2 GB

function uint8ToBase64(bytes: Uint8Array): string {
  const subChunk = 0x8000;
  const parts: string[] = [];
  for (let i = 0; i < bytes.length; i += subChunk) {
    const slice = bytes.subarray(i, Math.min(i + subChunk, bytes.length));
    parts.push(String.fromCharCode.apply(null, Array.from(slice)));
  }
  return btoa(parts.join(''));
}

function getFileExtension(filename: string): string {
  const idx = filename.lastIndexOf('.');
  if (idx <= 0 || idx === filename.length - 1) return '';
  return filename.slice(idx).toLowerCase();
}

function renderFileVisual(isDir: boolean, extRaw?: string) {
  if (isDir) {
    return {
      bg: 'var(--status-warning-subtle)',
      color: '#FBBF24',
      icon: <Folder size={18} />,
    };
  }
  const ext = (extRaw || '').toLowerCase().replace('.', '');
  if (['png', 'jpg', 'jpeg', 'gif', 'webp', 'svg', 'bmp'].includes(ext)) {
    return {
      bg: 'rgba(16, 185, 129, 0.14)',
      color: '#34D399',
      icon: <ImageIcon size={18} />,
    };
  }
  if (['mp4', 'mkv', 'mov', 'webm', 'avi', 'mp3', 'wav', 'flac'].includes(ext)) {
    return {
      bg: 'rgba(139, 92, 246, 0.16)',
      color: '#A78BFA',
      icon: <Film size={18} />,
    };
  }
  if (['zip', 'rar', '7z', 'tar', 'gz'].includes(ext)) {
    return {
      bg: 'rgba(245, 158, 11, 0.15)',
      color: '#FBBF24',
      icon: <Archive size={18} />,
    };
  }
  if (['js', 'ts', 'tsx', 'py', 'json', 'cs', 'html', 'css', 'md'].includes(ext)) {
    return {
      bg: 'var(--accent-subtle)',
      color: 'var(--accent-light)',
      icon: <FileCode size={18} />,
    };
  }
  return {
    bg: 'var(--accent-subtle)',
    color: 'var(--accent-light)',
    icon: <FileText size={18} />,
  };
}

// ============================================================================
// FILE MANAGEMENT & TRANSFER TAB
// ============================================================================
export const FilesTab: React.FC<{
  showToast: (msg: string) => void;
  onSessionRestored?: () => void;
}> = ({ showToast, onSessionRestored }) => {
  const [shares, setShares] = useState<any[]>([]);
  const [selectedFolderId, setSelectedFolderId] = useState<string>('default-shared');
  const [currentRelPath, setCurrentRelPath] = useState<string>('');
  const [items, setItems] = useState<any[]>([]);
  const [newDirName, setNewDirName] = useState<string>('');
  const [loadingList, setLoadingList] = useState<boolean>(false);
  const [authMissing, setAuthMissing] = useState<boolean>(false);

  // Selected file staging & drag-and-drop state
  const fileInputRef = useRef<HTMLInputElement | null>(null);
  const [selectedFile, setSelectedFile] = useState<File | null>(null);
  const [isDragActive, setIsDragActive] = useState<boolean>(false);

  // Upload progress, duplicate-lock & feedback state
  const uploadingLockRef = useRef<boolean>(false);
  const cancelUploadRef = useRef<boolean>(false);
  const [uploading, setUploading] = useState<boolean>(false);
  const [uploadProgress, setUploadProgress] = useState<number>(0);
  const [uploadedBytes, setUploadedBytes] = useState<number>(0);
  const [uploadFilename, setUploadFilename] = useState<string>('');
  const [downloadingPath, setDownloadingPath] = useState<string | null>(null);

  const [uploadFeedback, setUploadFeedback] = useState<{
    type: 'success' | 'error' | 'warning';
    message: string;
  } | null>(null);

  // Overwrite confirmation modal state
  const [overwritePrompt, setOverwritePrompt] = useState<{
    file: File;
    existingSize: number;
  } | null>(null);

  const formatBytes = (bytes: number) => {
    if (!bytes || bytes <= 0) return '0 B';
    const k = 1024;
    const sizes = ['B', 'KB', 'MB', 'GB'];
    const i = Math.min(sizes.length - 1, Math.floor(Math.log(bytes) / Math.log(k)));
    return parseFloat((bytes / Math.pow(k, i)).toFixed(i === 0 ? 0 : 1)) + ' ' + sizes[i];
  };

  const ensureSessionIfPossible = async (): Promise<boolean> => {
    if (apiClient.getCredentials()) {
      setAuthMissing(false);
      return true;
    }
    if (!apiClient.isSessionDisconnected() && apiClient.getSavedPCs().length === 0) {
      const hostBoot = await apiClient.bootstrapLocalHostSession();
      if (hostBoot) {
        setAuthMissing(false);
        if (onSessionRestored) onSessionRestored();
        return true;
      }
    }
    setAuthMissing(true);
    return false;
  };

  const loadSharesAndBrowse = async (folderId = selectedFolderId, relPath = currentRelPath) => {
    setLoadingList(true);
    try {
      const ready = await ensureSessionIfPossible();
      if (!ready) {
        setLoadingList(false);
        return;
      }
      const sh = await apiClient.request('/api/files/shares');
      const shareList = sh.shares || [];
      setShares(shareList);

      let effectiveFolderId = folderId;
      if (
        shareList.length > 0 &&
        !shareList.some((s: any) => s.folder_id === effectiveFolderId)
      ) {
        effectiveFolderId = shareList[0].folder_id;
        setSelectedFolderId(effectiveFolderId);
      }

      const dir = await apiClient.request(
        `/api/files/browse?folder_id=${encodeURIComponent(
          effectiveFolderId
        )}&rel_path=${encodeURIComponent(relPath)}`
      );
      setItems(dir.items || []);
      setCurrentRelPath(dir.current_rel_path || '');
      setAuthMissing(false);
    } catch (err: any) {
      if (err?.status === 401 || err?.isSessionDisconnected) {
        setAuthMissing(true);
      } else {
        setUploadFeedback({
          type: 'error',
          message: `File browser error: ${err.message}`,
        });
      }
    } finally {
      setLoadingList(false);
    }
  };

  useEffect(() => {
    loadSharesAndBrowse(selectedFolderId, '');
  }, [selectedFolderId]);

  // Receive files shared directly from Android Gallery / Files / WhatsApp (Intent.ACTION_SEND)
  useEffect(() => {
    const checkShared = () => {
      const sharedFile = consumeSharedAndroidFile();
      if (sharedFile) {
        validateAndStageFile(sharedFile);
        showToast(`Ready to upload '${sharedFile.name}' shared from Android!`);
      }
    };
    checkShared();
    window.addEventListener('nexuspc:shared-file', checkShared);
    return () => window.removeEventListener('nexuspc:shared-file', checkShared);
  }, []);

  const handleReconnectFromFiles = async () => {
    try {
      const saved = apiClient.getSavedPCs();
      if (saved.length > 0) {
        await apiClient.reconnectTrustedPC(saved[0].pc_id);
        setAuthMissing(false);
        setUploadFeedback(null);
        if (onSessionRestored) onSessionRestored();
        await loadSharesAndBrowse(selectedFolderId, currentRelPath);
        showToast(`Reconnected to ${saved[0].pc_name}`);
        return;
      }
      const boot = await apiClient.bootstrapLocalHostSession();
      if (boot) {
        setAuthMissing(false);
        setUploadFeedback(null);
        if (onSessionRestored) onSessionRestored();
        await loadSharesAndBrowse(selectedFolderId, currentRelPath);
        showToast(`Connected to ${boot.pc_name}`);
      } else {
        showToast('Pair your device using the QR code on the PC to access shared folders.');
      }
    } catch (err: any) {
      setUploadFeedback({
        type: 'error',
        message: `Could not reconnect session: ${err.message}`,
      });
    }
  };

  const navigateUp = () => {
    if (!currentRelPath) return;
    const parts = currentRelPath.split('/').filter(Boolean);
    parts.pop();
    const parent = parts.join('/');
    loadSharesAndBrowse(selectedFolderId, parent);
  };

  const handleCreateFolder = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!newDirName.trim()) return;
    try {
      await apiClient.request('/api/files/mkdir', {
        method: 'POST',
        body: {
          folder_id: selectedFolderId,
          rel_path: currentRelPath,
          dir_name: newDirName.trim(),
        },
      });
      const createdName = newDirName.trim();
      setNewDirName('');
      showToast(`Created folder '${createdName}'`);
      loadSharesAndBrowse(selectedFolderId, currentRelPath);
    } catch (err: any) {
      setUploadFeedback({ type: 'error', message: err.message });
      showToast(err.message);
    }
  };

  const validateAndStageFile = (file: File | null | undefined) => {
    if (!file) return;
    if (uploadingLockRef.current) {
      showToast('An upload is already in progress. Please wait or cancel it first.');
      return;
    }

    const trimmedName = (file.name || '').trim();
    if (!trimmedName) {
      const msg = 'Invalid file: Selected file does not have a valid filename.';
      setSelectedFile(null);
      setUploadFeedback({ type: 'error', message: msg });
      showToast(msg);
      return;
    }

    const ext = getFileExtension(trimmedName);
    if (ext && BLOCKED_UPLOAD_EXTENSIONS.has(ext)) {
      const msg = `Unsupported file format '${ext}': Executable Windows shell shortcuts and screensaver scripts are restricted for workstation security.`;
      setSelectedFile(null);
      setUploadFeedback({ type: 'error', message: msg });
      showToast(msg);
      return;
    }

    if (file.size > MAX_UPLOAD_BYTES) {
      const msg = `File '${trimmedName}' (${formatBytes(
        file.size
      )}) exceeds the 2 GB maximum single-upload limit.`;
      setSelectedFile(null);
      setUploadFeedback({ type: 'error', message: msg });
      showToast(msg);
      return;
    }

    setSelectedFile(file);
    setUploadFeedback(null);
  };

  const openNativeFilePicker = () => {
    if (uploadingLockRef.current) return;
    if (fileInputRef.current) {
      fileInputRef.current.value = '';
      fileInputRef.current.click();
    }
  };

  const handleFileInputChange = (e: React.ChangeEvent<HTMLInputElement>) => {
    const picked = e.target.files?.[0];
    if (picked) {
      validateAndStageFile(picked);
    }
    e.target.value = '';
  };

  const handleDropZoneDragOver = (e: React.DragEvent<HTMLDivElement>) => {
    e.preventDefault();
    e.stopPropagation();
    if (!uploadingLockRef.current) {
      setIsDragActive(true);
    }
  };

  const handleDropZoneDragLeave = (e: React.DragEvent<HTMLDivElement>) => {
    e.preventDefault();
    e.stopPropagation();
    setIsDragActive(false);
  };

  const handleDropZoneDrop = (e: React.DragEvent<HTMLDivElement>) => {
    e.preventDefault();
    e.stopPropagation();
    setIsDragActive(false);
    if (uploadingLockRef.current) return;
    const dropped = e.dataTransfer?.files?.[0];
    if (dropped) {
      validateAndStageFile(dropped);
    }
  };

  const handleRemoveSelectedFile = () => {
    if (uploadingLockRef.current) return;
    setSelectedFile(null);
    if (fileInputRef.current) {
      fileInputRef.current.value = '';
    }
  };

  const performChunkedUpload = async (file: File, overwrite: boolean = false) => {
    if (uploadingLockRef.current) return;

    setOverwritePrompt(null);
    setUploadFeedback(null);

    const hasAuth = await ensureSessionIfPossible();
    if (!hasAuth) {
      const msg =
        'Cannot upload file: Active authenticated PC session is required. Reconnect or pair your device first.';
      setUploadFeedback({ type: 'error', message: msg });
      showToast(msg);
      return;
    }

    const activeShare = shares.find((s) => s.folder_id === selectedFolderId);
    if (activeShare && !activeShare.writable) {
      const msg = `Shared folder '${activeShare.alias}' is Read-Only. Select a writable shared folder to upload.`;
      setUploadFeedback({ type: 'error', message: msg });
      showToast(msg);
      return;
    }

    uploadingLockRef.current = true;
    cancelUploadRef.current = false;
    setUploading(true);
    setUploadFilename(file.name);
    setUploadProgress(0);
    setUploadedBytes(0);

    let activeTxId: string | null = null;

    try {
      const initRes = await apiClient.request('/api/files/upload/init', {
        method: 'POST',
        timeoutMs: 15000,
        body: {
          folder_id: selectedFolderId,
          rel_dir: currentRelPath,
          filename: file.name,
          total_bytes: file.size,
          overwrite,
        },
      });

      if (initRes.status === 'CONFLICT_EXISTS') {
        uploadingLockRef.current = false;
        setUploading(false);
        setOverwritePrompt({
          file,
          existingSize: initRes.existing_size_bytes || 0,
        });
        return;
      }

      const txId = initRes.transfer_id;
      activeTxId = txId;

      const chunkSize = 512 * 1024;
      let offset = 0;

      while (offset < file.size) {
        if (cancelUploadRef.current) {
          await apiClient.request('/api/files/upload/cancel', {
            method: 'POST',
            body: { transfer_id: txId },
          });
          const cancelMsg = `Upload of '${file.name}' was cancelled and temporary staging data was cleaned up.`;
          setUploadFeedback({ type: 'warning', message: cancelMsg });
          showToast(cancelMsg);
          return;
        }

        const nextEnd = Math.min(offset + chunkSize, file.size);
        const sliceBuffer = await file.slice(offset, nextEnd).arrayBuffer();
        const sliceBytes = new Uint8Array(sliceBuffer);
        const chunkB64 = uint8ToBase64(sliceBytes);

        const chunkRes = await apiClient.request('/api/files/upload/chunk', {
          method: 'POST',
          timeoutMs: 30000,
          body: {
            transfer_id: txId,
            chunk_base64: chunkB64,
          },
        });

        offset = nextEnd;
        setUploadedBytes(offset);
        setUploadProgress(
          chunkRes.progress_percent !== undefined
            ? Math.round(chunkRes.progress_percent)
            : Math.min(99, Math.round((offset / Math.max(1, file.size)) * 100))
        );
      }

      const finalizeRes = await apiClient.request('/api/files/upload/finalize', {
        method: 'POST',
        timeoutMs: 15000,
        body: { transfer_id: txId },
      });

      if (finalizeRes.status !== 'COMPLETED') {
        throw new Error('Server did not confirm upload completion.');
      }

      setUploadProgress(100);
      setUploadedBytes(file.size);
      setSelectedFile(null);
      if (fileInputRef.current) {
        fileInputRef.current.value = '';
      }

      const destLabel = currentRelPath ? `/${currentRelPath}` : '/';
      const successMsg = `Uploaded '${finalizeRes.filename}' (${formatBytes(
        finalizeRes.size_bytes
      )}) to shared folder '${destLabel}'.`;
      setUploadFeedback({ type: 'success', message: successMsg });
      showToast(`Uploaded '${finalizeRes.filename}' (${formatBytes(finalizeRes.size_bytes)})!`);
      await loadSharesAndBrowse(selectedFolderId, currentRelPath);
    } catch (err: any) {
      if (activeTxId && !cancelUploadRef.current) {
        apiClient
          .request('/api/files/upload/cancel', {
            method: 'POST',
            body: { transfer_id: activeTxId },
          })
          .catch(() => {});
      }
      const errMsg = err?.message || 'Unexpected network or storage error during file upload.';
      setUploadFeedback({
        type: 'error',
        message: `Upload failed for '${file.name}': ${errMsg}`,
      });
      showToast(`Upload error: ${errMsg}`);
    } finally {
      uploadingLockRef.current = false;
      setUploading(false);
    }
  };

  const handleCancelUploadClick = () => {
    cancelUploadRef.current = true;
  };

  const handleDownloadFile = async (relPath: string, name: string) => {
    if (downloadingPath) return;
    setDownloadingPath(relPath);
    try {
      const url = `/api/files/download?folder_id=${encodeURIComponent(
        selectedFolderId
      )}&rel_path=${encodeURIComponent(relPath)}`;
      const blob = await apiClient.downloadBlob(url);
      const blobUrl = URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = blobUrl;
      a.download = name;
      document.body.appendChild(a);
      a.click();
      a.remove();
      setTimeout(() => URL.revokeObjectURL(blobUrl), 5000);
      showToast(`Downloaded '${name}' (${formatBytes(blob.size)})`);
    } catch (err: any) {
      setUploadFeedback({
        type: 'error',
        message: `Download error for '${name}': ${err.message}`,
      });
      showToast(`Download failed: ${err.message}`);
    } finally {
      setDownloadingPath(null);
    }
  };

  const selectedFileExt = selectedFile
    ? getFileExtension(selectedFile.name).replace('.', '').toUpperCase() || 'FILE'
    : '';

  const pathSegments = currentRelPath ? currentRelPath.split('/').filter(Boolean) : [];

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: '16px', minWidth: 0 }}>
      {/* Hidden Accessible Native OS File Input */}
      <input
        ref={fileInputRef}
        type="file"
        className="sr-only-input"
        disabled={uploading}
        onChange={handleFileInputChange}
        aria-label="Select file to upload to PC"
      />

      <div className="card">
        <div className="card-header">
          <div>
            <div className="card-title">
              <Folder size={18} color="var(--accent-light)" />
              <span>Authorized Shared Folders & File Transfer</span>
            </div>
            <div className="card-subtitle">
              Sandboxed read/write access to explicitly shared PC directories. Full system drives remain protected.
            </div>
          </div>

          <div style={{ display: 'flex', gap: '8px', flexWrap: 'wrap' }}>
            <button
              type="button"
              className="btn"
              disabled={loadingList}
              onClick={() => loadSharesAndBrowse(selectedFolderId, currentRelPath)}
            >
              <RefreshCw size={14} className={loadingList ? 'spin' : ''} />
              <span>Refresh</span>
            </button>

            <button
              type="button"
              className="btn btn-primary"
              disabled={uploading}
              onClick={openNativeFilePicker}
            >
              <Upload size={15} />
              <span>{uploading ? 'Uploading...' : 'Upload File'}</span>
            </button>
          </div>
        </div>

        {/* Disconnected / Unpaired Session Guidance Banner */}
        {authMissing && (
          <div className="upload-alert-banner warning">
            <div style={{ display: 'flex', alignItems: 'flex-start', gap: '10px', minWidth: 0 }}>
              <AlertTriangle size={17} style={{ flexShrink: 0, marginTop: '1px' }} />
              <div style={{ minWidth: 0 }}>
                <div style={{ fontWeight: 700 }}>Active Session Required for PC File Storage</div>
                <div
                  style={{
                    fontSize: '0.76rem',
                    color: 'var(--text-primary)',
                    marginTop: '2px',
                  }}
                >
                  You can select and stage files below, then reconnect your session to transfer them securely to your PC.
                </div>
              </div>
            </div>
            <button
              type="button"
              className="btn btn-emerald btn-sm"
              onClick={handleReconnectFromFiles}
            >
              <RefreshCw size={13} /> Reconnect
            </button>
          </div>
        )}

        {/* Inline Upload Feedback Banner */}
        {uploadFeedback && (
          <div className={`upload-alert-banner ${uploadFeedback.type}`} role="status">
            <div style={{ display: 'flex', alignItems: 'flex-start', gap: '10px', minWidth: 0 }}>
              {uploadFeedback.type === 'success' ? (
                <CheckCircle2 size={17} style={{ flexShrink: 0, marginTop: '1px' }} />
              ) : (
                <AlertTriangle size={17} style={{ flexShrink: 0, marginTop: '1px' }} />
              )}
              <span style={{ overflowWrap: 'anywhere' }}>{uploadFeedback.message}</span>
            </div>
            <button
              type="button"
              className="btn btn-sm"
              onClick={() => setUploadFeedback(null)}
            >
              Dismiss
            </button>
          </div>
        )}

        {/* Drag-and-Drop + File Picker Zone */}
        {!selectedFile && !uploading && (
          <div
            className={`upload-dropzone ${isDragActive ? 'drag-active' : ''}`}
            onDragOver={handleDropZoneDragOver}
            onDragLeave={handleDropZoneDragLeave}
            onDrop={handleDropZoneDrop}
          >
            <div
              style={{
                display: 'flex',
                alignItems: 'center',
                gap: '12px',
                minWidth: 0,
                flex: '1 1 220px',
              }}
            >
              <div className="tile-icon">
                <FileUp size={19} />
              </div>
              <div style={{ minWidth: 0 }}>
                <div
                  style={{
                    fontWeight: 700,
                    fontSize: '0.86rem',
                    color: 'var(--text-primary)',
                  }}
                >
                  Select or drag & drop a file to transfer to your PC
                </div>
                <div
                  style={{
                    fontSize: '0.74rem',
                    color: 'var(--text-secondary)',
                    marginTop: '2px',
                  }}
                >
                  Supports documents, images, videos, archives & code up to 2 GB • Destination:{' '}
                  <code>/{currentRelPath}</code>
                </div>
              </div>
            </div>

            <button type="button" className="btn" onClick={openNativeFilePicker}>
              <Upload size={14} /> Browse Files
            </button>
          </div>
        )}

        {/* Selected File Metadata & Staged Action Card */}
        {selectedFile && !uploading && (
          <div className="selected-file-card">
            <div
              style={{
                display: 'flex',
                alignItems: 'flex-start',
                justifyContent: 'space-between',
                gap: '12px',
                flexWrap: 'wrap',
              }}
            >
              <div
                style={{
                  display: 'flex',
                  alignItems: 'flex-start',
                  gap: '12px',
                  minWidth: 0,
                  flex: 1,
                }}
              >
                <div className="tile-icon">
                  <FileText size={19} />
                </div>
                <div style={{ minWidth: 0, flex: 1 }}>
                  <div
                    style={{
                      display: 'flex',
                      alignItems: 'center',
                      gap: '8px',
                      flexWrap: 'wrap',
                    }}
                  >
                    <span
                      style={{
                        fontWeight: 700,
                        fontSize: '0.89rem',
                        color: 'var(--text-primary)',
                        overflowWrap: 'anywhere',
                      }}
                    >
                      {selectedFile.name}
                    </span>
                    <span className="pill-badge lan">{selectedFileExt}</span>
                    <span className="pill-badge online">Ready to Upload</span>
                  </div>
                  <div
                    style={{
                      fontSize: '0.75rem',
                      color: 'var(--text-secondary)',
                      marginTop: '4px',
                      overflowWrap: 'anywhere',
                    }}
                  >
                    Size: <b>{formatBytes(selectedFile.size)}</b> (
                    {selectedFile.size.toLocaleString()} bytes) • Type:{' '}
                    <code>{selectedFile.type || 'application/octet-stream'}</code> • Target:{' '}
                    <code>/{currentRelPath}</code>
                  </div>
                </div>
              </div>

              <div
                style={{
                  display: 'flex',
                  alignItems: 'center',
                  gap: '8px',
                  flexWrap: 'wrap',
                }}
              >
                <button
                  type="button"
                  className="btn btn-sm"
                  onClick={openNativeFilePicker}
                >
                  <RefreshCw size={13} /> Replace File
                </button>
                <button
                  type="button"
                  className="btn btn-danger btn-sm"
                  onClick={handleRemoveSelectedFile}
                >
                  <Trash2 size={13} /> Remove
                </button>
                <button
                  type="button"
                  className="btn btn-primary"
                  disabled={uploading}
                  onClick={() => performChunkedUpload(selectedFile, false)}
                >
                  <Upload size={15} /> Start Upload to PC
                </button>
              </div>
            </div>
          </div>
        )}

        {/* Active Transfer Progress & Cancel Card */}
        {uploading && (
          <div className="selected-file-card">
            <div
              style={{
                display: 'flex',
                alignItems: 'center',
                justifyContent: 'space-between',
                gap: '10px',
                flexWrap: 'wrap',
              }}
            >
              <div style={{ display: 'flex', alignItems: 'center', gap: '10px', minWidth: 0 }}>
                <RefreshCw size={16} color="var(--accent-light)" className="spin" />
                <div style={{ minWidth: 0 }}>
                  <div
                    style={{
                      fontSize: '0.85rem',
                      fontWeight: 700,
                      overflowWrap: 'anywhere',
                    }}
                  >
                    Uploading '{uploadFilename}' — {uploadProgress}%
                  </div>
                  <div style={{ fontSize: '0.73rem', color: 'var(--text-secondary)' }}>
                    Transferred {formatBytes(uploadedBytes)}
                    {selectedFile ? ` of ${formatBytes(selectedFile.size)}` : ''} • Do not close tab
                  </div>
                </div>
              </div>

              <button
                type="button"
                className="btn btn-danger btn-sm"
                onClick={handleCancelUploadClick}
              >
                <XCircle size={14} /> Cancel Transfer
              </button>
            </div>
            <div className="progress-track">
              <div className="progress-fill" style={{ width: `${uploadProgress}%` }} />
            </div>
          </div>
        )}

        {/* Shared Folder Selector & New Folder Form */}
        <div className="file-toolbar-grid">
          <select
            className="select-field"
            value={selectedFolderId}
            onChange={(e) => setSelectedFolderId(e.target.value)}
            aria-label="Select shared folder"
          >
            {shares.length === 0 ? (
              <option value="default-shared">Default Shared Folder (Read/Write)</option>
            ) : (
              shares.map((s) => (
                <option key={s.folder_id} value={s.folder_id}>
                  {s.alias} ({s.writable ? 'Read/Write' : 'Read-Only'})
                </option>
              ))
            )}
          </select>

          <form
            onSubmit={handleCreateFolder}
            style={{ display: 'flex', gap: '8px', flexWrap: 'wrap', minWidth: 0 }}
          >
            <input
              className="input-field"
              style={{ flex: '1 1 160px' }}
              placeholder="New subfolder name..."
              value={newDirName}
              onChange={(e) => setNewDirName(e.target.value)}
            />
            <button type="submit" className="btn" disabled={!newDirName.trim()}>
              <FolderPlus size={15} /> New Folder
            </button>
          </form>
        </div>

        {/* Interactive Clickable Path Breadcrumbs */}
        <div
          style={{
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'space-between',
            gap: '10px',
            flexWrap: 'wrap',
            padding: '9px 12px',
            borderRadius: 'var(--radius-sm)',
            background: 'var(--bg-input)',
            border: '1px solid var(--border-subtle)',
            marginBottom: '12px',
          }}
        >
          <div
            style={{
              display: 'flex',
              alignItems: 'center',
              gap: '5px',
              flexWrap: 'wrap',
              minWidth: 0,
              fontFamily: 'var(--font-mono)',
              fontSize: '0.78rem',
            }}
          >
            <button
              type="button"
              className="btn btn-sm"
              style={{ padding: '2px 8px', minHeight: '26px' }}
              onClick={() => loadSharesAndBrowse(selectedFolderId, '')}
            >
              /Root
            </button>
            {pathSegments.map((seg, idx) => {
              const targetRel = pathSegments.slice(0, idx + 1).join('/');
              return (
                <React.Fragment key={targetRel}>
                  <ChevronRight size={13} color="#64748B" />
                  <button
                    type="button"
                    className="btn btn-sm"
                    style={{ padding: '2px 8px', minHeight: '26px' }}
                    onClick={() => loadSharesAndBrowse(selectedFolderId, targetRel)}
                  >
                    {seg}
                  </button>
                </React.Fragment>
              );
            })}
          </div>

          {currentRelPath && (
            <button type="button" className="btn btn-sm" onClick={navigateUp}>
              <CornerLeftUp size={14} /> Up One Level
            </button>
          )}
        </div>

        {/* File & Directory List */}
        <div style={{ display: 'flex', flexDirection: 'column', gap: '8px' }}>
          {items.length === 0 ? (
            <div
              style={{
                padding: '28px 16px',
                textAlign: 'center',
                color: 'var(--text-secondary)',
                background: 'rgba(13, 17, 26, 0.72)',
                borderRadius: 'var(--radius-md)',
                border: '1px solid var(--border-subtle)',
              }}
            >
              This shared folder is currently empty. Click <b>Upload File</b> above to transfer a file to your PC.
            </div>
          ) : (
            items.map((item) => {
              const vis = renderFileVisual(item.is_dir, item.extension);
              return (
                <div key={item.rel_path} className="file-item-row">
                  <div
                    style={{
                      display: 'flex',
                      alignItems: 'center',
                      gap: '12px',
                      cursor: item.is_dir ? 'pointer' : 'default',
                      flex: '1 1 200px',
                      minWidth: 0,
                    }}
                    onClick={() => {
                      if (item.is_dir) loadSharesAndBrowse(selectedFolderId, item.rel_path);
                    }}
                  >
                    <div
                      className="tile-icon"
                      style={{
                        width: '38px',
                        height: '38px',
                        background: vis.bg,
                        color: vis.color,
                      }}
                    >
                      {vis.icon}
                    </div>
                    <div style={{ minWidth: 0, flex: 1 }}>
                      <div
                        style={{
                          fontWeight: 700,
                          fontSize: '0.86rem',
                          color: 'var(--text-primary)',
                          overflowWrap: 'anywhere',
                        }}
                      >
                        {item.name}
                      </div>
                      <div
                        style={{
                          fontSize: '0.73rem',
                          color: 'var(--text-secondary)',
                          marginTop: '2px',
                          overflowWrap: 'anywhere',
                        }}
                      >
                        {item.is_dir
                          ? 'Directory'
                          : `${formatBytes(item.size_bytes)} • ${
                              item.extension ? item.extension.toUpperCase() : 'FILE'
                            }`}{' '}
                        • Modified {new Date(item.modified_at).toLocaleString()}
                      </div>
                    </div>
                  </div>

                  {!item.is_dir && (
                    <button
                      type="button"
                      className="btn btn-sm"
                      disabled={downloadingPath === item.rel_path}
                      onClick={() => handleDownloadFile(item.rel_path, item.name)}
                    >
                      <Download size={14} />
                      <span>
                        {downloadingPath === item.rel_path ? 'Downloading...' : 'Download'}
                      </span>
                    </button>
                  )}
                </div>
              );
            })
          )}
        </div>
      </div>

      {/* Overwrite Confirmation Modal */}
      {overwritePrompt && (
        <div className="modal-backdrop">
          <div className="modal-card">
            <div className="card-title" style={{ color: '#FBBF24', marginBottom: '10px' }}>
              <AlertTriangle size={20} />
              <span>Overwrite Existing File?</span>
            </div>
            <p
              className="card-subtitle"
              style={{ color: 'var(--text-primary)', marginBottom: '18px' }}
            >
              A file named <b>{overwritePrompt.file.name}</b> (
              {formatBytes(overwritePrompt.existingSize)}) already exists in this shared folder on
              your PC. Do you want to replace it?
            </p>
            <div
              style={{
                display: 'flex',
                justifyContent: 'flex-end',
                gap: '8px',
                flexWrap: 'wrap',
              }}
            >
              <button
                type="button"
                className="btn"
                onClick={() => setOverwritePrompt(null)}
              >
                Keep Existing
              </button>
              <button
                type="button"
                className="btn btn-danger"
                onClick={() => performChunkedUpload(overwritePrompt.file, true)}
              >
                Confirm Overwrite
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
};

// ============================================================================
// PC MANAGEMENT, PAIRING & SECURITY SETTINGS TAB
// ============================================================================
export const SettingsTab: React.FC<{
  showToast: (msg: string) => void;
  onPairingSuccess?: () => void;
  onAuthChange?: (authenticated: boolean) => void;
}> = ({ showToast, onPairingSuccess, onAuthChange }) => {
  const [devices, setDevices] = useState<any[]>([]);
  const [auditLogs, setAuditLogs] = useState<any[]>([]);
  const [localDashboard, setLocalDashboard] = useState<any>(null);
  const [savedPCs, setSavedPCs] = useState<StoredCredentials[]>(apiClient.getSavedPCs());
  const [connPref, setConnPref] = useState<ConnectionPreference>(
    apiClient.getConnectionPreference()
  );

  // Pairing Form State
  const [pairingCodeInput, setPairingCodeInput] = useState<string>('');
  const [deviceNameInput, setDeviceNameInput] = useState<string>('Galaxy S25 Ultra Remote');
  const [pendingRequestId, setPendingRequestId] = useState<string | null>(null);
  const [verificationPin, setVerificationPin] = useState<string>('');

  const notifyParentAuthUpdated = () => {
    const isAuth = Boolean(apiClient.getCredentials());
    if (onPairingSuccess) onPairingSuccess();
    if (onAuthChange) onAuthChange(isAuth);
  };

  const loadSettingsData = async () => {
    setSavedPCs(apiClient.getSavedPCs());
    const creds = apiClient.getCredentials();
    if (creds && !creds.session_disconnected && creds.session_token) {
      try {
        const devRes = await apiClient.request('/api/devices');
        setDevices(devRes.devices || []);
        const logRes = await apiClient.request('/api/security/audit-logs?limit=30');
        setAuditLogs(logRes.logs || []);
      } catch {
        // Ignore if session is disconnected
      }
    }

    if (!apiClient.isNativeApp()) {
      try {
        const resp = await fetch('/api/local/dashboard');
        if (resp.ok) {
          const dash = await resp.json();
          setLocalDashboard(dash);
          if (dash.trusted_devices) {
            setDevices(dash.trusted_devices);
          }
          if (dash.recent_audit_logs) {
            setAuditLogs(dash.recent_audit_logs);
          }
          if (!pairingCodeInput && dash.pairing_session?.pairing_code) {
            setPairingCodeInput(dash.pairing_session.pairing_code);
          }
        }
      } catch {
        // Not on localhost
      }
    }
  };

  useEffect(() => {
    loadSettingsData();
    const t = setInterval(loadSettingsData, 3000);
    return () => clearInterval(t);
  }, []);

  useEffect(() => {
    if (!pendingRequestId) return;
    const timer = setInterval(async () => {
      try {
        const res = await fetch(apiClient.resolveUrl(`/api/pair/status/${pendingRequestId}`));
        if (!res.ok) return;
        const data = await res.json();
        if (data.status === 'APPROVED' && data.session_token) {
          apiClient.saveCredentials({
            device_id: data.device_id,
            device_name: data.device_name,
            session_token: data.session_token,
            device_secret: data.device_secret,
            pc_id: data.pc_info.pc_id,
            pc_name: data.pc_info.pc_name,
            lan_ip: data.pc_info.lan_ip,
            http_port: data.pc_info.http_port,
            relay_url: data.pc_info.relay_url,
            permissions: data.permissions,
            session_disconnected: false,
          });
          setPendingRequestId(null);
          showToast(`Successfully paired as '${data.device_name}'!`);
          notifyParentAuthUpdated();
          loadSettingsData();
        } else if (data.status === 'REJECTED') {
          setPendingRequestId(null);
          showToast('Pairing request was rejected on the PC.');
        }
      } catch {
        // ignore
      }
    }, 1500);
    return () => clearInterval(timer);
  }, [pendingRequestId]);

  const handleStartPairing = async (e: React.FormEvent) => {
    e.preventDefault();
    try {
      const resp = await fetch(apiClient.resolveUrl('/api/pair/request'), {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          pairing_code: pairingCodeInput.trim(),
          device_name: deviceNameInput.trim() || 'Smartphone Remote',
          platform: 'Android / iOS Mobile',
        }),
      });
      const data = await resp.json();
      if (!resp.ok) throw new Error(data.detail || 'Pairing failed');

      if (data.status === 'APPROVED' && data.session_token) {
        apiClient.saveCredentials({
          device_id: data.device_id,
          device_name: data.device_name,
          session_token: data.session_token,
          device_secret: data.device_secret,
          pc_id: data.pc_info.pc_id,
          pc_name: data.pc_info.pc_name,
          lan_ip: data.pc_info.lan_ip,
          http_port: data.pc_info.http_port,
          relay_url: data.pc_info.relay_url,
          permissions: data.permissions,
          session_disconnected: false,
        });
        showToast('Paired and authenticated with PC!');
        notifyParentAuthUpdated();
        loadSettingsData();
      } else if (data.status === 'PENDING_PC_APPROVAL') {
        setPendingRequestId(data.request_id);
        setVerificationPin(data.verification_pin);
        showToast('Pairing request sent! Approve the connection on your PC.');
        loadSettingsData();
      }
    } catch (err: any) {
      showToast(err.message);
    }
  };

  const handlePcResolvePairing = async (reqId: string, approve: boolean) => {
    try {
      await fetch('/api/local/pairing/resolve', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ request_id: reqId, approve }),
      });
      loadSettingsData();
    } catch (err: any) {
      showToast(err.message);
    }
  };

  const handleLocalControl = async (body: any, successMsg?: string) => {
    try {
      const resp = await fetch('/api/local/control', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(body),
      });
      if (!resp.ok) {
        const err = await resp.json().catch(() => ({}));
        throw new Error(err.detail || 'Control action failed');
      }
      if (successMsg) showToast(successMsg);
      await loadSettingsData();
      notifyParentAuthUpdated();
    } catch (err: any) {
      showToast(err.message);
    }
  };

  const handleDisconnectDeviceSession = async (deviceId: string, name: string) => {
    const currentId = apiClient.getCredentials()?.device_id;
    try {
      if (localDashboard) {
        await fetch('/api/local/control', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ action: 'disconnect_device', device_id: deviceId }),
        });
      } else {
        await apiClient.request(`/api/devices/${deviceId}/disconnect`, { method: 'POST' });
      }
      if (currentId === deviceId) {
        apiClient.markSessionDisconnectedFromServer();
      }
      showToast(
        `Disconnected active session for '${name}'. Device remains paired for 1-tap Reconnect.`
      );
      await loadSettingsData();
      notifyParentAuthUpdated();
    } catch (err: any) {
      showToast(err.message);
    }
  };

  const handleRevokeDevice = async (deviceId: string, name: string) => {
    try {
      if (localDashboard) {
        await fetch('/api/local/control', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ action: 'revoke_device', device_id: deviceId }),
        });
      } else {
        await apiClient.request(`/api/devices/${deviceId}`, { method: 'DELETE' });
      }
      showToast(`Revoked and removed trusted device '${name}'. New pairing required.`);
      await loadSettingsData();
      notifyParentAuthUpdated();
    } catch (err: any) {
      showToast(err.message);
    }
  };

  const handleTogglePermission = async (device: any, permKey: string) => {
    const updatedPerms = {
      ...device.permissions,
      [permKey]: !device.permissions[permKey],
    };
    try {
      await apiClient.request(`/api/devices/${device.device_id}/permissions`, {
        method: 'PUT',
        body: { permissions: updatedPerms },
      });
      showToast(`Updated '${permKey}' permission for ${device.device_name}`);
      loadSettingsData();
    } catch (err: any) {
      showToast(err.message);
    }
  };

  const handleChangeConnPref = (pref: ConnectionPreference) => {
    setConnPref(pref);
    apiClient.setConnectionPreference(pref);
    showToast(`Connection mode set to ${pref.replace('_', ' ')}`);
    notifyParentAuthUpdated();
  };

  const formatDuration = (sec?: number) => {
    if (!sec || sec < 0) return '0s';
    const m = Math.floor(sec / 60);
    const s = sec % 60;
    if (m === 0) return `${s}s`;
    return `${m}m ${s}s`;
  };

  const activeSessions: any[] = localDashboard?.active_sessions || [];

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: '16px', minWidth: 0 }}>
      {/* Dedicated Instant QR Pairing Section */}
      {localDashboard && (
        <InstantQRSection
          localDashboard={localDashboard}
          onRefreshDashboard={loadSettingsData}
          showToast={showToast}
        />
      )}

      {/* PC Companion Management Console */}
      {localDashboard && (
        <div className="card">
          <div className="card-header">
            <div>
              <div className="card-title">
                <Activity size={18} color="#10B981" />
                <span>PC Companion Active Remote Sessions ({activeSessions.length})</span>
              </div>
              <div className="card-subtitle">
                Live connected mobile sessions on {localDashboard.pc_name} (
                {localDashboard.lan_ip}:{localDashboard.http_port}) • Disconnecting ends the
                session while keeping the phone paired
              </div>
            </div>

            <div style={{ display: 'flex', gap: '8px', flexWrap: 'wrap' }}>
              <button
                type="button"
                className="btn btn-amber btn-sm"
                onClick={() =>
                  handleLocalControl(
                    { action: 'disconnect_all' },
                    'All active mobile sessions disconnected (devices remain paired).'
                  )
                }
              >
                <Unplug size={14} /> Disconnect All
              </button>

              <button
                type="button"
                className={`btn btn-sm ${
                  localDashboard.remote_access_paused ? 'btn-emerald' : ''
                }`}
                onClick={() =>
                  handleLocalControl(
                    { action: 'toggle_pause' },
                    localDashboard.remote_access_paused
                      ? 'Remote access resumed.'
                      : 'Remote access paused.'
                  )
                }
              >
                {localDashboard.remote_access_paused ? (
                  <>
                    <PlayCircle size={14} /> Resume Access
                  </>
                ) : (
                  <>
                    <PauseCircle size={14} /> Pause Access
                  </>
                )}
              </button>

              <button
                type="button"
                className="btn btn-sm"
                onClick={() =>
                  handleLocalControl(
                    {
                      action: 'toggle_session_banner',
                      hidden: !localDashboard.hide_session_banner,
                    },
                    localDashboard.hide_session_banner
                      ? 'Top ACTIVE REMOTE SESSION banner shown on PC desktop.'
                      : 'Top ACTIVE REMOTE SESSION banner hidden on PC desktop.'
                  )
                }
              >
                {localDashboard.hide_session_banner ? (
                  <>
                    <Eye size={14} /> Show Top Banner
                  </>
                ) : (
                  <>
                    <EyeOff size={14} /> Hide Top Banner
                  </>
                )}
              </button>

              <button
                type="button"
                className="btn btn-sm"
                onClick={() =>
                  handleLocalControl(
                    { action: 'restart_service' },
                    'PC Companion subsystems refreshed and QR session rotated.'
                  )
                }
              >
                <RotateCcw size={14} /> Restart Service
              </button>
            </div>
          </div>

          {activeSessions.length === 0 ? (
            <div
              style={{
                padding: '18px',
                borderRadius: 'var(--radius-md)',
                background: 'rgba(11, 15, 24, 0.72)',
                border: '1px solid var(--border-subtle)',
                color: 'var(--text-secondary)',
                fontSize: '0.83rem',
                textAlign: 'center',
              }}
            >
              No mobile sessions are currently connected. Trusted phones can tap <b>Reconnect</b>{' '}
              or scan the QR code to start a session.
            </div>
          ) : (
            <div style={{ display: 'flex', flexDirection: 'column', gap: '10px' }}>
              {activeSessions.map((sess: any) => (
                <div
                  key={sess.device_id}
                  style={{
                    padding: '14px 15px',
                    borderRadius: 'var(--radius-md)',
                    background: 'rgba(11, 15, 24, 0.78)',
                    border: '1px solid rgba(16, 185, 129, 0.35)',
                    display: 'flex',
                    alignItems: 'center',
                    justifyContent: 'space-between',
                    flexWrap: 'wrap',
                    gap: '12px',
                    minWidth: 0,
                  }}
                >
                  <div style={{ minWidth: 0, flex: '1 1 220px' }}>
                    <div
                      style={{
                        fontWeight: 700,
                        fontSize: '0.9rem',
                        display: 'flex',
                        alignItems: 'center',
                        flexWrap: 'wrap',
                        gap: '8px',
                      }}
                    >
                      <span>{sess.device_name}</span>
                      <span className="pill-badge online">
                        <span className="status-dot" /> Connected
                      </span>
                      <span className="pill-badge lan">{sess.mode || 'LOCAL_LAN'}</span>
                      {sess.ws_streaming && (
                        <span className="pill-badge relay">Streaming Desktop</span>
                      )}
                    </div>
                    <div
                      style={{
                        fontSize: '0.75rem',
                        color: 'var(--text-secondary)',
                        marginTop: '4px',
                        overflowWrap: 'anywhere',
                      }}
                    >
                      IP: <code>{sess.ip_address}</code> • Connected:{' '}
                      <b>{formatDuration(sess.duration_seconds)}</b> • Last Command:{' '}
                      <code>{sess.last_command}</code>
                    </div>
                  </div>

                  <div style={{ display: 'flex', gap: '8px', flexWrap: 'wrap' }}>
                    <button
                      type="button"
                      className="btn btn-amber btn-sm"
                      onClick={() =>
                        handleDisconnectDeviceSession(sess.device_id, sess.device_name)
                      }
                    >
                      <Unplug size={14} /> Disconnect Session
                    </button>
                    <button
                      type="button"
                      className="btn btn-danger btn-sm"
                      onClick={() => handleRevokeDevice(sess.device_id, sess.device_name)}
                    >
                      <Trash2 size={14} /> Revoke Device
                    </button>
                  </div>
                </div>
              ))}
            </div>
          )}
        </div>
      )}

      {/* Saved PCs */}
      <div className="card">
        <div className="card-header">
          <div>
            <div className="card-title">
              <Monitor size={18} color="var(--accent-light)" />
              <span>Saved Paired PCs on This Device ({savedPCs.length})</span>
            </div>
            <div className="card-subtitle">
              Switch between saved PCs, 1-tap Reconnect after disconnecting, or Forget a paired PC
            </div>
          </div>
        </div>

        {savedPCs.length === 0 ? (
          <div
            style={{
              padding: '16px',
              borderRadius: 'var(--radius-md)',
              background: 'rgba(11, 15, 24, 0.72)',
              border: '1px solid var(--border-subtle)',
              fontSize: '0.83rem',
              color: 'var(--text-secondary)',
            }}
          >
            No PCs saved on this device yet. Scan the QR code on your PC to pair and save automatically.
          </div>
        ) : (
          <div style={{ display: 'flex', flexDirection: 'column', gap: '10px' }}>
            {savedPCs.map((pc) => {
              const currentCreds = apiClient.getCredentials();
              const isCurrent = currentCreds?.pc_id === pc.pc_id;
              const isDisconnected = Boolean(pc.session_disconnected || !pc.session_token);
              return (
                <div
                  key={pc.pc_id}
                  style={{
                    padding: '14px 15px',
                    borderRadius: 'var(--radius-md)',
                    background: 'rgba(11, 15, 24, 0.78)',
                    border: `1px solid ${
                      isCurrent && !isDisconnected
                        ? 'var(--accent-border)'
                        : 'var(--border-subtle)'
                    }`,
                    display: 'flex',
                    alignItems: 'center',
                    justifyContent: 'space-between',
                    flexWrap: 'wrap',
                    gap: '12px',
                    minWidth: 0,
                  }}
                >
                  <div style={{ minWidth: 0, flex: '1 1 200px' }}>
                    <div
                      style={{
                        fontWeight: 700,
                        fontSize: '0.9rem',
                        display: 'flex',
                        alignItems: 'center',
                        flexWrap: 'wrap',
                        gap: '8px',
                      }}
                    >
                      <span>{pc.pc_name}</span>
                      {isCurrent && !isDisconnected ? (
                        <span className="pill-badge online">Connected</span>
                      ) : (
                        <span className="pill-badge disconnected">Paired • Disconnected</span>
                      )}
                    </div>
                    <div
                      style={{
                        fontSize: '0.75rem',
                        color: 'var(--text-secondary)',
                        marginTop: '4px',
                        overflowWrap: 'anywhere',
                      }}
                    >
                      LAN URL: <code>http://{pc.lan_ip}:{pc.http_port}</code> • Identity:{' '}
                      <b>{pc.device_name}</b>
                    </div>
                  </div>

                  <div style={{ display: 'flex', gap: '8px', flexWrap: 'wrap' }}>
                    {isCurrent && !isDisconnected ? (
                      <button
                        type="button"
                        className="btn btn-amber btn-sm"
                        onClick={async () => {
                          await apiClient.disconnectActiveSession();
                          setSavedPCs(apiClient.getSavedPCs());
                          notifyParentAuthUpdated();
                          showToast(
                            `Disconnected active session from '${pc.pc_name}'. Device remains paired.`
                          );
                        }}
                      >
                        <Unplug size={14} /> Disconnect
                      </button>
                    ) : (
                      <button
                        type="button"
                        className="btn btn-emerald btn-sm"
                        onClick={async () => {
                          try {
                            const updated = await apiClient.reconnectTrustedPC(pc.pc_id);
                            setSavedPCs(apiClient.getSavedPCs());
                            notifyParentAuthUpdated();
                            showToast(`Reconnected to trusted PC '${updated.pc_name}'!`);
                          } catch (err: any) {
                            showToast(`Reconnect failed: ${err.message}`);
                          }
                        }}
                      >
                        <RefreshCw size={14} /> Reconnect Now
                      </button>
                    )}

                    <button
                      type="button"
                      className="btn btn-danger btn-sm"
                      onClick={() => {
                        apiClient.forgetSavedPC(pc.pc_id);
                        setSavedPCs(apiClient.getSavedPCs());
                        notifyParentAuthUpdated();
                        showToast(`Removed saved PC '${pc.pc_name}' from this device.`);
                      }}
                    >
                      <Trash2 size={14} /> Forget PC
                    </button>
                  </div>
                </div>
              );
            })}
          </div>
        )}
      </div>

      {/* Trusted Paired Devices & Granular Permission Controls */}
      <div className="card">
        <div className="card-header">
          <div>
            <div className="card-title">
              <Shield size={18} color="#10B981" />
              <span>Trusted Paired Devices ({devices.length})</span>
            </div>
            <div className="card-subtitle">
              Disconnect terminates the active session while keeping the device paired • Revoke removes the trusted device completely
            </div>
          </div>
        </div>

        {devices.length === 0 ? (
          <div style={{ fontSize: '0.83rem', color: 'var(--text-secondary)' }}>
            No trusted devices registered yet.
          </div>
        ) : (
          <div style={{ display: 'flex', flexDirection: 'column', gap: '12px' }}>
            {devices.map((dev) => {
              const isSessionActive =
                dev.session_active !== undefined
                  ? Boolean(dev.session_active)
                  : Boolean(dev.is_online);
              return (
                <div
                  key={dev.device_id}
                  style={{
                    padding: '15px',
                    borderRadius: 'var(--radius-md)',
                    background: 'rgba(11, 15, 24, 0.78)',
                    border: `1px solid ${
                      isSessionActive ? 'rgba(16, 185, 129, 0.35)' : 'var(--border-subtle)'
                    }`,
                    minWidth: 0,
                  }}
                >
                  <div
                    style={{
                      display: 'flex',
                      justifyContent: 'space-between',
                      alignItems: 'flex-start',
                      marginBottom: '12px',
                      flexWrap: 'wrap',
                      gap: '10px',
                    }}
                  >
                    <div style={{ minWidth: 0, flex: '1 1 200px' }}>
                      <div
                        style={{
                          fontWeight: 700,
                          fontSize: '0.9rem',
                          display: 'flex',
                          alignItems: 'center',
                          gap: '8px',
                          flexWrap: 'wrap',
                        }}
                      >
                        <span>{dev.device_name}</span>
                        {dev.is_current_device && (
                          <span className="pill-badge lan">This Device</span>
                        )}
                        {isSessionActive ? (
                          <span className="pill-badge online">● Connected Session</span>
                        ) : (
                          <span className="pill-badge disconnected">Paired • Disconnected</span>
                        )}
                      </div>
                      <div
                        style={{
                          fontSize: '0.74rem',
                          color: 'var(--text-secondary)',
                          marginTop: '4px',
                          overflowWrap: 'anywhere',
                        }}
                      >
                        Platform: {dev.platform} • IP: <code>{dev.ip_address}</code> • Last seen:{' '}
                        {new Date(dev.last_seen).toLocaleTimeString()}
                      </div>
                    </div>

                    <div style={{ display: 'flex', gap: '8px', flexWrap: 'wrap' }}>
                      {isSessionActive && (
                        <button
                          type="button"
                          className="btn btn-amber btn-sm"
                          onClick={() =>
                            handleDisconnectDeviceSession(dev.device_id, dev.device_name)
                          }
                          title="Terminate current session while keeping device paired"
                        >
                          <Unplug size={14} /> Disconnect Session
                        </button>
                      )}

                      <button
                        type="button"
                        className="btn btn-danger btn-sm"
                        onClick={() => handleRevokeDevice(dev.device_id, dev.device_name)}
                        title="Remove trusted device and require re-pairing"
                      >
                        <Trash2 size={14} /> Revoke Device
                      </button>
                    </div>
                  </div>

                  {/* Granular Permission Chips */}
                  <div style={{ display: 'flex', gap: '6px', flexWrap: 'wrap' }}>
                    {Object.entries(dev.permissions || {}).map(([permKey, enabled]) => (
                      <button
                        type="button"
                        key={permKey}
                        className={`btn btn-sm ${enabled ? 'btn-emerald' : ''}`}
                        onClick={() => handleTogglePermission(dev, permKey)}
                      >
                        <span>
                          {enabled ? '✓ ' : '✕ '}
                          {permKey.replace(/_/g, ' ')}
                        </span>
                      </button>
                    ))}
                  </div>
                </div>
              );
            })}
          </div>
        )}
      </div>

      {/* Network Transport Mode */}
      <div className="card">
        <div className="card-header">
          <div>
            <div className="card-title">
              <Globe size={18} color="var(--accent-light)" />
              <span>Network Transport & Remote Access Mode</span>
            </div>
            <div className="card-subtitle">
              Works locally over Wi-Fi without cloud subscriptions, or outside the home network via the Encrypted Relay Tunnel
            </div>
          </div>
        </div>

        <div className="grid-3">
          {(
            [
              {
                id: 'AUTO',
                title: 'Auto Failover (Recommended)',
                desc: 'Uses fast Local LAN when home, fails over to Secure Relay outside',
              },
              {
                id: 'LOCAL_LAN',
                title: 'Local Network Only',
                desc: 'Direct Wi-Fi / Ethernet LAN connection with minimum latency',
              },
              {
                id: 'REMOTE_RELAY',
                title: 'Force Secure Remote Relay',
                desc: 'Route through outbound encrypted tunnel (Simulates Mobile Data)',
              },
            ] as const
          ).map((mode) => (
            <button
              type="button"
              key={mode.id}
              className={`action-tile stacked ${connPref === mode.id ? 'is-selected' : ''}`}
              onClick={() => handleChangeConnPref(mode.id)}
            >
              <div className="tile-title">{mode.title}</div>
              <div className="tile-desc">{mode.desc}</div>
            </button>
          ))}
        </div>
      </div>

      {/* Manual 6-Digit Pairing Section */}
      <div className="card">
        <div className="card-header">
          <div>
            <div className="card-title">
              <Smartphone size={18} color="var(--accent-light)" />
              <span>Manual 6-Digit Pairing (Fallback if Camera Unavailable)</span>
            </div>
            <div className="card-subtitle">
              Pair any browser or smartphone manually using the temporary 6-digit code displayed on the PC
            </div>
          </div>
        </div>

        <form
          onSubmit={handleStartPairing}
          style={{
            display: 'grid',
            gridTemplateColumns: 'repeat(auto-fit, minmax(min(100%, 210px), 1fr))',
            gap: '12px',
            alignItems: 'end',
          }}
        >
          <div style={{ minWidth: 0 }}>
            <label
              style={{ fontSize: '0.76rem', color: 'var(--text-secondary)', fontWeight: 600 }}
            >
              Smartphone / Browser Name
            </label>
            <input
              className="input-field"
              value={deviceNameInput}
              onChange={(e) => setDeviceNameInput(e.target.value)}
              placeholder="e.g., My Android Phone"
              style={{ marginTop: '5px' }}
            />
          </div>

          <div style={{ minWidth: 0 }}>
            <label
              style={{ fontSize: '0.76rem', color: 'var(--text-secondary)', fontWeight: 600 }}
            >
              6-Digit PC Pairing Code
            </label>
            <input
              className="input-field"
              value={pairingCodeInput}
              onChange={(e) => setPairingCodeInput(e.target.value)}
              placeholder="Enter 6-digit code"
              style={{ marginTop: '5px', fontFamily: 'var(--font-mono)', fontSize: '0.95rem' }}
            />
          </div>

          <button type="submit" className="btn btn-primary" style={{ minHeight: '38px' }}>
            <KeyRound size={15} /> Request Secure Pairing
          </button>
        </form>

        {pendingRequestId && (
          <div
            style={{
              marginTop: '14px',
              padding: '12px 14px',
              borderRadius: 'var(--radius-md)',
              background: 'var(--status-warning-subtle)',
              border: '1px solid rgba(245, 158, 11, 0.45)',
              display: 'flex',
              alignItems: 'center',
              justifyContent: 'space-between',
              flexWrap: 'wrap',
              gap: '10px',
            }}
          >
            <div style={{ minWidth: 0 }}>
              <div style={{ fontWeight: 700, color: '#FBBF24' }}>
                Awaiting Approval on PC (Verification PIN: {verificationPin})
              </div>
              <div style={{ fontSize: '0.77rem', color: 'var(--text-primary)', marginTop: '3px' }}>
                Approve the connection in the PC System Tray dialog or click Approve on PC.
              </div>
            </div>
            {localDashboard && (
              <button
                type="button"
                className="btn btn-emerald btn-sm"
                onClick={() => handlePcResolvePairing(pendingRequestId, true)}
              >
                Approve on PC
              </button>
            )}
          </div>
        )}
      </div>

      {/* Security & Connection Activity Log Viewer */}
      <div className="card">
        <div className="card-header">
          <div>
            <div className="card-title">
              <Lock size={18} color="#F59E0B" />
              <span>Live Connection Activity & Security Audit Log</span>
            </div>
            <div className="card-subtitle">
              Tamper-evident record of connections, disconnections, file transfers, app launches, and security events
            </div>
          </div>
        </div>

        <div
          style={{
            display: 'flex',
            flexDirection: 'column',
            gap: '6px',
            maxHeight: '280px',
            overflowY: 'auto',
          }}
        >
          {auditLogs.length === 0 ? (
            <div
              style={{
                fontSize: '0.82rem',
                color: 'var(--text-secondary)',
                padding: '8px 0',
              }}
            >
              No security events recorded yet in this session.
            </div>
          ) : (
            auditLogs.map((log: any) => (
              <div
                key={log.id + log.timestamp}
                style={{
                  padding: '9px 12px',
                  borderRadius: 'var(--radius-sm)',
                  background: 'var(--bg-input)',
                  border: '1px solid var(--border-subtle)',
                  fontSize: '0.76rem',
                  display: 'flex',
                  justifyContent: 'space-between',
                  gap: '10px',
                  flexWrap: 'wrap',
                  minWidth: 0,
                }}
              >
                <div style={{ minWidth: 0, flex: '1 1 220px', overflowWrap: 'anywhere' }}>
                  <span style={{ fontWeight: 700, color: 'var(--accent-light)' }}>
                    [{log.event_type}]
                  </span>{' '}
                  <b>{log.operation}</b> — {log.details}{' '}
                  <span style={{ color: 'var(--text-secondary)' }}>({log.device_name})</span>
                </div>
                <div style={{ color: 'var(--text-secondary)', flexShrink: 0 }}>
                  <span
                    style={{
                      color:
                        log.status === 'SUCCESS' || log.status === 'VERIFIED'
                          ? '#34D399'
                          : log.status === 'BLOCKED' || String(log.status).startsWith('FAILED')
                          ? '#F87171'
                          : '#FBBF24',
                      fontWeight: 700,
                      marginRight: '8px',
                    }}
                  >
                    {log.status}
                  </span>
                  {new Date(log.timestamp).toLocaleTimeString()}
                </div>
              </div>
            ))
          )}
        </div>
      </div>
    </div>
  );
};
