import React, { useEffect, useMemo, useState } from 'react';
import { createRoot } from 'react-dom/client';
import { Activity, ArrowDownRight, ArrowRight, AudioLines, Bell, BookmarkCheck, BookOpen, Check, CheckCheck, ChevronRight, CircleHelp, Clock3, Command, Cpu, FileText, Fingerprint, FolderKanban, GitBranch, History, LayoutDashboard, LockKeyhole, LogOut, Mail, Menu, MessageSquareText, Mic2, Mic, Plus, RefreshCw, Search, Send, ShieldCheck, Sparkles, Trash2, Users, UserX, X, XCircle, Zap } from 'lucide-react';
import './style.css';

const API = import.meta.env.VITE_API_URL !== undefined
  ? import.meta.env.VITE_API_URL
  : (window.location.protocol === 'https:'
      ? ''
      : `${window.location.protocol}//${window.location.hostname || 'ancient-fox.lancert.dev'}:8000`);
const cx = (...v) => v.filter(Boolean).join(' ');

function App() {
  const [token, setToken] = useState(localStorage.getItem('mi_token') || '');
  const [user, setUser] = useState(null);
  const [authMode, setAuthMode] = useState('login');
  const [authForm, setAuthForm] = useState({ name: '', email: '', password: '' });
  const [authBusy, setAuthBusy] = useState(false);
  const [authError, setAuthError] = useState('');
  const [meetings, setMeetings] = useState([]);
  const [activeId, setActiveId] = useState(null);
  const [detail, setDetail] = useState(null);
  const [dashboard, setDashboard] = useState({ total_meetings: 0, total_decisions: 0, open_issues: 0, topics: [] });
  const [aiStatus, setAiStatus] = useState(null);
  const [view, setView] = useState('overview');
  const [query, setQuery] = useState('');
  const [foundMeeting, setFoundMeeting] = useState(null);
  const [findCode, setFindCode] = useState('');
  const [micActive, setMicActive] = useState(false);
  const [micStatus, setMicStatus] = useState('inactive'); // 'inactive' | 'listening' | 'recording' | 'error'
  const [micLevel, setMicLevel] = useState(0); // 0 to 100 for water level animation
  const [silenceCountdown, setSilenceCountdown] = useState(null); // null or 3, 2, 1
  const [chatDraft, setChatDraft] = useState('');
  const [meetingTab, setMeetingTab] = useState('conversation');

  // Meeting Lifecycle & Decisions Modals
  const [showEndMeetingModal, setShowEndMeetingModal] = useState(false);
  const [pendingKeyPoints, setPendingKeyPoints] = useState([]);
  const [closingBusy, setClosingBusy] = useState(false);
  const [showNewMeetingModal, setShowNewMeetingModal] = useState(false);
  const [newMeetingTitle, setNewMeetingTitle] = useState('');
  const [showHistoryModal, setShowHistoryModal] = useState(false);
  const [activeHistoryDecision, setActiveHistoryDecision] = useState(null);
  const [historyList, setHistoryList] = useState([]);
  const [historyBusy, setHistoryBusy] = useState(false);

  // Audio and speech recognition refs
  const recognitionRef = React.useRef(null);
  const mediaStreamRef = React.useRef(null);
  const audioContextRef = React.useRef(null);
  const analyserRef = React.useRef(null);
  const animFrameRef = React.useRef(null);
  const micActiveRef = React.useRef(false);
  const restartAttemptsRef = React.useRef(0);
  const restartTimerRef = React.useRef(null);

  // Speech draft & auto-submission refs
  const baseTextRef = React.useRef('');
  const finalizedSpeechRef = React.useRef('');
  const interimSpeechRef = React.useRef('');
  const silenceTimerRef = React.useRef(null);
  const countdownIntervalRef = React.useRef(null);
  const isSubmittingRef = React.useRef(false);
  const lastSubmittedRef = React.useRef('');
  const isUserEditingRef = React.useRef(false);
  const userEditingTimerRef = React.useRef(null);
  const latestDraftRef = React.useRef('');

  // Audio recording & backend transcription refs
  const pcmChunksRef = React.useRef([]);
  const scriptProcessorRef = React.useRef(null);
  const isTranscribingRef = React.useRef(false);
  const speechDetectedRef = React.useRef(false);
  const speechSilenceStartRef = React.useRef(0);

  useEffect(() => {
    latestDraftRef.current = chatDraft;
  }, [chatDraft]);
  const [notice, setNotice] = useState('');
  const [busy, setBusy] = useState(false);
  const [showCreate, setShowCreate] = useState(false);
  const [createForm, setCreateForm] = useState({ title: '', transcript: '' });
  const [mobileNav, setMobileNav] = useState(false);
  const [selectedEvidence, setSelectedEvidence] = useState(null);
  const [kpBusy, setKpBusy] = useState(false);
  const [kpDraftMode, setKpDraftMode] = useState(false);
  const [kpDraftList, setKpDraftList] = useState([]);

  async function api(path, options = {}) {
    const headers = { ...(options.body ? { 'Content-Type': 'application/json' } : {}), ...(token ? { Authorization: `Bearer ${token}` } : {}), ...(options.headers || {}) };
    const response = await fetch(`${API}${path}`, { ...options, headers });
    const data = response.status === 204 ? null : await response.json().catch(() => ({}));
    if (!response.ok) {
      const detailMsg = Array.isArray(data?.detail) ? data.detail.map(x => x.msg || 'Invalid input').join(' · ') : data?.detail;
      throw new Error(detailMsg || `Request failed (${response.status})`);
    }
    return data;
  }

  async function refreshAll(preferredId = activeId) {
    const [m, d] = await Promise.all([api('/meetings'), api('/dashboard')]);
    setMeetings(m); setDashboard(d);
    const chosen = m.find(x => x.id === preferredId) || m.find(x => x.member_status === 'approved') || null;
    setActiveId(chosen?.id ?? null);
    if (chosen?.member_status === 'approved') await loadDetail(chosen.id);
    else setDetail(null);
  }

  async function loadDetail(id) {
    try {
      const d = await api(`/meetings/${id}`);
      setDetail(d);
      setActiveId(id);
    } catch (e) {
      setDetail(null);
      setNotice(e.message);
    }
  }

  useEffect(() => {
    if (!token) { setUser(null); return; }
    api('/auth/me').then(async u => {
      setUser(u);
      await refreshAll(null);
      api('/ai/status').then(setAiStatus).catch(() => setAiStatus(null));
    }).catch(() => {
      localStorage.removeItem('mi_token');
      setToken('');
      setUser(null);
    });
  }, [token]);

  useEffect(() => {
    if (!notice) return;
    const t = setTimeout(() => setNotice(''), 3800);
    return () => clearTimeout(t);
  }, [notice]);

  // Polling for updates
  useEffect(() => {
    if (!token) return;
    const timer = setInterval(async () => {
      try {
        const [m, d] = await Promise.all([api('/meetings'), api('/dashboard')]);
        setMeetings(m); setDashboard(d);
        if (activeId) {
          try {
            const latest = await api(`/meetings/${activeId}`);
            setDetail(latest);
          } catch { /* access revoked or meeting deleted */ }
        }
        if (foundMeeting?.meeting_code && foundMeeting.member_status === 'pending') {
          const updated = await api('/meetings/find', { method: 'POST', body: JSON.stringify({ code: foundMeeting.meeting_code }) });
          setFoundMeeting(updated);
          if (updated.member_status === 'approved') {
            setNotice('Your join request was approved. You can now enter the workspace.');
            await refreshAll(updated.id);
          }
        }
      } catch { /* transient polling errors */ }
    }, 4000);
    return () => clearInterval(timer);
  }, [token, activeId, foundMeeting?.meeting_code, foundMeeting?.member_status]);

  async function submitAuth(e) {
    e.preventDefault(); setAuthBusy(true); setAuthError('');
    try {
      const endpoint = authMode === 'login' ? '/auth/login' : '/auth/register';
      const payload = authMode === 'login' ? { email: authForm.email, password: authForm.password } : authForm;
      const result = await api(endpoint, { method: 'POST', body: JSON.stringify(payload) });
      localStorage.setItem('mi_token', result.access_token);
      setToken(result.access_token);
      setUser(result.user);
      setAuthForm({ name: '', email: '', password: '' });
    } catch (e2) { setAuthError(e2.message); } finally { setAuthBusy(false); }
  }

  async function logout() {
    try { await api('/auth/logout', { method: 'POST' }); } catch {}
    localStorage.removeItem('mi_token');
    setToken('');
    setUser(null);
    setMeetings([]);
    setDetail(null);
  }

  async function createMeeting(e) {
    e.preventDefault(); setBusy(true);
    try {
      const m = await api('/meetings', { method: 'POST', body: JSON.stringify(createForm) });
      setCreateForm({ title: '', transcript: '' });
      setShowCreate(false);
      await refreshAll(m.id);
      setView('meeting');
      setNotice(`Project created. Share code ${m.meeting_code} with teammates.`);
    } catch (e2) { setNotice(e2.message); } finally { setBusy(false); }
  }

  function resetMeetingTransientState() {
    setChatDraft('');
    baseTextRef.current = '';
    finalizedSpeechRef.current = '';
    interimSpeechRef.current = '';
    latestDraftRef.current = '';
    lastSubmittedRef.current = '';
    setMicLevel(0);
    cancelSilenceTimer();
    setKpDraftMode(false);
    setKpDraftList([]);
  }

  async function submitNewProjectMeeting(e) {
    if (e) e.preventDefault();
    if (!newMeetingTitle.trim() || !detail?.project_id) return;
    if (micActive) {
      await stopMicrophone();
    }
    setBusy(true);
    try {
      const m = await api(`/projects/${detail.project_id}/meetings`, {
        method: 'POST',
        body: JSON.stringify({ title: newMeetingTitle.trim() }),
      });
      setShowNewMeetingModal(false);
      setNewMeetingTitle('');
      resetMeetingTransientState();
      await refreshAll(m.id);
      setNotice(`New meeting "${m.title}" started. Transcripts & Key Points start fresh while Decisions Taken are preserved.`);
    } catch (err) {
      setNotice(err.message || 'Failed to start new meeting.');
    } finally {
      setBusy(false);
    }
  }

  async function handleEndMeetingClick() {
    if (!activeId) return;
    if (micActive) {
      await stopMicrophone();
    }
    setClosingBusy(true);
    try {
      const check = await api(`/meetings/${activeId}/check-pending-decisions`, { method: 'POST' });
      if (check.has_pending && check.pending_key_points && check.pending_key_points.length > 0) {
        setPendingKeyPoints(check.pending_key_points);
        setShowEndMeetingModal(true);
      } else {
        // No pending key points to update — end the meeting normally
        const res = await api(`/meetings/${activeId}/close`, {
          method: 'POST',
          body: JSON.stringify({ update_decisions: false }),
        });
        resetMeetingTransientState();
        await loadDetail(activeId);
        await refreshAll(activeId);
        setNotice(res.message || 'Meeting closed successfully. Transcript and Key Points cleared.');
      }
    } catch (err) {
      setNotice(err.message || 'Failed to check pending decisions.');
    } finally {
      setClosingBusy(false);
    }
  }

  async function confirmCloseMeeting(updateDecisions) {
    if (!activeId) return;
    if (micActive) {
      await stopMicrophone();
    }
    setClosingBusy(true);
    try {
      const res = await api(`/meetings/${activeId}/close`, {
        method: 'POST',
        body: JSON.stringify({ update_decisions: updateDecisions }),
      });
      setShowEndMeetingModal(false);
      setPendingKeyPoints([]);
      resetMeetingTransientState();
      await loadDetail(activeId);
      await refreshAll(activeId);
      if (updateDecisions) {
        setNotice(res.message || 'Project decisions updated and meeting closed successfully.');
      } else {
        setNotice('Meeting closed without updating decisions. Transcript and Key Points cleared.');
      }
    } catch (err) {
      setNotice(err.message || 'Failed to close meeting.');
    } finally {
      setClosingBusy(false);
    }
  }

  async function revokeMember(userId, name) {
    if (!detail?.project_id) return;
    const confirmed = window.confirm(`Revoke all access for ${name}? They will immediately lose access to all project meetings, historical transcripts, decisions, and dashboards.`);
    if (!confirmed) return;
    setBusy(true);
    try {
      await api(`/projects/${detail.project_id}/members/${userId}/revoke`, { method: 'POST' });
      await loadDetail(activeId);
      await refreshAll(activeId);
      setNotice(`Access revoked for ${name}.`);
    } catch (err) {
      setNotice(err.message || 'Failed to revoke member access.');
    } finally {
      setBusy(false);
    }
  }

  async function restoreMember(userId, name) {
    if (!detail?.project_id) return;
    setBusy(true);
    try {
      await api(`/projects/${detail.project_id}/members/${userId}/restore`, { method: 'POST' });
      await loadDetail(activeId);
      await refreshAll(activeId);
      setNotice(`Access restored for ${name}.`);
    } catch (err) {
      setNotice(err.message || 'Failed to restore member access.');
    } finally {
      setBusy(false);
    }
  }

  async function openDecisionHistory(d) {
    setActiveHistoryDecision(d);
    setShowHistoryModal(true);
    setHistoryBusy(true);
    try {
      const list = await api(`/decisions/${d.id}/history`);
      setHistoryList(list || []);
    } catch (err) {
      setNotice(err.message || 'Failed to load decision history.');
    } finally {
      setHistoryBusy(false);
    }
  }

  async function requestJoin(meeting) {
    const code = String(meeting?.meeting_code || findCode || '').trim().toUpperCase();
    if (!code) { setNotice('Enter a meeting code first.'); return; }
    try {
      const r = await api('/meetings/join-request', {
        method: 'POST',
        body: JSON.stringify({ code })
      });
      setNotice(r.message);
    } catch (e) { setNotice(e.message); }
  }

  async function decideRequest(uid, action) {
    if (!activeId) return;
    try {
      await api(`/meetings/${activeId}/join-requests/${uid}/${action}`, { method: 'POST' });
      await loadDetail(activeId);
      await refreshAll(activeId);
      setNotice(action === 'approve' ? 'Member approved and given access to project memory.' : 'Join request rejected.');
    } catch (e) { setNotice(e.message); }
  }

  function handleDraftChange(e) {
    const val = e.target.value;
    setChatDraft(val);
    isUserEditingRef.current = true;
    cancelSilenceTimer();

    baseTextRef.current = val;
    finalizedSpeechRef.current = '';
    interimSpeechRef.current = '';

    if (userEditingTimerRef.current) clearTimeout(userEditingTimerRef.current);
    userEditingTimerRef.current = setTimeout(() => {
      isUserEditingRef.current = false;
    }, 2000);
  }

  async function sendMeetingMessage(e) {
    if (e) e.preventDefault();
    if (detail?.status === 'closed') {
      setNotice('This meeting is closed. No new messages can be added.');
      return;
    }
    cancelSilenceTimer();

    const message = (latestDraftRef.current || chatDraft).trim();
    if (!message || !activeId) return;
    if (isSubmittingRef.current || busy) return;

    isSubmittingRef.current = true;
    setBusy(true);

    try {
      const result = await api(`/meetings/${activeId}/contributions`, {
        method: 'POST',
        body: JSON.stringify({ text: message }),
      });
      lastSubmittedRef.current = message;
      setChatDraft('');
      baseTextRef.current = '';
      finalizedSpeechRef.current = '';
      interimSpeechRef.current = '';
      cancelSilenceTimer();

      await loadDetail(activeId);
      await refreshAll(activeId);
      if (result.key_points_status === 'insufficient_conversation') {
        setNotice('Message sent. Key Points will appear as the conversation develops.');
      } else if (result.key_points_created > 0) {
        setNotice(`Message sent. AI updated ${result.key_points_created} key point(s) from the full transcript.`);
      } else {
        setNotice('Message added to transcript.');
      }
    } catch (err) {
      setNotice(err.message || 'Failed to send message.');
    } finally {
      setBusy(false);
      isSubmittingRef.current = false;
    }
  }

  async function refreshSummary() {
    if (!activeId) return;
    if (detail?.status === 'closed') {
      setNotice('This meeting is closed. Summary cannot be modified.');
      return;
    }
    setKpBusy(true);
    try {
      const result = await api(`/meetings/${activeId}/refresh-summary`, { method: 'POST' });
      await loadDetail(activeId);
      await refreshAll(activeId);
      setNotice(result.message || `Summary refreshed: ${result.key_points_created || 0} key point(s).`);
    } catch (err) {
      setNotice(`Summary generation error: ${err.message}`);
    } finally {
      setKpBusy(false);
    }
  }

  function startKpEdit() {
    if (!detail) return;
    if (detail.status === 'closed') {
      setNotice('Closed meeting key points are read-only.');
      return;
    }
    const current = (detail.key_points || []).map(kp => ({
      speaker: kp.speaker || user?.name || 'Speaker',
      point_text: kp.point_text || '',
      timestamp: kp.timestamp || '',
      evidence_quote: kp.evidence_quote || '',
    }));
    setKpDraftList(current.length ? current : [{
      speaker: user?.name || 'Speaker',
      point_text: '',
      timestamp: new Date().toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', second: '2-digit' }),
      evidence_quote: '',
    }]);
    setKpDraftMode(true);
  }

  function cancelKpEdit() {
    setKpDraftMode(false);
    setKpDraftList([]);
  }

  function addKpDraftItem() {
    const stamp = new Date().toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', second: '2-digit' });
    setKpDraftList(prev => [...prev, {
      speaker: user?.name || 'Speaker',
      point_text: '',
      timestamp: stamp,
      evidence_quote: '',
    }]);
  }

  function updateKpDraftItem(index, field, value) {
    setKpDraftList(prev => {
      const copy = [...prev];
      copy[index] = { ...copy[index], [field]: value };
      return copy;
    });
  }

  function removeKpDraftItem(index) {
    setKpDraftList(prev => prev.filter((_, i) => i !== index));
  }

  async function saveKpDraft() {
    if (!activeId) return;
    const cleaned = kpDraftList
      .map(p => ({
        ...p,
        point_text: (p.point_text || '').trim(),
        speaker: (p.speaker || '').trim() || user?.name || 'Speaker',
        timestamp: (p.timestamp || '').trim() || null,
        evidence_quote: (p.evidence_quote || '').trim() || null,
      }))
      .filter(p => p.point_text.length > 0);

    setKpBusy(true);
    try {
      const res = await api(`/meetings/${activeId}/key-points`, {
        method: 'PUT',
        body: JSON.stringify({ key_points: cleaned }),
      });
      await loadDetail(activeId);
      await refreshAll(activeId);
      setKpDraftMode(false);
      setNotice(res.message || 'Key Points draft saved successfully.');
    } catch (err) {
      setNotice(`Save draft failed: ${err.message}`);
    } finally {
      setKpBusy(false);
    }
  }

  async function updateAndPublishKp(overrideList = null) {
    if (!activeId) return;
    if (detail?.status === 'closed') {
      setNotice('Meeting is closed. Decisions cannot be updated from closed meetings.');
      return;
    }
    setKpBusy(true);
    try {
      let bodyData = null;
      if (overrideList || kpDraftMode) {
        const source = overrideList || kpDraftList;
        const cleaned = source
          .map(p => ({
            ...p,
            point_text: (p.point_text || '').trim(),
            speaker: (p.speaker || '').trim() || user?.name || 'Speaker',
            timestamp: (p.timestamp || '').trim() || null,
            evidence_quote: (p.evidence_quote || '').trim() || null,
          }))
          .filter(p => p.point_text.length > 0);
        bodyData = { key_points: cleaned };
      }
      const res = await api(`/meetings/${activeId}/publish-key-points`, {
        method: 'POST',
        body: bodyData ? JSON.stringify(bodyData) : undefined,
      });
      await loadDetail(activeId);
      await refreshAll(activeId);
      setKpDraftMode(false);
      setNotice(res.message || 'Key Points published and synced to Decisions Taken.');
    } catch (err) {
      setNotice(`Publish failed: ${err.message}`);
    } finally {
      setKpBusy(false);
    }
  }

  async function deleteMeeting(meetingId, meetingTitle) {
    const confirmed = window.confirm(`Delete meeting "${meetingTitle}" permanently? Its transcript and key points will also be deleted.`);
    if (!confirmed) return;
    setBusy(true);
    try {
      await api(`/meetings/${meetingId}`, { method: 'DELETE' });
      if (foundMeeting?.id === meetingId) setFoundMeeting(null);
      if (activeId === meetingId) {
        setDetail(null);
        setActiveId(null);
        setView('overview');
      }
      await refreshAll(activeId === meetingId ? null : activeId);
      setNotice('Meeting deleted successfully.');
    } catch (e) {
      setNotice(e.message || 'Could not delete this meeting.');
    } finally {
      setBusy(false);
    }
  }

  async function findMeeting(e) {
    e.preventDefault(); setBusy(true); setFoundMeeting(null);
    try {
      const result = await api('/meetings/find', { method: 'POST', body: JSON.stringify({ code: findCode.trim().toUpperCase() }) });
      setFoundMeeting(result);
      setNotice('Meeting code found. Request access from its head.');
    } catch (e2) { setNotice(e2.message); } finally { setBusy(false); }
  }

  async function requestFoundMeeting() {
    if (!foundMeeting) return;
    await requestJoin(foundMeeting);
    try {
      const refreshed = await api('/meetings/find', { method: 'POST', body: JSON.stringify({ code: foundMeeting.meeting_code || findCode.trim().toUpperCase() }) });
      setFoundMeeting(refreshed);
    } catch {}
  }

  function encodeWavBlob(chunks, sampleRate = 16000) {
    let totalLength = 0;
    for (let i = 0; i < chunks.length; i++) {
      totalLength += chunks[i].length;
    }
    const buffer = new ArrayBuffer(44 + totalLength * 2);
    const view = new DataView(buffer);

    function writeString(offset, string) {
      for (let i = 0; i < string.length; i++) {
        view.setUint8(offset + i, string.charCodeAt(i));
      }
    }

    writeString(0, 'RIFF');
    view.setUint32(4, 36 + totalLength * 2, true);
    writeString(8, 'WAVE');
    writeString(12, 'fmt ');
    view.setUint32(16, 16, true);
    view.setUint16(20, 1, true);
    view.setUint16(22, 1, true);
    view.setUint32(24, sampleRate, true);
    view.setUint32(28, sampleRate * 2, true);
    view.setUint16(32, 2, true);
    view.setUint16(34, 16, true);
    writeString(36, 'data');
    view.setUint32(40, totalLength * 2, true);

    let offset = 44;
    for (let i = 0; i < chunks.length; i++) {
      const chunk = chunks[i];
      for (let j = 0; j < chunk.length; j++, offset += 2) {
        const s = Math.max(-1, Math.min(1, chunk[j]));
        view.setInt16(offset, s < 0 ? s * 0x8000 : s * 0x7FFF, true);
      }
    }

    return new Blob([buffer], { type: 'audio/wav' });
  }

  async function transcribeRecordedAudio(isFlush = false) {
    if (!activeId || isTranscribingRef.current || detail?.status === 'closed') return;
    const chunks = pcmChunksRef.current;
    if (!chunks || chunks.length < 5) return;

    isTranscribingRef.current = true;
    pcmChunksRef.current = [];

    try {
      const sampleRate = audioContextRef.current ? audioContextRef.current.sampleRate : 16000;
      const wavBlob = encodeWavBlob(chunks, sampleRate);
      if (wavBlob.size < 3000) {
        isTranscribingRef.current = false;
        return;
      }

      const formData = new FormData();
      formData.append('file', wavBlob, 'audio.wav');

      const res = await fetch(`${API}/meetings/${activeId}/transcribe`, {
        method: 'POST',
        headers: token ? { Authorization: `Bearer ${token}` } : {},
        body: formData,
      });

      if (res.ok) {
        const data = await res.json();
        const recognized = (data?.text || '').trim();
        if (recognized) {
          setChatDraft(prev => {
            const cleanPrev = prev.trim();
            if (!cleanPrev) return recognized;
            const lowerPrev = cleanPrev.toLowerCase();
            const lowerRec = recognized.toLowerCase();
            if (lowerPrev.endsWith(lowerRec) || lowerPrev.includes(lowerRec)) {
              return prev;
            }
            return `${cleanPrev} ${recognized}`;
          });

          finalizedSpeechRef.current = (
            finalizedSpeechRef.current ? `${finalizedSpeechRef.current} ${recognized}` : recognized
          ).trim();

          if (!isUserEditingRef.current) {
            cancelSilenceTimer();
            startSilenceTimer();
          }
        }
      }
    } catch (err) {
      console.warn('[STT] Backend transcription error:', err);
    } finally {
      isTranscribingRef.current = false;
    }
  }

  async function startAudioLevelMonitoring(stream) {
    try {
      const AudioCtx = window.AudioContext || window.webkitAudioContext;
      if (!AudioCtx) return;

      const audioCtx = new AudioCtx();
      if (audioCtx.state === 'suspended') {
        await audioCtx.resume();
      }

      const source = audioCtx.createMediaStreamSource(stream);
      const analyser = audioCtx.createAnalyser();
      analyser.fftSize = 256;
      analyser.smoothingTimeConstant = 0.35;
      source.connect(analyser);

      try {
        const scriptNode = audioCtx.createScriptProcessor(4096, 1, 1);
        scriptProcessorRef.current = scriptNode;
        pcmChunksRef.current = [];

        scriptNode.onaudioprocess = (e) => {
          if (!micActiveRef.current) return;
          const input = e.inputBuffer.getChannelData(0);
          pcmChunksRef.current.push(new Float32Array(input));
          if (pcmChunksRef.current.length > 300) {
            pcmChunksRef.current.shift();
          }
        };

        source.connect(scriptNode);
        const zeroGain = audioCtx.createGain();
        zeroGain.gain.value = 0;
        scriptNode.connect(zeroGain);
        zeroGain.connect(audioCtx.destination);
      } catch (procErr) {
        console.warn('[STT] ScriptProcessor initialization skipped:', procErr);
      }

      audioContextRef.current = audioCtx;
      analyserRef.current = analyser;

      const dataArray = new Uint8Array(analyser.fftSize);
      let smoothedVolume = 0;

      const checkVolume = () => {
        if (!analyserRef.current) return;
        analyserRef.current.getByteTimeDomainData(dataArray);

        let sum = 0;
        for (let i = 0; i < dataArray.length; i++) {
          const val = (dataArray[i] - 128) / 128;
          sum += val * val;
        }
        const rms = Math.sqrt(sum / dataArray.length);
        const target = Math.min(100, Math.max(0, Math.round(rms * 280)));

        smoothedVolume = smoothedVolume * 0.72 + target * 0.28;
        const level = Math.round(smoothedVolume);

        setMicLevel(level);

        if (level > 7) {
          setMicStatus('recording');
          speechDetectedRef.current = true;
          speechSilenceStartRef.current = 0;
        } else {
          setMicStatus(prev => (prev === 'recording' || prev === 'listening' ? 'listening' : prev));
          if (speechDetectedRef.current) {
            if (speechSilenceStartRef.current === 0) {
              speechSilenceStartRef.current = Date.now();
            } else if (Date.now() - speechSilenceStartRef.current > 1200) {
              speechDetectedRef.current = false;
              speechSilenceStartRef.current = 0;
              transcribeRecordedAudio();
            }
          }
        }

        animFrameRef.current = requestAnimationFrame(checkVolume);
      };

      checkVolume();
    } catch (err) {
      console.warn('Audio level monitoring initialization error:', err);
    }
  }

  function cleanupAudioResources() {
    if (animFrameRef.current) {
      cancelAnimationFrame(animFrameRef.current);
      animFrameRef.current = null;
    }
    if (scriptProcessorRef.current) {
      try { scriptProcessorRef.current.disconnect(); } catch {}
      scriptProcessorRef.current = null;
    }
    if (analyserRef.current) {
      try { analyserRef.current.disconnect(); } catch {}
      analyserRef.current = null;
    }
    if (audioContextRef.current) {
      try {
        if (audioContextRef.current.state !== 'closed') {
          audioContextRef.current.close();
        }
      } catch {}
      audioContextRef.current = null;
    }
    if (mediaStreamRef.current) {
      try {
        mediaStreamRef.current.getTracks().forEach(t => t.stop());
      } catch {}
      mediaStreamRef.current = null;
    }
    pcmChunksRef.current = [];
    speechDetectedRef.current = false;
    speechSilenceStartRef.current = 0;
    setMicLevel(0);
  }

  function cancelSilenceTimer() {
    if (silenceTimerRef.current) {
      clearTimeout(silenceTimerRef.current);
      silenceTimerRef.current = null;
    }
    if (countdownIntervalRef.current) {
      clearInterval(countdownIntervalRef.current);
      countdownIntervalRef.current = null;
    }
    setSilenceCountdown(null);
  }

  function startSilenceTimer() {
    cancelSilenceTimer();

    const currentDraft = (latestDraftRef.current || '').trim();
    if (!currentDraft || currentDraft === lastSubmittedRef.current) {
      return;
    }
    if (!finalizedSpeechRef.current.trim()) {
      return;
    }

    let remaining = 3;
    setSilenceCountdown(3);

    countdownIntervalRef.current = setInterval(() => {
      remaining -= 1;
      if (remaining > 0) {
        setSilenceCountdown(remaining);
      } else {
        if (countdownIntervalRef.current) {
          clearInterval(countdownIntervalRef.current);
          countdownIntervalRef.current = null;
        }
      }
    }, 1000);

    silenceTimerRef.current = setTimeout(async () => {
      cancelSilenceTimer();
      if (isUserEditingRef.current) return;
      await performAutoSubmission();
    }, 3000);
  }

  async function performAutoSubmission() {
    const textToSend = (latestDraftRef.current || '').trim();
    if (!textToSend || !activeId) return;
    if (textToSend === lastSubmittedRef.current) return;
    if (isSubmittingRef.current || busy || detail?.status === 'closed') return;

    if (interimSpeechRef.current.trim() && !finalizedSpeechRef.current.trim()) {
      return;
    }

    isSubmittingRef.current = true;
    setBusy(true);

    try {
      const result = await api(`/meetings/${activeId}/contributions`, {
        method: 'POST',
        body: JSON.stringify({ text: textToSend }),
      });
      lastSubmittedRef.current = textToSend;

      setChatDraft('');
      baseTextRef.current = '';
      finalizedSpeechRef.current = '';
      interimSpeechRef.current = '';
      cancelSilenceTimer();

      await loadDetail(activeId);
      await refreshAll(activeId);

      if (result.key_points_status === 'insufficient_conversation') {
        setNotice('Speech sent. Key Points will appear as the conversation develops.');
      } else if (result.key_points_created > 0) {
        setNotice(`Speech sent. AI updated ${result.key_points_created} key point(s) from the full transcript.`);
      } else {
        setNotice('Speech contribution added to meeting transcript.');
      }
    } catch (err) {
      setNotice(`Auto-send error: ${err.message}. Draft preserved.`);
    } finally {
      setBusy(false);
      isSubmittingRef.current = false;
    }
  }

  async function stopMicrophone() {
    micActiveRef.current = false;
    setMicActive(false);
    setMicStatus('inactive');

    if (restartTimerRef.current) {
      clearTimeout(restartTimerRef.current);
      restartTimerRef.current = null;
    }

    if (recognitionRef.current) {
      try {
        recognitionRef.current.onresult = null;
        recognitionRef.current.onerror = null;
        recognitionRef.current.onend = null;
        recognitionRef.current.stop();
      } catch {}
      recognitionRef.current = null;
    }

    await transcribeRecordedAudio(true);
    cleanupAudioResources();
    cancelSilenceTimer();

    const pendingText = (latestDraftRef.current || '').trim();
    if (pendingText && pendingText !== lastSubmittedRef.current && finalizedSpeechRef.current.trim() && detail?.status !== 'closed') {
      await performAutoSubmission();
    }
  }

  async function startMicrophone() {
    if (!detail || !activeId) return;
    if (detail.status === 'closed') {
      setNotice('This meeting is closed. Microphone recording cannot be started.');
      return;
    }

    await stopMicrophone();

    const isMobile = /Android|webOS|iPhone|iPad|iPod|BlackBerry|IEMobile|Opera Mini/i.test(navigator.userAgent);
    const isLocalhost = window.location.hostname === 'localhost' || window.location.hostname === '127.0.0.1';

    if (!window.isSecureContext && !isLocalhost) {
      const currentHost = window.location.hostname || 'ancient-fox.lancert.dev';
      setNotice(
        `Microphone blocked: Insecure HTTP context. Mobile and modern browsers strictly require HTTPS to access the microphone. ` +
        `Please open the HTTPS URL instead: https://${currentHost}:5173/`
      );
      setMicStatus('error');
      return;
    }

    if (!navigator?.mediaDevices?.getUserMedia) {
      setNotice('Microphone unavailable: navigator.mediaDevices.getUserMedia is not supported on this origin.');
      setMicStatus('error');
      return;
    }

    let preExistingPermission = null;
    if (navigator.permissions && navigator.permissions.query) {
      try {
        const queryStatus = await navigator.permissions.query({ name: 'microphone' });
        preExistingPermission = queryStatus?.state;
      } catch {}
    }

    let stream;
    try {
      stream = await navigator.mediaDevices.getUserMedia({
        audio: {
          echoCancellation: true,
          noiseSuppression: true,
          autoGainControl: true,
        },
      });
    } catch (err) {
      const errName = err.name || '';
      if (errName === 'NotAllowedError' || errName === 'PermissionDeniedError') {
        if (!window.isSecureContext && !isLocalhost) {
          setNotice('Microphone blocked (Insecure Context): Access via HTTPS is required.');
        } else if (preExistingPermission === 'denied') {
          setNotice('Microphone permission is blocked in browser settings. Please allow microphone access in your browser settings.');
        } else {
          setNotice('Microphone permission was denied. Please click "Start recording" again and tap "Allow".');
        }
      } else if (errName === 'NotFoundError' || errName === 'DevicesNotFoundError') {
        setNotice('Microphone not found: No audio input device detected.');
      } else if (errName === 'NotReadableError' || errName === 'TrackStartError') {
        setNotice('Microphone not readable: Audio hardware is in use by another app.');
      } else {
        setNotice(`Microphone error (${errName || 'Error'}): ${err.message || 'Could not access audio device.'}`);
      }
      setMicStatus('error');
      cleanupAudioResources();
      return;
    }

    mediaStreamRef.current = stream;
    await startAudioLevelMonitoring(stream);

    setMicActive(true);
    micActiveRef.current = true;
    setMicStatus('listening');

    baseTextRef.current = latestDraftRef.current ? latestDraftRef.current.trim() : '';
    finalizedSpeechRef.current = '';
    interimSpeechRef.current = '';
    restartAttemptsRef.current = 0;

    const SpeechRecognition = window.SpeechRecognition || window.webkitSpeechRecognition;
    if (!SpeechRecognition) {
      setNotice('Microphone recording active. Speak into your microphone and recognized text will appear in your message box.');
      return;
    }

    try {
      const recognition = new SpeechRecognition();
      recognition.lang = navigator.language || 'en-US';
      recognition.continuous = !isMobile;
      recognition.interimResults = true;
      recognition.maxAlternatives = 1;

      recognition.onresult = event => {
        let interim = '';
        let finalizedFromEvent = '';

        for (let i = 0; i < event.results.length; i++) {
          const res = event.results[i];
          const textVal = res[0]?.transcript || '';
          if (res.isFinal) {
            finalizedFromEvent += textVal;
          } else {
            interim += textVal;
          }
        }

        const cleanNew = finalizedFromEvent.trim();
        if (cleanNew) {
          finalizedSpeechRef.current = (
            finalizedSpeechRef.current ? `${finalizedSpeechRef.current} ${cleanNew}` : cleanNew
          ).trim();
          interimSpeechRef.current = '';
        } else {
          interimSpeechRef.current = interim.trim();
        }

        const base = baseTextRef.current.trim();
        const final = finalizedSpeechRef.current.trim();
        const currentInterim = interimSpeechRef.current.trim();

        let combined = base;
        if (final) combined = combined ? `${combined} ${final}` : final;
        if (currentInterim) combined = combined ? `${combined} ${currentInterim}` : currentInterim;

        setChatDraft(combined);
        setMicStatus('recording');
        cancelSilenceTimer();

        if (finalizedSpeechRef.current.trim() && !isUserEditingRef.current) {
          startSilenceTimer();
        }
      };

      recognition.onerror = event => {
        if (event.error === 'aborted') return;
        if (event.error === 'no-speech') {
          setMicStatus('listening');
          return;
        }
        if (event.error === 'not-allowed') {
          setNotice('Microphone issue: not-allowed. Please grant microphone permission in your browser address bar.');
          setMicStatus('error');
          stopMicrophone();
        }
      };

      recognition.onend = () => {
        if (micActiveRef.current) {
          restartAttemptsRef.current += 1;
          const maxRestarts = isMobile ? 100 : 8;
          if (restartAttemptsRef.current <= maxRestarts) {
            const delay = isMobile ? 150 : 350;
            restartTimerRef.current = setTimeout(() => {
              if (micActiveRef.current && recognitionRef.current) {
                try {
                  recognitionRef.current.start();
                } catch (e) {}
              }
            }, delay);
          }
        }
      };

      recognitionRef.current = recognition;
      recognition.start();
      setNotice('Microphone recording active. Speak into your microphone and recognized text will appear in your message box.');
    } catch (err) {
      setNotice('Microphone recording active. Audio is being monitored and transcribed.');
    }
  }

  function toggleMicrophone() {
    if (detail?.status === 'closed') {
      setNotice('Meeting is closed. Microphone cannot be used.');
      return;
    }
    if (micActive) {
      stopMicrophone();
    } else {
      startMicrophone();
    }
  }

  const activeMeeting = meetings.find(m => m.id === activeId);
  const myMeetings = meetings.filter(m => m.member_status === 'approved');
  const discover = [];
  const isHead = detail?.role === 'head';
  const navItems = [
    { id: 'overview', label: 'Overview', icon: LayoutDashboard },
    { id: 'meeting', label: 'Meeting workspace', icon: FolderKanban },
    { id: 'explore', label: 'Find a meeting', icon: Search }
  ];

  if (!user) return <AuthScreen mode={authMode} setMode={setAuthMode} form={authForm} setForm={setAuthForm} onSubmit={submitAuth} busy={authBusy} error={authError} />;

  return <div className="app-shell">
    <aside className={cx('sidebar', mobileNav && 'sidebar-open')}>
      <div className="brand">
        <div className="brand-mark"><GitBranch size={21}/></div>
        <div><strong>threadline<span>.</span></strong><small>MEETING INTELLIGENCE</small></div>
        <button className="icon-btn mobile-close" onClick={() => setMobileNav(false)}><X size={18}/></button>
      </div>
      <div className="workspace-switch">
        <div className="workspace-avatar">{initials(user.name)}</div>
        <div className="workspace-copy"><strong>{user.name}</strong><small>Personal workspace</small></div>
        <ChevronRight size={15}/>
      </div>
      <div className="side-label">WORKSPACE</div>
      <nav className="side-nav">
        {navItems.map(n => (
          <button key={n.id} className={cx('nav-item', view === n.id && 'selected')} onClick={() => { setView(n.id); setMobileNav(false); }}>
            <n.icon size={17}/>
            <span>{n.label}</span>
            {n.id === 'explore' && <span className="nav-count">{discover.length}</span>}
          </button>
        ))}
      </nav>
      <div className="side-label meetings-label">
        YOUR MEETINGS
        <button className="tiny-add" onClick={() => setShowCreate(true)} title="Create meeting"><Plus size={14}/></button>
      </div>
      <div className="meeting-shortcuts">
        {myMeetings.map(m => {
          const isProjectActive = (activeId === m.id) || (detail?.project_id && m.project_id && detail.project_id === m.project_id);
          return (
            <button
              key={m.id}
              className={cx('meeting-shortcut', isProjectActive && view === 'meeting' && 'shortcut-active')}
              onClick={() => { loadDetail(m.id); setView('meeting'); setMobileNav(false); }}
              title={m.project_title || m.title}
            >
              <span className={cx('project-dot', m.status === 'closed' ? 'dot-closed' : 'dot-active')}/>
              <span className="shortcut-name">{m.project_title || m.title}</span>
              {m.session_count > 1 && (
                <span className="shortcut-session-pill">S{m.session_number} ({m.session_count})</span>
              )}
              {m.status === 'closed' && <span className="shortcut-status-closed">Closed</span>}
            </button>
          );
        })}
        {!myMeetings.length && <p className="side-empty">Your approved meetings will appear here.</p>}
      </div>
      <div className="sidebar-bottom">
        <div className="security-note">
          <ShieldCheck size={17}/>
          <div><strong>Private by design</strong><small>Host approval controls project access.</small></div>
        </div>
        <button className="profile-row" onClick={logout}>
          <div className="avatar">{initials(user.name)}</div>
          <div className="profile-info"><strong>{user.name}</strong><small>{user.email}</small></div>
          <LogOut size={16}/>
        </button>
      </div>
    </aside>
    {mobileNav && <div className="mobile-scrim" onClick={() => setMobileNav(false)}/>}
    <main className="main-area">
      <header className="topbar">
        <button className="icon-btn menu-trigger" onClick={() => setMobileNav(true)}><Menu size={19}/></button>
        <div className="breadcrumbs">
          <span>Workspace</span>
          <ChevronRight size={14}/>
          <strong>{view === 'overview' ? 'Overview' : view === 'explore' ? 'Find a meeting' : detail?.title || 'Meeting workspace'}</strong>
        </div>
        <div className="topbar-right">
          <span className="live-pill"><span/> SYSTEM ONLINE</span>
          <button className="icon-btn" onClick={() => setNotice('Your notifications will appear here as meeting requests arrive.')}><Bell size={17}/></button>
          <div className="top-avatar">{initials(user.name)}</div>
        </div>
      </header>

      {view === 'overview' && <section className="page fade-up">
        <div className="hero-row">
          <div>
            <div className="eyebrow"><Sparkles size={14}/> YOUR DECISIONS, CONNECTED</div>
            <h1>Good to see you, {user.name.split(' ')[0]}<span className="wave">✳</span></h1>
            <p className="page-subtitle">Keep every conversation connected to the project decisions it creates.</p>
          </div>
          <button className="btn btn-primary btn-glow" onClick={() => setShowCreate(true)}><Plus size={17}/> Create a meeting space <ArrowRight size={16}/></button>
        </div>
        <div className="stat-grid">
          <Stat icon={FolderKanban} label="Meetings you can access" value={dashboard.total_meetings} note="Across your workspace" tone="purple"/>
          <Stat icon={GitBranch} label="Tracked decisions" value={dashboard.total_decisions} note="Persist across meetings" tone="blue"/>
          <Stat icon={Activity} label="Open issues" value={dashboard.open_issues} note="Need follow-up" tone="orange"/>
          <Stat icon={Users} label="Join requests" value={meetings.filter(m => m.member_status === 'pending').length} note="Waiting for approval" tone="green"/>
        </div>
        <div className="section-heading">
          <div><h2>Recent meeting spaces</h2><p>Projects and meetings you created or have been approved to join.</p></div>
          <button className="text-btn" onClick={() => setView('explore')}>Find by meeting code <ArrowRight size={15}/></button>
        </div>
        {myMeetings.length ? (
          <div className="meeting-grid">
            {myMeetings.map((m, i) => (
              <MeetingCard
                key={m.id}
                meeting={m}
                index={i}
                currentUserName={user.name}
                onOpen={() => { loadDetail(m.id); setView('meeting'); }}
                onDelete={() => deleteMeeting(m.id, m.title)}
              />
            ))}
          </div>
        ) : (
          <EmptyState
            icon={FolderKanban}
            title="Your workspace starts here"
            text="Create a meeting space and invite teammates. Decisions persist across all meetings in your project."
            action="Create your first meeting"
            onAction={() => setShowCreate(true)}
          />
        )}
      </section>}

      {view === 'explore' && <section className="page fade-up">
        <div className="page-title-row">
          <div>
            <div className="eyebrow"><LockKeyhole size={14}/> PRIVATE TEAM ACCESS</div>
            <h1>Find a meeting</h1>
            <p className="page-subtitle">Meetings are private. Ask the meeting head for its unique code, then request access.</p>
          </div>
        </div>
        <form className="search-bar" onSubmit={findMeeting}>
          <Search size={18}/>
          <input value={findCode} onChange={e => setFindCode(e.target.value.toUpperCase())} placeholder="Enter code, e.g. MTG-A7K9Q2" autoComplete="off"/>
          <button className="btn btn-primary" disabled={busy || !findCode.trim()}>{busy ? 'Searching…' : 'Find meeting'}</button>
        </form>
        {foundMeeting && (
          <div className="meeting-grid explore-grid">
            <MeetingCard
              meeting={foundMeeting}
              index={0}
              currentUserName={user.name}
              onOpen={() => { if (foundMeeting.member_status === 'approved') { loadDetail(foundMeeting.id); setView('meeting'); } }}
              onRequest={requestFoundMeeting}
              onDelete={() => deleteMeeting(foundMeeting.id, foundMeeting.title)}
            />
          </div>
        )}
        <div className="surface-card access-card">
          <div className="access-icon"><ShieldCheck size={18}/></div>
          <div>
            <strong>Private team membership</strong>
            <p>Only people with the meeting code can request access. Approved members can review project decisions, historical summaries, and transcripts.</p>
          </div>
        </div>
      </section>}

      {view === 'meeting' && <section className="page fade-up">
        {!detail ? (
          <EmptyState
            icon={FolderKanban}
            title="Choose a meeting space"
            text="Open one of your approved meetings from the sidebar, or find a meeting to request access."
            action="Find by meeting code"
            onAction={() => setView('explore')}
          />
        ) : (
          <>
            <div className="meeting-hero">
              <div className="meeting-hero-main">
                <div className="eyebrow">
                  {detail.status === 'active' ? (
                    <span className="status-pill status-active"><span className="pulse-dot"/> ACTIVE</span>
                  ) : (
                    <span className="status-pill status-closed"><LockKeyhole size={11}/> CLOSED (READ-ONLY)</span>
                  )}
                  <span className="id-tag">{detail.meeting_code || `MTG-${String(detail.id).padStart(4,'0')}`}</span>
                </div>
                <h1>{detail.project_title || detail.title}</h1>
                <p className="page-subtitle">
                  <strong>Meeting {detail.session_number || 1}: {detail.title}</strong> · {detail.status === 'active' ? 'Active session' : 'Closed session'} · Created {dateLabel(detail.created_at)} · You are {isHead ? 'the project host' : 'an approved member'}.
                </p>

                {/* Sibling meeting session selector */}
                {detail.past_meetings && detail.past_meetings.length > 1 && (
                  <div className="meeting-session-selector">
                    <label>Meeting Session:</label>
                    <select
                      value={activeId}
                      onChange={e => {
                        const newId = Number(e.target.value);
                        loadDetail(newId);
                        setActiveId(newId);
                      }}
                    >
                      {detail.past_meetings.map(pm => (
                        <option key={pm.id} value={pm.id}>
                          Meeting {pm.session_number || pm.id}: {pm.title} {pm.status === 'closed' ? '(Closed)' : '(Active)'}
                        </option>
                      ))}
                    </select>
                  </div>
                )}

                <div className="hero-chips">
                  <span><Users size={14}/>{detail.members.length} members</span>
                  <span><GitBranch size={14}/>{detail.decisions.length} project decisions</span>
                  <span><LockKeyhole size={14}/>{isHead ? 'Host controls enabled' : 'Member access'}</span>
                </div>
                <p className="page-subtitle">
                  Meeting code: <strong>{detail.meeting_code || 'Legacy'}</strong> — share with invited teammates.
                </p>

                <div className="hero-actions-row">
                  {isHead && detail.status === 'active' && (
                    <button
                      className="btn btn-danger btn-sm"
                      onClick={handleEndMeetingClick}
                      disabled={closingBusy || busy}
                    >
                      <XCircle size={15}/> {closingBusy ? 'Checking…' : 'End Meeting'}
                    </button>
                  )}
                  {isHead && detail.status === 'closed' && (
                    <button
                      className="btn btn-primary btn-sm"
                      onClick={() => {
                        const nextNum = (detail.past_meetings ? Math.max(...detail.past_meetings.map(p => p.session_number || 0), detail.past_meetings.length) : 0) + 1;
                        setNewMeetingTitle(`Meeting ${nextNum}`);
                        setShowNewMeetingModal(true);
                      }}
                      disabled={busy}
                    >
                      <Plus size={15}/> Start New Meeting in Project
                    </button>
                  )}
                  {isHead && (
                    <button
                      className="meeting-delete-action"
                      onClick={() => deleteMeeting(detail.id, detail.title)}
                      disabled={busy}
                    >
                      <Trash2 size={15}/>{busy ? 'Please wait…' : 'Delete this meeting'}
                    </button>
                  )}
                </div>
              </div>
              <div className="hero-visual">
                <div className="orbit orbit-one"/>
                <div className="orbit orbit-two"/>
                <div className="visual-core"><AudioLines size={31}/></div>
                <span className="orbit-node node-a"><Users size={15}/></span>
                <span className="orbit-node node-b"><GitBranch size={15}/></span>
                <span className="orbit-node node-c"><MessageSquareText size={15}/></span>
              </div>
            </div>

            <div className="workspace-tabs">
              <button className={cx('workspace-tab', meetingTab === 'conversation' && 'active')} onClick={() => { setMeetingTab('conversation'); document.getElementById('transcript-section')?.scrollIntoView({ behavior: 'smooth' }); }}>
                <MessageSquareText size={15}/> Conversation
              </button>
              <button className={cx('workspace-tab', meetingTab === 'decisions' && 'active')} onClick={() => { setMeetingTab('decisions'); document.getElementById('decision-section')?.scrollIntoView({ behavior: 'smooth' }); }}>
                <GitBranch size={15}/> Decisions Taken <span className="tab-count">{detail.decisions.length}</span>
              </button>
              <button className={cx('workspace-tab', meetingTab === 'keypoints' && 'active')} onClick={() => { setMeetingTab('keypoints'); document.getElementById('key-points-section')?.scrollIntoView({ behavior: 'smooth' }); }}>
                <Sparkles size={15}/> Key Points <span className="tab-count">{(detail.key_points || []).length}</span>
              </button>
              <button className={cx('workspace-tab', meetingTab === 'members' && 'active')} onClick={() => { setMeetingTab('members'); document.getElementById('members-section')?.scrollIntoView({ behavior: 'smooth' }); }}>
                <Users size={15}/> Members <span className="tab-count">{detail.members.length}</span>
              </button>
            </div>

            <div className="workspace-columns">
              <div className="workspace-main-col">
                {/* Closed Meeting Read-Only Banner */}
                {detail.status === 'closed' && (
                  <div className="closed-banner">
                    <LockKeyhole size={20}/>
                    <div>
                      <strong>This meeting is closed and read-only.</strong>
                      <p>Closed on {new Date(detail.closed_at || detail.created_at).toLocaleString()} {detail.closed_by_name ? `by ${detail.closed_by_name}` : ''}. Temporary meeting transcript and Key Points have been cleared from the shared interface, and project Decisions Taken remain active.</p>
                    </div>
                  </div>
                )}

                {/* Live Contribution Card */}
                <div className="surface-card transcript-card">
                  <div className="card-heading">
                    <div className="heading-icon mint"><Mic size={18}/></div>
                    <div className="heading-title">
                      <h3>Live contribution</h3>
                      <p>{detail.status === 'closed' ? 'Audio recording is disabled because this meeting is closed.' : 'Speak from your device to transcribe thoughts in real time under your account name.'}</p>
                    </div>
                    <button
                      className={cx('btn', micActive ? 'btn-quiet' : 'btn-primary')}
                      onClick={toggleMicrophone}
                      type="button"
                      disabled={detail.status === 'closed'}
                      title={detail.status === 'closed' ? 'Meeting is closed' : micActive ? 'Stop recording and flush speech' : 'Start recording with live water-level audio monitoring'}
                    >
                      <Mic size={15}/>
                      {detail.status === 'closed' ? 'Recording disabled' : micActive ? 'Stop recording' : 'Start recording'}
                    </button>
                  </div>

                  {/* Water level live panel */}
                  {micActive && (
                    <div className="mic-live-panel">
                      <div className="mic-live-header">
                        <div className="mic-status-pill">
                          <span className={cx('status-beacon', micStatus === 'recording' ? 'beacon-recording' : micStatus === 'listening' ? 'beacon-listening' : 'beacon-error')} />
                          <span className="mic-status-text">
                            {micStatus === 'recording' ? 'Recording · User speaking' : micStatus === 'listening' ? 'Listening · Speak into microphone' : 'Microphone status'}
                          </span>
                        </div>
                        {silenceCountdown !== null && (
                          <div className="mic-countdown-pill" title="Will auto-submit after 3 seconds of silence">
                            <Clock3 size={13} />
                            <span>Auto-sending in <strong>{silenceCountdown}s</strong> of silence</span>
                            <button type="button" className="countdown-cancel-btn" onClick={cancelSilenceTimer} title="Cancel auto-send and keep editing">Cancel</button>
                          </div>
                        )}
                        <button className="btn btn-quiet btn-sm mic-stop-btn" onClick={toggleMicrophone} type="button">
                          <X size={13} /> Stop recording
                        </button>
                      </div>

                      <div className="water-level-card">
                        <div className="water-level-track" title={`Live input level: ${micLevel}%`}>
                          <div className="water-level-fill" style={{ height: `${Math.max(6, Math.min(100, micLevel))}%` }}>
                            <div className="water-wave wave-one" />
                            <div className="water-wave wave-two" />
                          </div>
                        </div>
                        <div className="water-level-info">
                          <div className="water-level-label">
                            <AudioLines size={16} className={micLevel > 12 ? 'pulse-fast' : ''} />
                            <span>Live Microphone Level</span>
                          </div>
                          <div className="water-level-meter-val">
                            <strong>{micLevel}%</strong>
                            <small>{micLevel > 40 ? 'Loud' : micLevel > 12 ? 'Speaking' : 'Quiet'}</small>
                          </div>
                          <p className="water-level-hint">
                            Water level measures true audio volume in real-time via Web Audio API. When you finish speaking, a 3-second silence pauses then auto-submits your message.
                          </p>
                        </div>
                      </div>
                    </div>
                  )}
                  <p className="muted-note">
                    Microphone uses Web Audio API and speech-to-text.
                    {window.location.protocol === 'https:' ? (
                      <> · Secure Lancert HTTPS connection active.</>
                    ) : (
                      <> · Switch to <a href={`https://${window.location.hostname || 'ancient-fox.lancert.dev'}:5173`} style={{ color: '#a78bfa', textDecoration: 'underline' }}>https://{window.location.hostname || 'ancient-fox.lancert.dev'}:5173</a> for microphone & speech features.</>
                    )}
                  </p>
                </div>

                {/* Message Composer */}
                <div className="surface-card transcript-card message-compose-card">
                  <div className="card-heading">
                    <div className="heading-icon blue"><MessageSquareText size={18}/></div>
                    <div className="heading-title">
                      <h3>Meeting messages</h3>
                      <p>{detail.status === 'closed' ? 'Messages cannot be added to closed meetings.' : 'Add contributions via speech or typing. Your name is attached automatically.'}</p>
                    </div>
                  </div>
                  <form className="message-compose" onSubmit={sendMeetingMessage}>
                    {micActive && (
                      <div className="live-transcription-status">
                        <div className="transcription-badge">
                          <Mic size={13} className={micStatus === 'recording' ? 'pulse-fast' : ''} />
                          <span>Live Speech-to-Text {micStatus === 'recording' ? 'transcribing…' : 'active'}</span>
                        </div>
                        {silenceCountdown !== null && (
                          <span className="live-silence-alert">
                            <Clock3 size={12} /> Auto-submitting in {silenceCountdown}s silence…
                            <button type="button" onClick={cancelSilenceTimer}>Keep editing</button>
                          </span>
                        )}
                      </div>
                    )}
                    <textarea
                      className="field-input message-input"
                      value={chatDraft}
                      onChange={handleDraftChange}
                      disabled={detail.status === 'closed'}
                      placeholder={detail.status === 'closed' ? "This meeting has ended. The transcript is read-only." : micActive ? "Recording live… speak to transcribe or type here to edit…" : "Type a message, update, question, or idea…"}
                      maxLength={3000}
                      required
                    />
                    <div className="message-compose-footer">
                      <span className="muted-note">
                        {detail.status === 'closed'
                          ? "Meeting is closed (read-only mode)."
                          : micActive
                          ? "Recognized words appear live. Silence for 3 seconds auto-sends, or click Send message anytime."
                          : "Messages are added to the shared meeting transcript."}
                      </span>
                      <button className="btn btn-primary" type="submit" disabled={busy || !chatDraft.trim() || detail.status === 'closed'}>
                        <Send size={15}/>{busy ? 'Sending…' : 'Send message'}
                      </button>
                    </div>
                  </form>
                </div>

                {/* Transcript section */}
                <div id="transcript-section" className="surface-card transcript-card">
                  <div className="card-heading">
                    <div className="heading-icon lilac"><FileText size={18}/></div>
                    <div className="heading-title">
                      <h3>Meeting transcript</h3>
                      <p>Messages are saved automatically and cannot be edited by anyone, preserving audit integrity.</p>
                    </div>
                    <span className="editable-label"><span/> READ ONLY</span>
                  </div>
                  <div className="transcript-readonly conversation-list">
                    {detail.status === 'closed' ? (
                      <div className="empty-inline">This meeting has ended. The transcript was temporary meeting content and has been cleared.</div>
                    ) : detail.transcript ? (
                      detail.transcript.split('\n').filter(Boolean).map((line,i) => {
                        const match = line.match(/^(?:\[([^\]]+)\]\s*)?([^:]+):\s*(.*)$/);
                        return (
                          <div className="conversation-message" key={i}>
                            <div className="conversation-message-meta">
                              <strong>{match ? match[2].trim() : 'Transcript'}</strong>
                              {match && match[1] && <time>{match[1]}</time>}
                            </div>
                            <p>{match ? match[3] : line}</p>
                          </div>
                        );
                      })
                    ) : (
                      <div className="empty-inline">No messages yet in this meeting session.</div>
                    )}
                  </div>
                  <p className="muted-note auto-analysis-note">
                    <Sparkles size={13}/> Key Points are extracted dynamically for this meeting. Decisions Taken represent official project-wide confirmed decisions.
                  </p>
                </div>

                {/* Decisions Taken Section (Project-wide confirmed decisions grouped by meeting session) */}
                <div id="decision-section" className="surface-card decisions-card">
                  <div className="section-heading compact">
                    <div>
                      <h2>Decisions Taken</h2>
                      <p className="project-decision-sub">
                        <strong>Project: {detail.project_title || detail.title}</strong> · Confirmed decisions grouped by meeting session.
                      </p>
                    </div>
                    <span className="count-pill">{(detail.decisions || []).length} project decisions</span>
                  </div>

                  {detail.decisions && detail.decisions.length ? (
                    <div className="meeting-sessions-decisions-flow">
                      {(() => {
                        const sessions = (detail.past_meetings && detail.past_meetings.length > 0)
                          ? [...detail.past_meetings].sort((a, b) => (a.session_number || 0) - (b.session_number || 0))
                          : [{
                              id: detail.id,
                              session_number: detail.session_number || 1,
                              title: detail.title,
                              status: detail.status,
                              is_current: true,
                            }];

                        return sessions.map((session, sIdx) => {
                          const sNum = session.session_number || (sIdx + 1);
                          const rawTitle = session.title || `Meeting ${sNum}`;
                          const displaySessionTitle = rawTitle.toLowerCase().startsWith(`meeting ${sNum}`)
                            ? rawTitle
                            : `Meeting ${sNum} – ${rawTitle}`;

                          // Find decisions belonging to this meeting session:
                          // Matched by meeting_id or original_meeting_id
                          const sessionDecisions = (detail.decisions || []).filter(d => {
                            if (d.meeting_id === session.id) return true;
                            if (d.original_meeting_id === session.id && (!d.meeting_id || d.meeting_id === session.id)) return true;
                            return false;
                          });

                          return (
                            <div className="session-decision-block" key={session.id || sIdx}>
                              <div className="session-decision-header">
                                <div className="session-num-badge">
                                  <BookmarkCheck size={13} />
                                  <span>Meeting {sNum}</span>
                                </div>
                                <h3 className="session-name-heading">{displaySessionTitle}</h3>
                                <span className={cx('session-status-badge', session.status === 'active' ? 'status-active' : 'status-closed')}>
                                  {session.status === 'active' ? 'Active' : 'Closed'}
                                </span>
                              </div>

                              {sessionDecisions.length > 0 ? (
                                <div className="decision-list">
                                  {sessionDecisions.map((d, i) => (
                                    <div className="decision-item" key={d.id}>
                                      <div className="decision-rail">
                                        <span className={cx('decision-dot', d.status === 'Active' ? 'dot-active' : 'dot-muted')}/>
                                        {i < sessionDecisions.length - 1 && <span className="decision-line"/>}
                                      </div>
                                      <div className="decision-content">
                                        <div className="decision-meta">
                                          <span className="topic-tag">{d.topic}</span>
                                          <span className={cx('decision-status', `status-${d.status.toLowerCase()}`)}>{d.status}</span>
                                          {d.version > 1 && (
                                            <span className="decision-version-badge">v{d.version}</span>
                                          )}
                                          {d.original_meeting_title && d.original_meeting_id !== session.id && (
                                            <span className="decision-origin" title={`Originally from: ${d.original_meeting_title}`}>
                                              <BookOpen size={11}/> Orig: {d.original_meeting_title}
                                            </span>
                                          )}
                                          <button
                                            type="button"
                                            className="btn-audit-history"
                                            onClick={() => openDecisionHistory(d)}
                                            title="View modification audit trail"
                                          >
                                            <History size={12}/> v{d.version || 1} History {d.history_count > 0 ? `(${d.history_count})` : ''}
                                          </button>
                                        </div>
                                        <h3>{d.decision_text}</h3>
                                        {d.reason && <p className="decision-reason">{d.reason}</p>}
                                        {d.issue && <p className="issue-line"><Activity size={13}/> {d.issue}</p>}
                                        <div className="decision-bottom">
                                          <span><Users size={13}/> {d.evidence_speaker || d.owner || 'Confirmed by host'}</span>
                                          <span><Clock3 size={13}/> {d.evidence_timestamp || dateLabel(d.created_at)}</span>
                                          <button className="evidence-link" onClick={() => setSelectedEvidence(d)}>
                                            View evidence <ArrowRight size={13}/>
                                          </button>
                                        </div>
                                      </div>
                                    </div>
                                  ))}
                                </div>
                              ) : (
                                <div className="session-empty-notice">
                                  {session.status === 'active'
                                    ? "Session in progress — confirmed decisions will appear here."
                                    : "No decisions confirmed in this meeting session."}
                                </div>
                              )}

                              <div className="session-end-divider">
                                <span className="divider-line" />
                                <span className="divider-label">
                                  {session.status === 'closed'
                                    ? `--- Meeting ${sNum} Ends ---`
                                    : `--- Meeting ${sNum} (In Progress) ---`}
                                </span>
                                <span className="divider-line" />
                              </div>
                            </div>
                          );
                        });
                      })()}
                    </div>
                  ) : (
                    <EmptyState
                      icon={GitBranch}
                      title="No decisions published yet"
                      text="No decisions have been published for this project yet. Confirmed key points and host-approved decisions will persist here across all meetings."
                    />
                  )}
                </div>

                {/* Key Points Section (Meeting-specific discussions & action items) */}
                <div id="key-points-section" className="surface-card decisions-card key-points-card">
                  <div className="section-heading compact">
                    <div>
                      <h2>Key Points</h2>
                      <p>Important discussions, suggestions, problems and action items from this meeting.</p>
                    </div>
                    <div className="heading-actions">
                      {detail.status === 'active' ? (
                        <button
                          className="btn btn-quiet btn-sm refresh-summary-btn"
                          onClick={refreshSummary}
                          disabled={kpBusy || !detail?.transcript?.trim()}
                          title="Generate or update Key Points from the complete transcript"
                          type="button"
                        >
                          <RefreshCw size={13} className={kpBusy ? 'spin' : ''}/>
                          <span>{kpBusy ? 'Generating…' : 'Refresh Summary'}</span>
                        </button>
                      ) : (
                        <span className="archived-tag"><History size={12}/> Meeting Record</span>
                      )}
                      <span className="count-pill">{(kpDraftMode ? kpDraftList : (detail.key_points || [])).length} captured</span>
                    </div>
                  </div>

                  {kpDraftMode ? (
                    <div className="key-points-draft-editor">
                      <div className="draft-editor-header">
                        <strong>Host Draft Mode</strong>
                        <small>Edit points, add missing items, or remove points before updating Decisions Taken.</small>
                      </div>
                      <div className="kp-draft-list">
                        {kpDraftList.map((pt, idx) => (
                          <div className="kp-draft-item" key={idx}>
                            <div className="kp-draft-row-top">
                              <input
                                className="field-input kp-draft-speaker"
                                value={pt.speaker}
                                onChange={e => updateKpDraftItem(idx, 'speaker', e.target.value)}
                                placeholder="Speaker name"
                                title="Speaker"
                              />
                              <input
                                className="field-input kp-draft-timestamp"
                                value={pt.timestamp || ''}
                                onChange={e => updateKpDraftItem(idx, 'timestamp', e.target.value)}
                                placeholder="Timestamp (e.g. 10:30:00)"
                                title="Timestamp"
                              />
                              <button
                                type="button"
                                className="btn btn-quiet btn-sm kp-draft-delete"
                                onClick={() => removeKpDraftItem(idx)}
                                title="Remove this point"
                              >
                                <Trash2 size={13}/>
                              </button>
                            </div>
                            <textarea
                              className="field-input kp-draft-text"
                              value={pt.point_text}
                              onChange={e => updateKpDraftItem(idx, 'point_text', e.target.value)}
                              placeholder="Enter key point update, concern, task or decision…"
                              rows={2}
                            />
                          </div>
                        ))}
                        {kpDraftList.length === 0 && (
                          <p className="side-empty">All points removed. Click “Add Point” below to add a new point.</p>
                        )}
                      </div>
                      <div className="kp-draft-controls">
                        <button
                          type="button"
                          className="btn btn-quiet btn-sm"
                          onClick={addKpDraftItem}
                          disabled={kpBusy}
                        >
                          <Plus size={14}/> Add Point
                        </button>
                        <div className="kp-draft-actions-right">
                          <button
                            type="button"
                            className="btn btn-quiet btn-sm"
                            onClick={cancelKpEdit}
                            disabled={kpBusy}
                          >
                            Cancel
                          </button>
                          <button
                            type="button"
                            className="btn btn-secondary btn-sm"
                            onClick={saveKpDraft}
                            disabled={kpBusy}
                          >
                            <Check size={14}/> Save Draft
                          </button>
                          <button
                            type="button"
                            className="btn btn-primary btn-sm"
                            onClick={() => updateAndPublishKp(kpDraftList)}
                            disabled={kpBusy}
                          >
                            <Sparkles size={14}/> Update Decisions
                          </button>
                        </div>
                      </div>
                    </div>
                  ) : (
                    <>
                      {detail.key_points?.length ? (
                        <div className="key-point-list">
                          {detail.key_points.map((point, i) => (
                            <article className="key-point-item" key={point.id || `${point.created_at}-${i}`}>
                              <div className="key-point-icon"><Sparkles size={15}/></div>
                              <div className="key-point-copy">
                                <p>
                                  {point.speaker && !point.point_text.toLowerCase().startsWith(`${point.speaker.toLowerCase()}:`) ? `${point.speaker}: ` : ''}
                                  {point.point_text}
                                </p>
                                <div className="key-point-meta">
                                  {point.timestamp && <span><Clock3 size={12}/> {point.timestamp}</span>}
                                </div>
                                {point.evidence_quote && point.evidence_quote !== point.point_text && (
                                  <small>From: “{point.evidence_quote}”</small>
                                )}
                              </div>
                            </article>
                          ))}
                        </div>
                      ) : (
                        <EmptyState
                          icon={Sparkles}
                          title={detail.status === 'closed' ? "Key Points cleared (Meeting ended)" : "Key Points will appear as the conversation develops"}
                          text={detail.status === 'closed' ? "Key Points were temporary meeting content and have been cleared upon meeting closure. Confirmed decisions remain in Decisions Taken." : "AI will extract key points once participants speak or send messages."}
                          action={detail.status === 'active' && detail?.transcript?.trim() ? 'Generate Key Points' : undefined}
                          onAction={refreshSummary}
                        />
                      )}
                      {isHead && detail.status === 'active' && (
                        <div className="key-points-host-toolbar">
                          <button
                            type="button"
                            className="btn btn-secondary btn-sm kp-host-btn"
                            onClick={startKpEdit}
                            disabled={kpBusy}
                            title="Edit key points draft, add missing points, or delete points"
                          >
                            <FileText size={14}/> Edit
                          </button>
                          <button
                            type="button"
                            className="btn btn-primary btn-sm kp-host-btn"
                            onClick={() => updateAndPublishKp()}
                            disabled={kpBusy || !(detail.key_points?.length)}
                            title="Save and publish Key Points to Decisions Taken"
                          >
                            <Sparkles size={14}/> Update Decisions
                          </button>
                        </div>
                      )}
                    </>
                  )}
                </div>
              </div>

              {/* Sidebar with Members, Join Requests & Access Management */}
              <aside className="workspace-side-col">
                <div id="members-section" className="surface-card members-card">
                  <div className="section-heading compact">
                    <div>
                      <h2>Project Members</h2>
                      <p>Members who have access to this project space.</p>
                    </div>
                    <span className="count-pill">{detail.members.length}</span>
                  </div>
                  <div className="member-list">
                    {detail.members.map((m, i) => (
                      <div className="member-row" key={m.user_id}>
                        <div className={cx('member-avatar', `avatar-${i%5}`)}>{initials(m.name)}</div>
                        <div className="member-copy">
                          <strong>{m.name}{m.user_id === user.id && ' (you)'}</strong>
                          <small>{m.email}</small>
                        </div>
                        <div className="member-badges-col">
                          <span className={cx('role-pill', m.role === 'head' && 'head-role')}>
                            {m.role === 'head' ? 'HOST' : 'MEMBER'}
                          </span>
                          {m.status === 'revoked' && (
                            <span className="status-revoked-pill">REVOKED</span>
                          )}
                          {isHead && m.role !== 'head' && (
                            m.status === 'revoked' ? (
                              <button
                                type="button"
                                className="btn-restore"
                                onClick={() => restoreMember(m.user_id, m.name)}
                                title="Restore project access"
                              >
                                <Check size={12}/> Restore
                              </button>
                            ) : (
                              <button
                                type="button"
                                className="btn-revoke"
                                onClick={() => revokeMember(m.user_id, m.name)}
                                title="Revoke all access to project meetings, transcripts, and decisions"
                              >
                                <UserX size={12}/> Revoke Access
                              </button>
                            )
                          )}
                        </div>
                      </div>
                    ))}
                  </div>
                  {isHead && (
                    <div className="invite-note">
                      <ShieldCheck size={16}/>
                      <p>Hosts manage member approvals, access revocations, meeting closure, and confirmed decision updates.</p>
                    </div>
                  )}
                </div>

                {isHead && (
                  <div className="surface-card requests-card">
                    <div className="section-heading compact">
                      <div>
                        <h2>Join requests</h2>
                        <p>Approve access to this project space.</p>
                      </div>
                      <span className={cx('count-pill', detail.pending_requests.length && 'count-highlight')}>
                        {detail.pending_requests.length} pending
                      </span>
                    </div>
                    {detail.pending_requests.length ? detail.pending_requests.map(r => (
                      <div className="request-row" key={r.user_id}>
                        <div className="member-avatar avatar-pending">{initials(r.name)}</div>
                        <div className="member-copy">
                          <strong>{r.name}</strong>
                          <small>{r.email}</small>
                        </div>
                        <div className="request-actions">
                          <button className="approve-btn" title="Approve member access" onClick={() => decideRequest(r.user_id,'approve')}>
                            <Check size={15}/>
                          </button>
                          <button className="reject-btn" title="Reject request" onClick={() => decideRequest(r.user_id,'reject')}>
                            <X size={15}/>
                          </button>
                        </div>
                      </div>
                    )) : (
                      <div className="no-requests">
                        <CheckCheck size={18}/>
                        <span>You're all caught up. No pending requests.</span>
                      </div>
                    )}
                  </div>
                )}

                <div className="surface-card access-card">
                  <div className="access-icon"><LockKeyhole size={18}/></div>
                  <div>
                    <strong>Continuous Project Memory</strong>
                    <p>When a meeting closes, transcripts and key points remain saved for audit. Decisions Taken persist across every meeting session in this project.</p>
                  </div>
                </div>
              </aside>
            </div>
          </>
        )}
      </section>}

      <footer className="app-footer">
        <span>THREADLINE <span className="footer-dot">●</span> AI MEETING INTELLIGENCE</span>
        <span><CircleHelp size={13}/> Prototype v0.6</span>
      </footer>
    </main>

    {/* Create Project Modal */}
    {showCreate && (
      <Modal title="Create a project space" subtitle="You become the host of this project and control who can join and what decisions are confirmed." onClose={() => setShowCreate(false)}>
        <form className="modal-form" onSubmit={createMeeting}>
          <label>
            Project space name
            <input required minLength="2" value={createForm.title} onChange={e => setCreateForm({ ...createForm, title: e.target.value })} placeholder="e.g. Project Aurora — Weekly Sync"/>
          </label>
          <div className="modal-tip">
            <ShieldCheck size={16}/>
            <span>A private project code will be generated. New members request access and can browse confirmed historical decisions upon approval.</span>
          </div>
          <button className="btn btn-primary btn-full" disabled={busy}>
            {busy ? 'Creating…' : 'Create project space'} <ArrowRight size={16}/>
          </button>
        </form>
      </Modal>
    )}

    {/* Confirmation Popup for Meeting Closure & Pending Decisions */}
    {showEndMeetingModal && (
      <Modal
        title="Update Project Decisions?"
        subtitle="The following key points have not yet been added to Decisions Taken. Would you like to update the project decisions before ending this meeting?"
        onClose={() => confirmCloseMeeting(false)}
      >
        <div className="pending-decisions-modal-body">
          <div className="pending-key-points-box">
            {pendingKeyPoints.map((kp, idx) => (
              <div className="pending-kp-card" key={kp.id || idx}>
                <div className="pending-kp-header">
                  <span>{kp.speaker || 'Speaker'}</span>
                  {kp.timestamp && <span>{kp.timestamp}</span>}
                </div>
                <p>{kp.point_text}</p>
              </div>
            ))}
          </div>
          <div className="modal-actions-dual">
            <button
              type="button"
              className="btn btn-secondary"
              onClick={() => confirmCloseMeeting(false)}
              disabled={closingBusy}
              title="End meeting without adding pending key points to Decisions Taken"
            >
              Cancel
            </button>
            <button
              type="button"
              className="btn btn-primary"
              onClick={() => confirmCloseMeeting(true)}
              disabled={closingBusy}
              title="Add pending key points to Decisions Taken and end meeting"
            >
              <Check size={15}/> {closingBusy ? 'Updating…' : 'Update Decisions'}
            </button>
          </div>
        </div>
      </Modal>
    )}

    {/* Start New Meeting in Project Modal */}
    {showNewMeetingModal && (
      <Modal
        title="Start New Meeting in Project"
        subtitle={`Start Meeting ${(detail?.past_meetings ? Math.max(...detail.past_meetings.map(p => p.session_number || 0), detail.past_meetings.length) : 0) + 1} inside "${detail?.project_title || detail?.title}". Transcripts and Key Points start fresh, while Decisions Taken are preserved.`}
        onClose={() => setShowNewMeetingModal(false)}
      >
        <form className="modal-form" onSubmit={submitNewProjectMeeting}>
          <label>
            Meeting session name
            <input
              required
              minLength="2"
              value={newMeetingTitle}
              onChange={e => setNewMeetingTitle(e.target.value)}
              placeholder="e.g. Sprint 2 Planning, Architecture Review, etc."
            />
          </label>
          <button className="btn btn-primary btn-full" disabled={busy || !newMeetingTitle.trim()}>
            {busy ? 'Starting…' : 'Start meeting session'} <ArrowRight size={16}/>
          </button>
        </form>
      </Modal>
    )}

    {/* Decision History Audit Trail Modal */}
    {showHistoryModal && activeHistoryDecision && (
      <Modal
        title={`Decision History — ${activeHistoryDecision.topic}`}
        subtitle={`Audit trail and modification history for Decision #${activeHistoryDecision.id}`}
        onClose={() => { setShowHistoryModal(false); setActiveHistoryDecision(null); setHistoryList([]); }}
      >
        <div className="history-modal-body">
          <div className="history-current-box">
            <span className="history-version-badge">Current Version (v{activeHistoryDecision.version || 1})</span>
            <p className="history-current-text">{activeHistoryDecision.decision_text}</p>
            <div className="history-current-meta">
              <span>Status: <strong>{activeHistoryDecision.status}</strong></span>
              {activeHistoryDecision.updated_by_name && <span>Updated by: <strong>{activeHistoryDecision.updated_by_name}</strong></span>}
              {activeHistoryDecision.updated_at && <span>{new Date(activeHistoryDecision.updated_at).toLocaleString()}</span>}
            </div>
          </div>
          <h4 style={{ margin: '14px 0 8px', fontSize: '13px', color: '#94a3b8' }}>Previous Versions & Audit Trail</h4>
          {historyBusy ? (
            <p className="side-empty">Loading history…</p>
          ) : historyList.length ? (
            <div className="history-timeline">
              {historyList.map(h => (
                <div className="history-item" key={h.id}>
                  <div className="history-item-top">
                    <span className="history-version-badge">v{h.version} ({h.status})</span>
                    <span className="history-timestamp">{new Date(h.recorded_at).toLocaleString()}</span>
                  </div>
                  <p className="history-text">{h.decision_text}</p>
                  {h.reason && <p className="history-reason">Reason: {h.reason}</p>}
                  {h.updated_by_name && <small className="history-editor">Recorded by {h.updated_by_name}</small>}
                </div>
              ))}
            </div>
          ) : (
            <p className="side-empty">This decision is on its original confirmed version. No prior edits recorded.</p>
          )}
        </div>
      </Modal>
    )}

    {/* Evidence Modal */}
    {selectedEvidence && (
      <Modal title="Decision evidence" subtitle="The source discussion quote used to support this decision." onClose={() => setSelectedEvidence(null)}>
        <div className="evidence-modal">
          <div className="evidence-quote-mark">“</div>
          <blockquote>{selectedEvidence.evidence_quote || 'No source quote was captured for this decision.'}</blockquote>
          <div className="evidence-source">
            <div className="source-icon"><FileText size={17}/></div>
            <div>
              <strong>{detail?.title || `Meeting #${selectedEvidence.meeting_id}`}</strong>
              <small>{selectedEvidence.evidence_speaker || 'Speaker not identified'} · {selectedEvidence.evidence_timestamp || dateLabel(selectedEvidence.created_at)}</small>
            </div>
          </div>
          <div className="evidence-summary">
            <span>TOPIC</span><strong>{selectedEvidence.topic}</strong>
            <span>DECISION</span><strong>{selectedEvidence.decision_text}</strong>
            {selectedEvidence.reason && <><span>WHY IT MATTERS</span><strong>{selectedEvidence.reason}</strong></>}
          </div>
        </div>
      </Modal>
    )}

    {/* Toast notification */}
    {notice && (
      <div className="toast">
        <span className="toast-icon"><Check size={15}/></span>
        {notice}
        <button onClick={() => setNotice('')}><X size={14}/></button>
      </div>
    )}
  </div>;
}

