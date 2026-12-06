import axios from 'axios';

const http = axios.create({
  baseURL: import.meta.env.VITE_API_BASE_URL || 'http://localhost:8000',
  timeout: 60000,
  withCredentials: true,
});

// Mock authentication is only for trying the interface before Sweta's backend is ready.
// It does not create a real account or securely authenticate users.
const mock = (import.meta.env.VITE_USE_MOCK_DATA ?? 'true') === 'true';
const DEMO_SESSION_KEY = 'documind_demo_user';
const wait = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

function readDemoUser() {
  try {
    return JSON.parse(sessionStorage.getItem(DEMO_SESSION_KEY) || 'null');
  } catch {
    return null;
  }
}

export async function getCurrentUser() {
  if (mock) {
    await wait(200);
    return readDemoUser();
  }
  const { data } = await http.get('/api/auth/me');
  return data.user ?? data;
}

export async function loginUser({ email, password }) {
  if (mock) {
    await wait(450);
    const user = { id: 'demo-user', full_name: email.split('@')[0], email };
    sessionStorage.setItem(DEMO_SESSION_KEY, JSON.stringify(user));
    return user;
  }
  const { data } = await http.post('/api/auth/login', { email, password });
  return data.user ?? data;
}

export async function registerUser({ full_name, email, password }) {
  if (mock) {
    await wait(500);
    const user = { id: 'demo-user', full_name, email };
    sessionStorage.setItem(DEMO_SESSION_KEY, JSON.stringify(user));
    return user;
  }
  const { data } = await http.post('/api/auth/register', { full_name, email, password });
  return data.user ?? data;
}

export async function logoutUser() {
  if (mock) {
    await wait(150);
    sessionStorage.removeItem(DEMO_SESSION_KEY);
    return;
  }
  await http.post('/api/auth/logout');
}

export async function getDocuments() {
  if (mock) {
    await wait(250);
    return [
      { id: 'demo-1', filename: 'Project_Proposal.pdf', status: 'ready', page_count: 18 },
      { id: 'demo-2', filename: 'Research_Notes.pdf', status: 'processing', page_count: 0 },
    ];
  }
  const { data } = await http.get('/api/documents');
  return data.documents ?? data;
}

export async function uploadDocument(file) {
  if (mock) {
    await wait(700);
    return {
      id: `mock-${Date.now()}`,
      filename: file.name,
      status: 'processing',
      message: 'Preview upload simulated. Connect Sweta API to process real files.',
    };
  }
  const body = new FormData();
  body.append('file', file);
  const { data } = await http.post('/api/documents/upload', body);
  return data;
}

export async function askQuestion(question, documentIds = []) {
  if (mock) {
    await wait(850);
    return {
      answer: 'This is a preview answer. After integration, the RAG pipeline will retrieve relevant passages from your uploaded documents and answer using those sources only.',
      not_found: false,
      citations: [{
        document_id: 'demo-1',
        filename: 'Project_Proposal.pdf',
        page: 4,
        snippet: 'The project scope and implementation details are described in this section.',
      }],
    };
  }
  const { data } = await http.post('/api/chat', {
    question,
    document_ids: documentIds,
  });
  return data;
}

export async function getHistory() {
  if (mock) return [];
  const { data } = await http.get('/api/conversations');
  return data.conversations ?? data;
}
