import { useCallback, useEffect, useRef, useState } from 'react';
import ReactMarkdown from 'react-markdown';
import remarkGfm from 'remark-gfm';
import { Activity, BarChart3, BookOpen, Check, ChevronDown, ChevronRight, CircleAlert, Clock3, FileText, FolderOpen, LayoutGrid, LoaderCircle, Menu, MessageSquare, Plus, Search, Send, Sparkles, Upload, X } from 'lucide-react';

type Conversation = { id: string; title: string; created_at: string };
type Ad = { ad_id: string; ad_name: string; campaign: string; format: string; hook: string; launched_on: string; spend: number; revenue: number; impressions: number; clicks: number; purchases: number; roas: number | null; ctr: number | null; cpp: number | null };
type Citation = { id: string; filename: string; label: string; text: string; page?: number | null; line_start?: number; line_end?: number };
type Message = { id: string; role: string; content: string; created_at: string; citations?: Citation[]; ads?: Ad[]; trace_id?: string };
type UploadItem = { id: string; filename: string; status: 'queued' | 'processing' | 'ready' | 'failed'; error?: string | null; chunks_count?: number };
type TraceRoot = { id?: string; trace_id: string; name?: string; created_at?: string; cost_usd?: number; latency_ms?: number; error?: string | null; input_tokens?: number; output_tokens?: number };
type Span = { id: string; parent_id?: string; name: string; kind: string; inputs: unknown; outputs: unknown; error?: string | null; latency_ms: number; input_tokens: number; output_tokens: number; cost_usd: number };
type Trace = { trace_id: string; spans: Span[]; cost_usd: number; input_tokens: number; output_tokens: number; latency_ms: number };
type Health = { storage_mode?: 'ephemeral' | 'durable-local'; max_upload_bytes?: number; provider: string; model: string; configured: boolean; reference_date: string; mode: 'live' | 'demo'; ads: { count: number; spend: number; revenue: number; roas: number | null; ctr: number | null; purchases: number } };

const money = (value: number | null | undefined) => value == null ? '—' : new Intl.NumberFormat('en-PK', { maximumFractionDigits: 0 }).format(value);
const ratio = (value: number | null | undefined) => value == null ? '—' : `${value.toFixed(2)}×`;
const percent = (value: number | null | undefined) => value == null ? '—' : `${(value * 100).toFixed(2)}%`;
const cost = (value: number | undefined) => `$${(value || 0).toFixed(5)}`;
const duration = (value: number | undefined) => (value || 0) >= 1000 ? `${((value || 0) / 1000).toFixed(2)}s` : `${Math.round(value || 0)}ms`;
const shortDate = (value: string) => new Date(value.includes('T') ? value : `${value}T00:00:00`).toLocaleDateString('en', { day: 'numeric', month: 'short' });
const starters = [
  { icon: BarChart3, label: 'Find your strongest performers', text: 'Which five ads had the best ROAS last month?', tag: 'Campaign data' },
  { icon: BookOpen, label: 'Get to know your brand', text: 'What are the main rules in the brand guide I uploaded?', tag: 'Your documents' },
  { icon: Sparkles, label: 'Check the creative fit', text: 'Do the hooks of our five ads with the highest CTR follow the brand guide? Point to the rules they break.', tag: 'Data + documents' },
  { icon: Search, label: 'Go deeper into the details', text: 'What does the brand guide say about discounts?', tag: 'Source-backed answers' },
];

async function api<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(`/api${path}`, init);
  if (!response.ok) {
    let detail = `Request failed (${response.status}).`;
    try { const body = await response.json(); detail = typeof body.detail === 'string' ? body.detail : JSON.stringify(body.detail || body); } catch { /* Keep status for non-JSON error. */ }
    throw new Error(detail);
  }
  return response.json() as Promise<T>;
}
const jsonPost = (value?: unknown): RequestInit => ({ method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(value || {}) });