function AuthScreen({ mode, setMode, form, setForm, onSubmit, busy, error }) {
  return <div className="auth-screen">
    <div className="auth-decoration deco-one"/>
    <div className="auth-decoration deco-two"/>
    <div className="auth-left">
      <div className="brand auth-brand">
        <div className="brand-mark"><GitBranch size={21}/></div>
        <div><strong>threadline<span>.</span></strong><small>MEETING INTELLIGENCE</small></div>
      </div>
      <div className="auth-pitch">
        <div className="eyebrow"><Sparkles size={14}/> NOT JUST NOTES. CONTINUOUS MEMORY.</div>
        <h1>Decisions don't<br/>have to <em>disappear.</em></h1>
        <p>Every meeting adds a new thread. Connect the decisions, people, and evidence that move your work forward.</p>
        <div className="auth-feature">
          <div className="feature-icon purple"><GitBranch size={18}/></div>
          <div><strong>Decision history that makes sense</strong><small>See what changed, when, and why.</small></div>
        </div>
        <div className="auth-feature">
          <div className="feature-icon blue"><ShieldCheck size={18}/></div>
          <div><strong>Every team has its own host</strong><small>Private meeting spaces with approval-based access.</small></div>
        </div>
        <div className="auth-feature">
          <div className="feature-icon green"><Fingerprint size={18}/></div>
          <div><strong>Evidence you can trace</strong><small>Connect decisions to the original discussion.</small></div>
        </div>
      </div>
      <div className="auth-left-footer">BUILT FOR TEAMS THAT THINK TOGETHER <span>✳</span></div>
    </div>
    <div className="auth-right">
      <div className="auth-form-wrap">
        <div className="auth-mobile-brand">
          <div className="brand-mark"><GitBranch size={21}/></div>
          <strong>threadline<span>.</span></strong>
        </div>
        <div className="auth-form-heading">
          <span className="form-kicker">YOUR WORKSPACE AWAITS</span>
          <h2>{mode === 'login' ? 'Welcome back' : 'Create your account'}</h2>
          <p>{mode === 'login' ? 'Sign in to continue your team’s story.' : 'Set up your account to create or join meeting spaces.'}</p>
        </div>
        <form onSubmit={onSubmit} className="auth-form">
          {mode === 'register' && (
            <label>
              Full name
              <div className="input-wrap"><Users size={17}/><input required minLength="2" value={form.name} onChange={e => setForm({ ...form, name: e.target.value })} placeholder="Your name"/></div>
            </label>
          )}
          <label>
            Email address
            <div className="input-wrap"><Mail size={17}/><input required type="email" value={form.email} onChange={e => setForm({ ...form, email: e.target.value })} placeholder="you@company.com"/></div>
          </label>
          <label>
            Password
            <div className="input-wrap"><LockKeyhole size={17}/><input required minLength="8" type="password" value={form.password} onChange={e => setForm({ ...form, password: e.target.value })} placeholder="At least 8 characters"/></div>
          </label>
          {error && <div className="form-error"><XCircle size={15}/>{error}</div>}
          <button className="btn btn-primary btn-full auth-submit" disabled={busy}>
            {busy ? 'Please wait…' : mode === 'login' ? 'Sign in to workspace' : 'Create account'}<ArrowRight size={16}/>
          </button>
        </form>
        <div className="auth-switch">
          {mode === 'login' ? 'New to Threadline?' : 'Already have an account?'} <button onClick={() => setMode(mode === 'login' ? 'register' : 'login')}>{mode === 'login' ? 'Create account' : 'Sign in'}</button>
        </div>
        <div className="auth-trust"><ShieldCheck size={15}/> Each project has its own host and access approvals.</div>
      </div>
      <div className="auth-right-footer">© 2026 THREADLINE <span>·</span> PRIVATE BY DEFAULT</div>
    </div>
  </div>;
}

