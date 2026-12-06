import React, { useEffect, useRef, useState } from 'react';
import { AnimatePresence, motion } from 'framer-motion';
import {
  ArrowRight, Bot, BrainCircuit, Check, ChevronDown, ChevronRight, Clock3,
  Files, FileText, History, LoaderCircle, LockKeyhole, LogOut, Mail,
  MessageCircle, Plus, Search, Send, ShieldCheck, Sparkles, UploadCloud,
  UserRound, X,
} from 'lucide-react';
import {
  askQuestion, getCurrentUser, getDocuments, getHistory, loginUser,
  logoutUser, registerUser, uploadDocument,
} from './api';

const rise = {
  hidden: { opacity: 0, y: 18 },
  show: { opacity: 1, y: 0, transition: { duration: 0.4 } },
};

function AuthScreen({ onAuthenticated }) {
  const [mode, setMode] = useState('login');
  const [fullName, setFullName] = useState('');
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [confirmPassword, setConfirmPassword] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const isRegister = mode === 'register';

  async function submit(event) {
    event.preventDefault();
    setError('');
    if (isRegister && password !== confirmPassword) {
      setError('Passwords do not match.');
      return;
    }
    if (password.length < 8) {
      setError('Password must contain at least 8 characters.');
      return;
    }
    setBusy(true);
    try {
      const user = isRegister
        ? await registerUser({ full_name: fullName.trim(), email: email.trim(), password })
        : await loginUser({ email: email.trim(), password });
      onAuthenticated(user);
    } catch (err) {
      setError(err.response?.data?.detail || err.response?.data?.message || 'Authentication failed. Please check your details and try again.');
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="auth-shell">
      <div className="glow g1" /><div className="glow g2" />
      <motion.div className="auth-card" initial={{ opacity: 0, y: 22 }} animate={{ opacity: 1, y: 0 }} transition={{ duration: 0.45 }}>
        <div className="auth-brand">
          <div className="brand-icon"><BrainCircuit size={23} /></div>
          <div><b>DocuMind <i>AI</i></b><small>DOCUMENT INTELLIGENCE</small></div>
        </div>
        <div className="auth-orb"><motion.div animate={{ rotate: 360 }} transition={{ duration: 24, repeat: Infinity, ease: 'linear' }} /><BrainCircuit size={30} /></div>
        <div className="eyebrow">YOUR DOCUMENTS. YOUR KNOWLEDGE.</div>
        <h1>{isRegister ? 'Create your account' : 'Welcome back'}</h1>
        <p className="auth-subtitle">{isRegister ? 'Set up your workspace and start exploring your documents.' : 'Sign in to continue to your document workspace.'}</p>
        <form className="auth-form" onSubmit={submit}>
          {isRegister && (
            <label className="auth-field"><span>Full name</span><div><UserRound size={17} /><input value={fullName} onChange={(e) => setFullName(e.target.value)} placeholder="Enter your name" autoComplete="name" required /></div></label>
          )}
          <label className="auth-field"><span>Email address</span><div><Mail size={17} /><input type="email" value={email} onChange={(e) => setEmail(e.target.value)} placeholder="you@example.com" autoComplete="email" required /></div></label>
          <label className="auth-field"><span>Password</span><div><LockKeyhole size={17} /><input type="password" value={password} onChange={(e) => setPassword(e.target.value)} placeholder="At least 8 characters" autoComplete={isRegister ? 'new-password' : 'current-password'} minLength={8} required /></div></label>
          {isRegister && (
            <label className="auth-field"><span>Confirm password</span><div><LockKeyhole size={17} /><input type="password" value={confirmPassword} onChange={(e) => setConfirmPassword(e.target.value)} placeholder="Re-enter password" autoComplete="new-password" minLength={8} required /></div></label>
          )}
          {error && <div className="auth-error">{error}</div>}
          <button className="auth-submit" type="submit" disabled={busy}>
            {busy ? <LoaderCircle className="spin" size={17} /> : null}
            {busy ? 'Please wait...' : isRegister ? 'Create account' : 'Sign in'}
            {!busy && <ArrowRight size={17} />}
          </button>
        </form>
        <div className="auth-switch">
          {isRegister ? 'Already have an account?' : "Don't have an account?"}
          <button onClick={() => { setMode(isRegister ? 'login' : 'register'); setError(''); }}> {isRegister ? 'Sign in' : 'Create account'}</button>
        </div>
        <div className="auth-security"><ShieldCheck size={14} /> Your documents are private to your workspace.</div>
        {(import.meta.env.VITE_USE_MOCK_DATA ?? 'true') === 'true' && (
          <div className="demo-note">Preview mode: create a demo account or sign in with any email and an 8+ character password. This is not real authentication.</div>
        )}
      </motion.div>
    </div>
  );
}

export default function App() {
  const [authLoading, setAuthLoading] = useState(true);
  const [user, setUser] = useState(null);
  const [docs, setDocs] = useState([]);
  const [history, setHistory] = useState([]);
  const [messages, setMessages] = useState([]);
  const [question, setQuestion] = useState('');
  const [selected, setSelected] = useState([]);
  const [uploading, setUploading] = useState(false);
  const [thinking, setThinking] = useState(false);
  const [tab, setTab] = useState('chat');
  const [search, setSearch] = useState('');
  const [notice, setNotice] = useState('');
  const fileRef = useRef(null);
  const bottomRef = useRef(null);

  async function refreshWorkspace() {
    try {
      const [documents, chats] = await Promise.all([getDocuments(), getHistory()]);
      setDocs(documents);
      setHistory(chats);
    } catch (err) {
      if (err.response?.status === 401) {
        setUser(null);
        setNotice('Your session has expired. Please sign in again.');
      } else {
        setNotice('Could not load workspace data. Check the backend connection.');
      }
    }
  }

  useEffect(() => {
    let active = true;
    getCurrentUser()
      .then((currentUser) => {
        if (!active) return;
        setUser(currentUser || null);
        if (currentUser) refreshWorkspace();
      })
      .catch(() => {
        if (active) setUser(null);
      })
      .finally(() => {
        if (active) setAuthLoading(false);
      });
    return () => { active = false; };
  }, []);

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: 'smooth' });
  }, [messages, thinking]);

  function onAuthenticated(authenticatedUser) {
    setUser(authenticatedUser);
    setNotice('Signed in successfully.');
    refreshWorkspace();
  }

  async function handleLogout() {
    try {
      await logoutUser();
    } catch (err) {
      setNotice(err.response?.data?.detail || 'Logout request failed. Check the backend connection.');
      return;
    }
    setUser(null);
    setDocs([]);
    setHistory([]);
    setMessages([]);
    setSelected([]);
    setTab('chat');
    setNotice('You have signed out.');
  }

  async function onUpload(event) {
    const file = event.target.files?.[0];
    if (!file) return;
    if (!['.pdf', '.docx', '.txt'].some((ext) => file.name.toLowerCase().endsWith(ext))) {
      setNotice('Select a PDF, DOCX or TXT file.');
      event.target.value = '';
      return;
    }
    setUploading(true);
    try {
      const result = await uploadDocument(file);
      setNotice(result.message || `${file.name} uploaded; processing started.`);
      await refreshWorkspace();
    } catch (err) {
      setNotice(err.response?.data?.detail || 'Upload failed.');
    } finally {
      setUploading(false);
      event.target.value = '';
    }
  }

  async function send(value = question) {
    const cleaned = value.trim();
    if (!cleaned || thinking) return;
    setMessages((old) => [...old, { role: 'user', content: cleaned }]);
    setQuestion('');
    setThinking(true);
    try {
      const result = await askQuestion(cleaned, selected);
      setMessages((old) => [...old, {
        role: 'assistant',
        content: result.answer || 'I could not find an answer in the selected documents.',
        citations: result.citations || [],
        notFound: Boolean(result.not_found),
      }]);
    } catch (err) {
      setMessages((old) => [...old, {
        role: 'assistant',
        content: err.response?.data?.detail || 'Unable to reach the assistant. Check the backend connection.',
        citations: [],
      }]);
    } finally {
      setThinking(false);
    }
  }

  const toggle = (id) => setSelected((old) => old.includes(id) ? old.filter((item) => item !== id) : [...old, id]);
  const filtered = docs.filter((doc) => doc.filename.toLowerCase().includes(search.toLowerCase()));

  if (authLoading) {
    return <div className="auth-loading"><LoaderCircle className="spin" size={30} /> Checking your session...</div>;
  }
  if (!user) return <AuthScreen onAuthenticated={onAuthenticated} />;

  return (
    <div className="shell">
      <div className="glow g1" /><div className="glow g2" />
      <aside className="sidebar">
        <div className="brand"><div className="brand-icon"><BrainCircuit /></div><div><b>DocuMind <i>AI</i></b><small>DOCUMENT INTELLIGENCE</small></div></div>
        <button className="newchat" onClick={() => { setMessages([]); setTab('chat'); }}><Plus size={17} /> New conversation</button>
        <label className="navlabel">WORKSPACE</label>
        <button className={tab === 'chat' ? 'nav active' : 'nav'} onClick={() => setTab('chat')}><MessageCircle /> AI Assistant</button>
        <button className={tab === 'documents' ? 'nav active' : 'nav'} onClick={() => setTab('documents')}><Files /> My documents <span>{docs.length}</span></button>
        <button className={tab === 'history' ? 'nav active' : 'nav'} onClick={() => setTab('history')}><History /> Chat history</button>
        <div className="side-line" /><label className="navlabel">RECENT DOCUMENTS</label>
        {docs.slice(0, 4).map((doc) => <button className="recent" key={doc.id} onClick={() => { toggle(doc.id); setTab('chat'); }}><FileText size={15} /><span>{doc.filename}</span></button>)}
        <div className="sidebottom">
          <div className="privacy"><ShieldCheck size={15} /> Your workspace is private</div>
          <div className="user"><div className="avatar">{(user.full_name || user.email || 'U').slice(0, 1).toUpperCase()}</div><div><b>{user.full_name || 'User'}</b><small>{user.email}</small></div><button className="logout-button" onClick={handleLogout} title="Log out"><LogOut size={16} /></button></div>
        </div>
      </aside>

      <main className="main">
        <header className="topbar"><div>Workspace <ChevronRight size={13} /> <b>{tab === 'chat' ? 'AI Assistant' : tab === 'documents' ? 'My documents' : 'Chat history'}</b></div><span className="ready"><i /> Signed in <em>{(user.full_name || user.email || 'U').slice(0, 1).toUpperCase()}</em></span></header>
        <AnimatePresence mode="wait">
          {tab === 'chat' && (
            <motion.section key="chat" className="content chat" initial="hidden" animate="show" exit={{ opacity: 0, y: -8 }} variants={rise}>
              <div className="hero">
                <motion.div className="orbit o1" animate={{ rotate: 360 }} transition={{ duration: 28, repeat: Infinity, ease: 'linear' }} />
                <motion.div className="orbit o2" animate={{ rotate: -360 }} transition={{ duration: 36, repeat: Infinity, ease: 'linear' }} />
                <motion.div className="heroicon" animate={{ y: [0, -7, 0], boxShadow: ['0 0 25px #4d8cff30', '0 0 48px #8b5cf660', '0 0 25px #4d8cff30'] }} transition={{ duration: 3, repeat: Infinity }}><BrainCircuit size={32} /></motion.div>
                <div className="eyebrow"><Sparkles size={13} /> YOUR AI DOCUMENT COMPANION</div>
                <h1>Knowledge is just a<br /><span>question away.</span></h1>
                <p>Upload your documents, ask naturally, and get answers<br /> grounded in your files — with page-level sources.</p>
              </div>
              {messages.length === 0 ? (
                <div className="suggestions"><label className="navlabel">GET STARTED WITH A QUESTION</label><div className="suggestiongrid">
                  {[
                    ['Summarise my document', 'Give me a concise summary of the selected document.'],
                    ['Find key points', 'What are the most important points in this document?'],
                    ['Explain a topic', 'Explain the main concepts in simple language.'],
                    ['Compare documents', 'Compare the key ideas across my selected documents.'],
                  ].map(([title, prompt], index) => <motion.button key={title} className="suggestion" whileHover={{ y: -4, borderColor: '#739aff' }} onClick={() => send(prompt)}><span className={`sicon s${index}`}><Sparkles size={17} /></span><b>{title}</b><ChevronRight size={15} /></motion.button>)}
                </div></div>
              ) : (
                <div className="conversation">{messages.map((message, index) => (
                  <motion.div className="message" key={index} initial={{ opacity: 0, y: 10 }} animate={{ opacity: 1, y: 0 }}>
                    <div className="msgavatar">{message.role === 'user' ? 'U' : <Bot size={17} />}</div>
                    <div className="msgbody"><b>{message.role === 'user' ? 'You' : 'DocuMind AI'}</b><p>{message.content}</p>
                      {message.citations?.length > 0 && <div className="citations"><strong><ShieldCheck size={14} /> SOURCES FROM YOUR DOCUMENTS</strong>{message.citations.map((citation, i) => <div className="citation" key={i}><FileText size={15} /><div><b>{citation.filename || 'Source document'} · Page {citation.page ?? '—'}</b><small>{citation.snippet || 'Retrieved source passage'}</small></div></div>)}</div>}
                      {message.notFound && <small className="notfound">No supporting passage was found in selected documents.</small>}
                    </div>
                  </motion.div>
                ))}{thinking && <div className="message"><div className="msgavatar"><Bot size={17} /></div><div className="typing"><i /><i /><i /> Searching your documents</div></div>}<div ref={bottomRef} /></div>
              )}
              <div className="composerwrap"><div className="selected"><span>SEARCH IN</span>{docs.filter((doc) => selected.includes(doc.id)).map((doc) => <button key={doc.id} onClick={() => toggle(doc.id)}>{doc.filename}<X size={12} /></button>)}<button className="select" onClick={() => setTab('documents')}><Plus size={13} /> Select documents</button></div>
                <form className="composer" onSubmit={(event) => { event.preventDefault(); send(); }}><button type="button" className="attach" onClick={() => fileRef.current?.click()} title="Upload document"><UploadCloud size={19} /></button><input value={question} onChange={(event) => setQuestion(event.target.value)} placeholder="Ask anything about your documents..." /><button className="send" disabled={!question.trim() || thinking}><Send size={17} /></button></form>
                <div className="foot"><span><ShieldCheck size={12} /> Answers grounded in your selected sources</span><span>Press Enter to send</span></div>
              </div>
            </motion.section>
          )}
          {tab === 'documents' && (
            <motion.section key="docs" className="content page" initial="hidden" animate="show" exit={{ opacity: 0 }} variants={rise}>
              <div className="pagehead"><div><div className="eyebrow"><Files size={13} /> YOUR KNOWLEDGE BASE</div><h2>My documents</h2><p>Manage files and choose which sources the AI can search.</p></div><button className="primary" onClick={() => fileRef.current?.click()}><UploadCloud size={17} /> Upload document</button></div>
              <div className="toolbar"><div className="search"><Search size={16} /><input value={search} onChange={(event) => setSearch(event.target.value)} placeholder="Search documents..." /></div><span>{docs.length} files</span></div>
              <div className="docgrid">{filtered.map((doc) => <motion.div className="doccard" key={doc.id} whileHover={{ y: -4 }}><div className="doctop"><div className="pdf"><FileText size={22} /></div><span className={`status ${doc.status}`}>{doc.status === 'ready' ? <Check size={12} /> : <LoaderCircle size={12} />} {doc.status}</span></div><h3>{doc.filename}</h3><p>{doc.page_count || '—'} pages · Added recently</p><button className="use" onClick={() => { toggle(doc.id); setTab('chat'); }}>{selected.includes(doc.id) ? 'Selected for chat' : 'Use in chat'} <ChevronRight size={14} /></button></motion.div>)}
                <button className="uploadcard" onClick={() => fileRef.current?.click()}><Plus size={24} /><b>Add a new document</b><small>PDF, DOCX or TXT</small></button></div>
            </motion.section>
          )}
          {tab === 'history' && (
            <motion.section key="history" className="content page" initial="hidden" animate="show" exit={{ opacity: 0 }} variants={rise}>
              <div className="pagehead"><div><div className="eyebrow"><History size={13} /> YOUR ACTIVITY</div><h2>Chat history</h2><p>Return to previous document conversations.</p></div></div>
              <div className="historybox">{history.length === 0 ? <div className="empty"><Clock3 size={28} /><b>No saved conversations yet</b><span>Your conversations will appear here after history API integration.</span><button onClick={() => setTab('chat')}>Start a conversation <ChevronRight size={14} /></button></div> : history.map((item) => <div className="historyrow" key={item.id}><MessageCircle /><div><b>{item.title || item.first_question || 'Document conversation'}</b><small>{item.updated_at || 'Recent'}</small></div><ChevronRight /></div>)}</div>
            </motion.section>
          )}
        </AnimatePresence>
        {notice && <motion.div className="toast" initial={{ opacity: 0, y: 10 }} animate={{ opacity: 1, y: 0 }}>{notice}<button onClick={() => setNotice('')}><X size={15} /></button></motion.div>}
        {uploading && <div className="overlay"><div><LoaderCircle className="spin" size={28} /><b>Uploading your document</b><small>Preparing your file for processing...</small></div></div>}
      </main>
      <input ref={fileRef} hidden type="file" accept=".pdf,.docx,.txt" onChange={onUpload} />
    </div>
  );
}