function AdTable({ ads, full = false }: { ads: Ad[]; full?: boolean }) {
  return <div className="table-scroll"><table className="ad-table"><thead><tr><th>Ad creative</th>{full && <th>Campaign</th>}<th>ROAS</th><th>CTR</th><th>Cost / purchase</th>{full && <><th>Spend</th><th>Launched</th></>}</tr></thead><tbody>{ads.map(ad => <tr key={ad.ad_id}><td><span className="ad-name">{ad.ad_name}</span><span className="ad-meta">{ad.ad_id} · {ad.format}</span><span className="ad-hook">“{ad.hook}”</span></td>{full && <td>{ad.campaign}</td>}<td className="metric-good">{ratio(ad.roas)}</td><td>{percent(ad.ctr)}</td><td>PKR {money(ad.cpp)}</td>{full && <><td>PKR {money(ad.spend)}</td><td>{shortDate(ad.launched_on)}</td></>}</tr>)}</tbody></table></div>;
}

function SourceList({ citations }: { citations: Citation[] }) {
  return <div className="sources"><div className="sources-label"><BookOpen size={14} /> Sources · {citations.length}</div>{citations.map((source, i) => <details key={`${source.id}-${i}`} className="source"><summary><FileText size={15} /><span>{source.filename}<small>{source.label}</small></span><ChevronDown size={15} /></summary><blockquote>{source.text}</blockquote></details>)}</div>;
}