function Stat({ icon: Icon, label, value, note, tone }) {
  return <div className="stat-card">
    <div className={cx('stat-icon', tone)}><Icon size={18}/></div>
    <div className="stat-label">{label}</div>
    <div className="stat-value">{value}<span className="stat-trend"><Activity size={12}/></span></div>
    <div className="stat-note">{note}</div>
    <div className={cx('stat-decoration', tone)}/>
  </div>;
}

function MeetingCard({ meeting, index, onOpen, onRequest, onDelete, currentUserName }) {
  const status = meeting.member_status;
  const isMeetingHead = meeting.member_role === 'head' || meeting.is_head === true || (currentUserName && meeting.head_name === currentUserName);
  return <article className="meeting-card-ui" style={{ animationDelay: `${index*70}ms` }}>
    <div className="meeting-card-top">
      <div className={cx('meeting-icon', `mi-${index%4}`)}><FolderKanban size={19}/></div>
      <div className="meeting-card-badges">
        {meeting.status === 'closed' && <span className="status-pill status-closed"><LockKeyhole size={10}/> CLOSED</span>}
        <span className={cx('access-badge', status === 'approved' ? 'access-approved' : status === 'pending' ? 'access-pending' : status === 'rejected' ? 'access-rejected' : status === 'revoked' ? 'access-rejected' : 'access-request')}>
          {status === 'approved' ? 'APPROVED' : status === 'pending' ? 'PENDING' : status === 'revoked' ? 'REVOKED' : status === 'rejected' ? 'REJECTED' : 'REQUEST ACCESS'}
        </span>
        {isMeetingHead && onDelete && (
          <button className="meeting-card-delete" onClick={onDelete} title="Delete meeting" aria-label={`Delete ${meeting.title}`}>
            <Trash2 size={14}/><span>Delete</span>
          </button>
        )}
      </div>
    </div>
    <h3>{meeting.title}</h3>
    <p className="meeting-head-line">
      <span className="head-mini-avatar">{initials(meeting.head_name)}</span> Headed by <strong>{meeting.head_name}</strong>
    </p>
    <div className="meeting-card-stats">
      <span><GitBranch size={14}/>{meeting.decision_count} decisions</span>
      <span><Clock3 size={14}/>{dateLabel(meeting.created_at)}</span>
    </div>
    <div className="meeting-card-footer">
      {status === 'approved' ? (
        <button className="card-action" onClick={onOpen}>Open workspace <ArrowRight size={15}/></button>
      ) : status === 'pending' ? (
        <span className="pending-copy"><Clock3 size={14}/> Waiting for head</span>
      ) : status === 'revoked' ? (
        <span className="pending-copy" style={{ color: '#f87171' }}><XCircle size={14}/> Access Revoked</span>
      ) : (
        <button className="card-action" onClick={onRequest}>{status === 'rejected' ? 'Request again' : 'Request to join'} <ArrowRight size={15}/></button>
      )}
    </div>
  </article>;
}