export function App() {
  const [health, setHealth] = useState<Health | null>(null);
  const [conversations, setConversations] = useState<Conversation[]>([]);
  const [conversationId, setConversationId] = useState('');
  const [messages, setMessages] = useState<Message[]>([]);
  const [uploads, setUploads] = useState<UploadItem[]>([]);
  const [traces, setTraces] = useState<TraceRoot[]>([]);
  const [allAds, setAllAds] = useState<Ad[]>([]);
  const [tab, setTab] = useState<'chat' | 'ads'>('chat');
  const [draft, setDraft] = useState('');
  const [adFilter, setAdFilter] = useState('');
  const [error, setError] = useState('');
  const [initializing, setInitializing] = useState(true);
  const [loadingMessages, setLoadingMessages] = useState(false);
  const [sending, setSending] = useState(false);
  const [pendingMessage, setPendingMessage] = useState('');
  const [uploading, setUploading] = useState(false);
  const [dragging, setDragging] = useState(false);
  const [sidebarOpen, setSidebarOpen] = useState(false);
  const [contextOpen, setContextOpen] = useState(false);
  const [traceOpen, setTraceOpen] = useState(false);
  const [selectedTrace, setSelectedTrace] = useState<Trace | null>(null);
  const [traceLoading, setTraceLoading] = useState(false);
  const [traceError, setTraceError] = useState('');
  const [expandedSpan, setExpandedSpan] = useState('');
  const maxUploadBytes = health?.max_upload_bytes ?? 10 * 1024 * 1024;
  const uploadLimitMb = maxUploadBytes / 1024 / 1024;
  const fileInput = useRef<HTMLInputElement>(null);
  const scrollEnd = useRef<HTMLDivElement>(null);
  const input = useRef<HTMLTextAreaElement>(null);

  const loadInitial = useCallback(async () => {
    setInitializing(true); setError('');
    try {
      const [status, list, ads] = await Promise.all([api<Health>('/health'), api<Conversation[]>('/conversations'), api<Ad[]>('/ads')]);
      setHealth(status); setAllAds(ads);
      if (list.length) {
        setConversations(list);
        const saved = localStorage.getItem('copilot-conversation');
        setConversationId(list.find(c => c.id === saved)?.id || list[0].id);
      } else {
        const created = await api<Conversation>('/conversations', jsonPost());
        setConversations([created]); setConversationId(created.id);
      }
    } catch (err) { setError((err as Error).message); }
    finally { setInitializing(false); }
  }, []);
  useEffect(() => { void loadInitial(); }, [loadInitial]);

  useEffect(() => {
    if (!conversationId) return;
    localStorage.setItem('copilot-conversation', conversationId);
    let disposed = false;
    setMessages([]); setUploads([]); setTraces([]); setLoadingMessages(true); setSelectedTrace(null);
    Promise.all([api<Message[]>(`/conversations/${conversationId}/messages`), api<UploadItem[]>(`/conversations/${conversationId}/uploads`), api<TraceRoot[]>(`/conversations/${conversationId}/traces`)]).then(([history, files, records]) => {
      if (!disposed) { setMessages(history); setUploads(files); setTraces(records); }
    }).catch(err => { if (!disposed) setError(err.message); }).finally(() => { if (!disposed) setLoadingMessages(false); });
    const poll = window.setInterval(() => {
      Promise.all([api<UploadItem[]>(`/conversations/${conversationId}/uploads`), api<TraceRoot[]>(`/conversations/${conversationId}/traces`)]).then(([files, records]) => {
        if (!disposed) { setUploads(files); setTraces(records); }
      }).catch(() => { /* Explicit interactions still surface connection errors. */ });
    }, 1800);
    return () => { disposed = true; window.clearInterval(poll); };
  }, [conversationId]);

  useEffect(() => { if (messages.length || sending) scrollEnd.current?.scrollIntoView({ behavior: 'smooth', block: 'end' }); }, [messages, sending]);
  useEffect(() => {
    if (!traceOpen) return;
    const previousFocus = document.activeElement as HTMLElement | null;
    const dialog = document.getElementById('trace-dialog');
    const focusable = () => Array.from(dialog?.querySelectorAll<HTMLElement>('button:not([disabled]), a[href], input, textarea, [tabindex="0"]') || []);
    focusable()[0]?.focus();
    const escape = (event: KeyboardEvent) => {
      if (event.key === 'Escape') setTraceOpen(false);
      if (event.key === 'Tab') {
        const items = focusable();
        const first = items[0]; const last = items[items.length - 1];
        if (event.shiftKey && document.activeElement === first) { event.preventDefault(); last?.focus(); }
        else if (!event.shiftKey && document.activeElement === last) { event.preventDefault(); first?.focus(); }
      }
    };
    document.addEventListener('keydown', escape);
    return () => { document.removeEventListener('keydown', escape); previousFocus?.focus(); };
  }, [traceOpen]);

  const newConversation = async () => {
    if (sending) return;
    try {
      const created = await api<Conversation>('/conversations', jsonPost());
      setConversations(prev => [created, ...prev]); setConversationId(created.id); setDraft(''); setError(''); setTab('chat'); setSidebarOpen(false);
    } catch (err) { setError((err as Error).message); }
  };

  const sendMessage = async (text = draft) => {
    const question = text.trim();
    if (!question || !conversationId || sending || loadingMessages) return;
    setError(''); setSending(true); setPendingMessage(question); setDraft(''); setTab('chat');
    try {
      await api(`/conversations/${conversationId}/chat`, jsonPost({ message: question }));
      const [history, list, records] = await Promise.all([api<Message[]>(`/conversations/${conversationId}/messages`), api<Conversation[]>('/conversations'), api<TraceRoot[]>(`/conversations/${conversationId}/traces`)]);
      setMessages(history); setConversations(list); setTraces(records);
    } catch (err) {
      setError((err as Error).message); setDraft(question);
      try { setMessages(await api<Message[]>(`/conversations/${conversationId}/messages`)); } catch { /* Preserve the original error. */ }
    } finally { setSending(false); setPendingMessage(''); input.current?.focus(); }
  };

  const uploadFile = async (file?: File) => {
    if (!file || !conversationId || uploading) return;
    if (!/\.(pdf|txt)$/i.test(file.name)) { setError('Choose a PDF or plain text (.txt) file.'); return; }
    if (file.size > maxUploadBytes) { setError(`Please choose a file smaller than ${uploadLimitMb} MB.`); return; }
    setUploading(true); setError('');
    try {
      const form = new FormData(); form.append('file', file);
      const result = await api<UploadItem>(`/conversations/${conversationId}/uploads`, { method: 'POST', body: form });
      setUploads(prev => [result, ...prev]);
    } catch (err) { setError((err as Error).message); }
    finally { setUploading(false); if (fileInput.current) fileInput.current.value = ''; }
  };

  const openTrace = async (id?: string) => {
    setTraceOpen(true); setTraceError(''); setExpandedSpan('');
    if (!id) { setSelectedTrace(null); return; }
    setTraceLoading(true);
    try { setSelectedTrace(await api<Trace>(`/traces/${id}`)); }
    catch (err) { setTraceError((err as Error).message); }
    finally { setTraceLoading(false); }
  };

  const ready = uploads.filter(file => file.status === 'ready').length;
  const processing = uploads.some(file => file.status === 'queued' || file.status === 'processing');
  const totalCost = traces.reduce((total, trace) => total + (trace.cost_usd || 0), 0);
  const currentConversation = conversations.find(c => c.id === conversationId);
  const visibleAds = allAds.filter(ad => `${ad.ad_name} ${ad.ad_id} ${ad.campaign} ${ad.hook}`.toLowerCase().includes(adFilter.toLowerCase()));

  return <div className="app-shell">
    {sidebarOpen && <button className="sidebar-scrim" aria-label="Close navigation" onClick={() => setSidebarOpen(false)} />}
    <aside className={`sidebar ${sidebarOpen ? 'is-open' : ''}`}>
      <a className="brand" href="#" onClick={event => { event.preventDefault(); setTab('chat'); }}><span className="brand-mark"><Sparkles size={22}/></span><span>creative<span className="brand-light">copilot</span><small>YOUR CREATIVE ADVANTAGE</small></span></a>
      <button className="new-chat" onClick={() => void newConversation()} disabled={sending || initializing}><Plus size={18}/> New conversation <span>+</span></button>
      <div className="nav-label">WORKSPACE</div>
      <button className={`nav-item ${tab === 'chat' ? 'active' : ''}`} onClick={() => { setTab('chat'); setSidebarOpen(false); }}><MessageSquare size={18}/> Copilot <span className="nav-pill">AI</span></button>
      <button className={`nav-item ${tab === 'ads' ? 'active' : ''}`} onClick={() => { setTab('ads'); setSidebarOpen(false); }}><LayoutGrid size={18}/> Ad library <span className="nav-count">{health?.ads.count ?? '—'}</span></button>
      <div className="nav-label recent-label">RECENT CONVERSATIONS</div>
      <div className="conversation-list">{conversations.map(conversation => <button key={conversation.id} className={`conversation-item ${conversationId === conversation.id ? 'selected' : ''}`} disabled={sending} onClick={() => { setConversationId(conversation.id); setTab('chat'); setError(''); setSidebarOpen(false); }}><MessageSquare size={15}/><span>{conversation.title || 'New conversation'}</span></button>)}{!conversations.length && <p className="sidebar-empty">Your conversations will appear here.</p>}</div>
      <div className="sidebar-bottom"><div className="workspace-icon"><FolderOpen size={18}/></div><div><strong>Creative workspace</strong><small>{health?.storage_mode === 'ephemeral' ? 'Temporary preview storage' : 'Local, persistent storage'}</small></div><span className="local-badge">{health?.storage_mode === 'ephemeral' ? 'PREVIEW' : 'LOCAL'}</span></div>
    </aside>

    <main className="main-workspace">
      <header className="topbar"><div className="breadcrumb"><button className="icon-button mobile-menu" onClick={() => setSidebarOpen(true)} aria-label="Open navigation"><Menu size={21}/></button><span>Workspace</span><ChevronRight size={14}/><strong>{tab === 'chat' ? 'Copilot' : 'Ad library'}</strong></div><div className="topbar-right"><span className={`provider-state ${health?.configured ? 'connected' : ''}`}><span/>{health ? health.mode === 'demo' ? 'Demo mode' : health.configured ? 'Gemini configured' : 'Setup needed' : 'Connecting'}</span><span className="avatar">CC</span></div></header>

      <div className="workspace-heading"><div><div className="eyebrow">CREATIVE INTELLIGENCE</div><h1>{tab === 'chat' ? 'A little insight. A better creative.' : 'Your creative, by the numbers.'}</h1><p>{tab === 'chat' ? 'Bring your performance data and brand knowledge into one conversation.' : 'Explore the synthetic ad dataset powering your conversations.'}</p></div><button className="trace-trigger" onClick={() => void openTrace()}><Activity size={16}/> View traces <span>{traces.length}</span></button></div>

      {health?.storage_mode === 'ephemeral' && <div className="notice warning" role="status"><CircleAlert size={18}/><span>Temporary preview: conversations, uploads and traces can disappear or be unavailable across server instances. Start a new conversation if your session resets.</span></div>}
      {health && !health.configured && <div className="notice warning"><CircleAlert size={18}/><span>Gemini needs an API key. {health.storage_mode === 'ephemeral' ? <>Set <code>GEMINI_API_KEY</code> in Vercel project environment variables and redeploy.</> : <>Add <code>GEMINI_API_KEY</code> to your local <code>.env</code> file and restart the server.</>}</span></div>}
      {health?.mode === 'demo' && <div className="notice"><CircleAlert size={18}/><span>Offline demo mode uses deterministic responses. Switch to Gemini to test live AI answers.</span></div>}
      {error && <div className="notice error" role="alert"><CircleAlert size={18}/><span>{error}</span>{!health && <button onClick={() => void loadInitial()}>Retry</button>}<button className="icon-button" onClick={() => setError('')} aria-label="Dismiss error"><X size={16}/></button></div>}

      {tab === 'ads' ? <section className="library-view"><div className="summary-grid"><div><span>Total ads</span><strong>{health?.ads.count ?? '—'}</strong></div><div><span>Total spend · PKR</span><strong>{money(health?.ads.spend)}</strong></div><div><span>Blended ROAS</span><strong>{ratio(health?.ads.roas)}</strong></div><div><span>Blended CTR</span><strong>{percent(health?.ads.ctr)}</strong></div></div><div className="library-table"><div className="section-heading"><div><h2>Ad performance</h2><p>{visibleAds.length} creatives · Revenue and spend in PKR</p></div><label className="search-input"><Search size={17}/><input aria-label="Search ads" placeholder="Search creatives…" value={adFilter} onChange={event => setAdFilter(event.target.value)}/></label></div><AdTable ads={visibleAds} full/>{!visibleAds.length && <div className="empty-results">No creatives match your search.</div>}</div></section> :
      <div className="content-grid"><section className="chat-panel" aria-label="Chat with Copilot"><div className="panel-topbar"><div><span className="mini-mark"><Sparkles size={15}/></span><strong>{messages.length ? currentConversation?.title || 'Conversation' : 'Your creative copilot'}</strong></div><span className="saved-label"><Check size={13}/> {health?.storage_mode === 'ephemeral' ? 'Temporary session' : 'Saved automatically'}</span><button className="mobile-context-toggle" onClick={() => setContextOpen(true)}><BookOpen size={14}/> Context <span>{ready}</span></button></div>
        <div className="chat-scroll" aria-live="polite" aria-busy={sending || loadingMessages}>
          {initializing || loadingMessages ? <div className="loading-view"><LoaderCircle className="spin" size={25}/><p>Opening your workspace…</p></div> : !messages.length && !sending ? <div className="welcome"><div className="welcome-symbol"><Sparkles size={30}/><span/></div><span className="welcome-tag">FROM DATA TO DIRECTION</span><h2>What will you create next?</h2><p>Find what works. Understand why.<br/>Make your next idea a more informed one.</p><div className="starter-grid">{starters.map(starter => <button key={starter.label} className="starter" onClick={() => { setDraft(starter.text); input.current?.focus(); }}><starter.icon size={19}/><strong>{starter.label}</strong><span>{starter.text}</span><small>{starter.tag}<ChevronRight size={13}/></small></button>)}</div><div className="welcome-hint"><BookOpen size={15}/><span>Start by uploading a brand guide, or ask about your ad data.</span></div></div> : <div className="message-list">{messages.map(message => <article key={message.id} className={`message ${message.role === 'user' ? 'user-message' : 'assistant-message'}`}><div className={`message-avatar ${message.role === 'user' ? 'user-avatar' : ''}`}>{message.role === 'user' ? 'You' : <Sparkles size={17}/>}</div><div className="message-body"><div className="message-header"><strong>{message.role === 'user' ? 'You' : 'Creative Copilot'}</strong><time>{new Date(message.created_at).toLocaleTimeString('en', { hour: '2-digit', minute: '2-digit' })}</time></div><div className="markdown"><ReactMarkdown remarkPlugins={[remarkGfm]}>{message.content}</ReactMarkdown></div>{!!message.ads?.length && <div className="result-table"><div className="result-label"><BarChart3 size={14}/> Calculated from stored ad data</div><AdTable ads={message.ads}/></div>}{!!message.citations?.length && <SourceList citations={message.citations}/>} {message.trace_id && <button className="message-trace" onClick={() => void openTrace(message.trace_id)}><Activity size={13}/> Inspect this answer</button>}</div></article>)}{sending && <><article className="message user-message"><div className="message-avatar user-avatar">You</div><div className="message-body"><div className="message-header"><strong>You</strong></div><p>{pendingMessage}</p></div></article><article className="message assistant-message"><div className="message-avatar"><Sparkles size={17}/></div><div className="thinking"><span/><span/><span/><small>Finding the right evidence…</small></div></article></>}</div>}<div ref={scrollEnd}/>
        </div>
        <div className="composer-wrap">{processing && <div className="processing-hint"><LoaderCircle size={14} className="spin"/> Your document is processing. Wait for “Ready” before asking about it.</div>}<form className={`composer ${sending ? 'is-busy' : ''}`} onSubmit={event => { event.preventDefault(); void sendMessage(); }}><textarea ref={input} aria-label="Message Copilot" placeholder="Ask about your campaigns, creative, or brand…" rows={2} value={draft} maxLength={8000} disabled={sending || initializing} onChange={event => setDraft(event.target.value)} onKeyDown={event => { if (event.key === 'Enter' && !event.shiftKey) { event.preventDefault(); void sendMessage(); } }}/><div className="composer-bottom"><button type="button" className="attach-button" onClick={() => fileInput.current?.click()} disabled={uploading || !conversationId} aria-label="Upload a document"><Plus size={18}/><span>Add context</span></button><span className="composer-shortcut">Enter to send · Shift + Enter for a new line</span><button type="submit" className="send-button" aria-label="Send message" disabled={!draft.trim() || sending || !conversationId || loadingMessages}>{sending ? <LoaderCircle size={18} className="spin"/> : <Send size={17}/>}</button></div></form><p className="composer-note"><span>Answers grounded in your sources.</span><span>Reference date: {health?.reference_date || '—'}</span></p></div>
      </section>

      <>{contextOpen && <button className="context-scrim" aria-label="Close context" onClick={() => setContextOpen(false)}/>}<aside className={`context-panel ${contextOpen ? 'context-is-open' : ''}`}><div className="context-heading"><h2>Conversation context</h2><span className="context-count">{ready + 1}</span><button className="icon-button context-close" onClick={() => setContextOpen(false)} aria-label="Close conversation context"><X size={18}/></button></div><p className="context-intro">The knowledge behind your next answer.</p><div className="dataset-card"><div className="dataset-icon"><BarChart3 size={19}/></div><div><strong>Ad performance</strong><span>{health?.ads.count ?? '—'} synthetic ads · PKR</span></div><span className="check-circle"><Check size={12}/></span><div className="dataset-stat"><span>Blended ROAS</span><strong>{ratio(health?.ads.roas)}</strong></div><div className="dataset-stat"><span>Total purchases</span><strong>{money(health?.ads.purchases)}</strong></div><button onClick={() => { setTab('ads'); setContextOpen(false); }}>Explore ad library <ChevronRight size={14}/></button></div><div className="section-label"><span>YOUR DOCUMENTS</span><span>{uploads.length}</span></div><div className="upload-list" aria-live="polite">{uploads.map(file => <div className={`upload-item ${file.status === 'failed' ? 'upload-failed' : ''}`} key={file.id}><FileText size={19}/><div><strong title={file.filename}>{file.filename}</strong><span className={`upload-status ${file.status}`}>{file.status === 'ready' ? <Check size={12}/> : file.status === 'failed' ? <CircleAlert size={12}/> : <LoaderCircle size={12} className="spin"/>}{file.status === 'ready' ? `Ready${file.chunks_count ? ` · ${file.chunks_count} passages` : ''}` : file.status === 'failed' ? 'Processing failed' : file.status === 'queued' ? 'Waiting to process' : 'Processing…'}</span>{file.error && <p className="upload-error">{file.error}</p>}</div></div>)}</div><button className={`upload-zone ${dragging ? 'dragging' : ''}`} disabled={uploading || !conversationId} onClick={() => fileInput.current?.click()} onDragOver={event => { event.preventDefault(); setDragging(true); }} onDragLeave={() => setDragging(false)} onDrop={event => { event.preventDefault(); setDragging(false); void uploadFile(event.dataTransfer.files[0]); }}>{uploading ? <LoaderCircle className="spin" size={24}/> : <Upload size={24}/>}<strong>{uploading ? 'Uploading document…' : 'Add brand knowledge'}</strong><span>Drop a file here or click to browse</span><small>PDF or TXT · up to {uploadLimitMb} MB</small></button><div className="context-tip"><span><Sparkles size={16}/> A little context goes a long way</span><p>Upload a brand guide, campaign brief, or notes. Copilot will cite the passages it uses.</p></div><div className="conversation-cost"><div><Activity size={15}/><span>Conversation cost</span></div><strong>{cost(totalCost)}</strong><small>Estimated model usage · USD</small></div></aside></></div>}
      <input ref={fileInput} className="file-input" type="file" accept=".pdf,.txt,application/pdf,text/plain" aria-label="Choose PDF or text file" onChange={event => void uploadFile(event.target.files?.[0])}/>
    </main>

    {traceOpen && <div className="modal-backdrop" onClick={event => { if (event.target === event.currentTarget) setTraceOpen(false); }}><section className="trace-modal" id="trace-dialog" role="dialog" aria-modal="true" aria-labelledby="trace-title"><header><div><span className="eyebrow">OBSERVABILITY</span><h2 id="trace-title">Follow the evidence.</h2><p>Inspect the tools, model calls, and decisions behind each answer.</p></div><button className="icon-button" onClick={() => setTraceOpen(false)} aria-label="Close trace inspector"><X size={21}/></button></header><div className="trace-modal-body"><nav className="trace-list" aria-label="Conversation traces">{traces.map((trace, index) => <button key={trace.trace_id || trace.id} className={selectedTrace?.trace_id === trace.trace_id ? 'selected' : ''} onClick={() => void openTrace(trace.trace_id || trace.id)}><span className="trace-list-icon">{trace.error ? <CircleAlert size={17}/> : <Activity size={17}/>}</span><span><strong>{trace.name || `Trace ${traces.length - index}`}</strong><small>{duration(trace.latency_ms)} · {cost(trace.cost_usd)}</small></span><ChevronRight size={14}/></button>)}{!traces.length && <div className="trace-empty"><Activity size={26}/><p>Your chat and upload traces will appear here.</p></div>}</nav><div className="trace-detail">{traceLoading ? <div className="loading-view"><LoaderCircle className="spin" size={25}/><p>Loading trace…</p></div> : traceError ? <div className="notice error" role="alert">{traceError}</div> : selectedTrace ? <><div className="trace-stats"><div><span>Latency</span><strong>{duration(selectedTrace.latency_ms)}</strong></div><div><span>Input tokens</span><strong>{money(selectedTrace.input_tokens)}</strong></div><div><span>Output tokens</span><strong>{money(selectedTrace.output_tokens)}</strong></div><div><span>Est. cost</span><strong>{cost(selectedTrace.cost_usd)}</strong></div></div><p className="trace-id">Trace {selectedTrace.trace_id}</p><div className="span-list">{selectedTrace.spans.map(span => <div key={span.id} className={`span ${span.error ? 'span-error' : ''} ${span.parent_id ? 'span-child' : ''}`}><button aria-label={`${span.kind} ${span.name} ${duration(span.latency_ms)}`} aria-expanded={expandedSpan === span.id} onClick={() => setExpandedSpan(expandedSpan === span.id ? '' : span.id)}><ChevronRight className={expandedSpan === span.id ? 'rotate' : ''} size={16}/><span className={`span-kind ${span.kind}`}>{span.kind}</span><strong>{span.name}</strong><span className="span-timing">{duration(span.latency_ms)}</span></button>{expandedSpan === span.id && <div className="span-content">{span.error && <div className="span-error-message">{span.error}</div>}<div className="span-usage">{span.input_tokens || 0} input · {span.output_tokens || 0} output tokens · {cost(span.cost_usd)}</div><h4>Inputs</h4><pre>{JSON.stringify(span.inputs, null, 2)}</pre><h4>Outputs</h4><pre>{JSON.stringify(span.outputs, null, 2)}</pre></div>}</div>)}</div></> : <div className="trace-empty"><Activity size={35}/><h3>Every answer has a story.</h3><p>Select a trace to inspect its execution, evidence, and cost.</p></div>}</div></div><footer><Clock3 size={14}/> {health?.storage_mode === 'ephemeral' ? 'Preview traces are temporary and may reset.' : 'Traces are stored locally with your conversation.'}</footer></section></div>}
  </div>;
}