function EmptyState({ icon: Icon, title, text, action, onAction }) {
  return <div className="empty-state">
    <div className="empty-icon"><Icon size={24}/></div>
    <h3>{title}</h3>
    <p>{text}</p>
    {action && <button className="btn btn-secondary" onClick={onAction}>{action}<ArrowRight size={15}/></button>}
  </div>;
}

function Modal({ title, subtitle, onClose, children }) {
  useEffect(() => {
    const f = e => e.key === 'Escape' && onClose();
    window.addEventListener('keydown', f);
    return () => window.removeEventListener('keydown', f);
  }, [onClose]);
  return <div className="modal-backdrop" onMouseDown={e => e.target === e.currentTarget && onClose()}>
    <div className="modal-card">
      <div className="modal-header">
        <div><h2>{title}</h2><p>{subtitle}</p></div>
        <button className="icon-btn" onClick={onClose}><X size={18}/></button>
      </div>
      {children}
    </div>
  </div>;
}

function initials(name = '') {
  return name.split(/\s+/).filter(Boolean).slice(0,2).map(n => n[0]).join('').toUpperCase() || 'U';
}

function dateLabel(value) {
  if (!value) return 'Just now';
  const d = new Date(value);
  return Number.isNaN(d.getTime()) ? 'Recently' : d.toLocaleDateString(undefined, { month: 'short', day: 'numeric' });
}

createRoot(document.getElementById('root')).render(<React.StrictMode><App/></React.StrictMode>);
