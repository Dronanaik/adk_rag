/* ============================================================
   API utility layer — all calls to the FastAPI backend
   Base URL is proxied through Vite (/api → http://localhost:8000)
   ============================================================ */

import { reportClientError } from './utils/logger'

const BASE_URL = import.meta.env.VITE_API_URL || '/api'
const TOKEN_STORAGE_KEY = 'adk_rag_auth_token'
const USER_STORAGE_KEY = 'adk_rag_user'

export function getStoredAuth() {
  try {
    const token = localStorage.getItem(TOKEN_STORAGE_KEY)
    const userRaw = localStorage.getItem(USER_STORAGE_KEY)
    const user = userRaw ? JSON.parse(userRaw) : null
    if (token && user && user.email) {
      return { token, user }
    }
  } catch (err) {
    // Ignore malformed localStorage state
    void err
  }
  return { token: null, user: null }
}

export function setStoredAuth(token, user) {
  try {
    localStorage.setItem(TOKEN_STORAGE_KEY, token)
    localStorage.setItem(USER_STORAGE_KEY, JSON.stringify(user))
  } catch (err) {
    // Ignore storage quota errors
    void err
  }
}

export function clearStoredAuth() {
  try {
    localStorage.removeItem(TOKEN_STORAGE_KEY)
    localStorage.removeItem(USER_STORAGE_KEY)
  } catch (err) {
    // Ignore storage errors
    void err
  }
}

/**
 * Shared fetch wrapper with Bearer JWT token + user-id header injection.
 */
async function apiFetch(path, options = {}, userId = null) {
  const { token } = getStoredAuth()
  const headers = {
    ...(options.headers || {}),
  }

  if (token) {
    headers['Authorization'] = `Bearer ${token}`
  }

  if (userId) {
    headers['x-user-id'] = userId
  }

  let response
  try {
    response = await fetch(`${BASE_URL}${path}`, {
      ...options,
      headers,
    })
  } catch (err) {
    if (!path.startsWith('/logs/client')) {
      reportClientError('apiFetch.network', err?.message || `Network failure on ${path}`, {
        stack: err?.stack,
        extra: { path, method: options.method || 'GET' },
      })
    }
    throw err
  }

  const requestId = response.headers.get('X-Request-ID') || undefined

  if (!response.ok) {
    let detail = `HTTP ${response.status}`
    try {
      const body = await response.json()
      detail = body.detail || detail
    } catch (err) {
      // Fallback to HTTP status code when response body is not JSON
      void err
    }
    if (!path.startsWith('/logs/client')) {
      reportClientError('apiFetch.http', `${options.method || 'GET'} ${path} -> ${response.status}: ${detail}`, {
        requestId,
        extra: { path, method: options.method || 'GET', status: response.status },
      })
    }
    throw new Error(detail)
  }

  return response.json()
}

// ---------------------------------------------------------------------------
// Authentication (Neon PostgreSQL)
// ---------------------------------------------------------------------------

export async function signUp(fullName, email, password) {
  const data = await apiFetch('/auth/signup', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      full_name: fullName,
      email,
      password,
    }),
  })
  if (data.access_token && data.user) {
    setStoredAuth(data.access_token, data.user)
  }
  return data
}

export async function signIn(email, password) {
  const data = await apiFetch('/auth/login', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      email,
      password,
    }),
  })
  if (data.access_token && data.user) {
    setStoredAuth(data.access_token, data.user)
  }
  return data
}

export async function fetchCurrentUser() {
  return apiFetch('/auth/me')
}

// ---------------------------------------------------------------------------
// Health
// ---------------------------------------------------------------------------

export async function checkHealth() {
  return apiFetch('/health')
}

// ---------------------------------------------------------------------------
// Ingest status
// ---------------------------------------------------------------------------

export async function getIngestStatus() {
  return apiFetch('/ingest/status')
}

export async function getIngestProgress(userId) {
  return apiFetch('/ingest/progress', {}, userId)
}

// ---------------------------------------------------------------------------
// Documents
// ---------------------------------------------------------------------------

export async function listDocuments(userId) {
  return apiFetch('/documents', {}, userId)
}

export async function getDocumentPreview(documentId, userId) {
  return apiFetch(`/documents/${encodeURIComponent(documentId)}/preview`, {}, userId)
}

export async function previewRawFile(file, userId) {
  const formData = new FormData()
  formData.append('file', file)

  return apiFetch(
    '/documents/preview-raw',
    {
      method: 'POST',
      body: formData,
    },
    userId
  )
}

export async function uploadDocument(file, userId, { docIndex = 1, totalDocs = 1 } = {}) {
  const formData = new FormData()
  formData.append('file', file)

  return apiFetch(
    `/documents/upload?doc_index=${encodeURIComponent(docIndex)}&total_docs=${encodeURIComponent(totalDocs)}`,
    {
      method: 'POST',
      body: formData,
    },
    userId
  )
}

export async function deleteDocument(documentId, userId) {
  return apiFetch(
    `/documents/${documentId}`,
    { method: 'DELETE' },
    userId
  )
}

export async function deleteAllDocuments(userId) {
  return apiFetch(
    '/documents',
    { method: 'DELETE' },
    userId
  )
}

// ---------------------------------------------------------------------------
// Knowledge Graph (Neo4j)
// ---------------------------------------------------------------------------

export async function getKnowledgeGraph(userId, query = '') {
  const qs = query ? `?q=${encodeURIComponent(query)}` : ''
  return apiFetch(`/graph${qs}`, {}, userId)
}

export async function getEntityRelationships(entityName, userId) {
  return apiFetch(`/graph/entity/${encodeURIComponent(entityName)}`, {}, userId)
}

// ---------------------------------------------------------------------------
// Chat
// ---------------------------------------------------------------------------

export async function sendMessage(query, userId, sessionId = null) {
  return apiFetch(
    '/chat',
    {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ query, session_id: sessionId }),
    },
    userId
  )
}

export async function listChatSessions(userId) {
  return apiFetch('/chat/sessions', {}, userId)
}

export async function getChatSessionMessages(sessionId, userId) {
  return apiFetch(`/chat/sessions/${encodeURIComponent(sessionId)}/messages`, {}, userId)
}

export async function deleteChatSession(sessionId, userId) {
  return apiFetch(
    `/chat/sessions/${encodeURIComponent(sessionId)}`,
    { method: 'DELETE' },
    userId
  )
}

// ---------------------------------------------------------------------------
// Long-Term Agent Memory (Neon PostgreSQL + pgvector)
// ---------------------------------------------------------------------------

export async function listMemories(userId) {
  return apiFetch('/memories', {}, userId)
}

export async function addMemory(content, memoryType = 'preference', userId) {
  return apiFetch(
    '/memories',
    {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ content, memory_type: memoryType }),
    },
    userId
  )
}

export async function deleteMemory(memoryId, userId) {
  return apiFetch(
    `/memories/${encodeURIComponent(memoryId)}`,
    { method: 'DELETE' },
    userId
  )
}

export async function clearAllMemories(userId) {
  return apiFetch('/memories', { method: 'DELETE' }, userId)
}

// ---------------------------------------------------------------------------
// Environment & Connection Settings
// ---------------------------------------------------------------------------

export async function getEnvSettings() {
  return apiFetch('/settings/env')
}

export async function updateEnvSettings(values, persistToEnv = false) {
  return apiFetch('/settings/env', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      values,
      persist_to_env: Boolean(persistToEnv),
    }),
  })
}

export async function resetEnvSettings() {
  return apiFetch('/settings/env/reset', {
    method: 'POST',
  })
}

// ---------------------------------------------------------------------------
// RAG Evaluation & LangSmith Observability
// ---------------------------------------------------------------------------

export async function generateEvalDataset(userId, numQuestions = 5) {
  return apiFetch(
    '/evals/generate-dataset',
    {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ num_questions: numQuestions }),
    },
    userId
  )
}

export async function runEvaluation(payload, userId) {
  return apiFetch(
    '/evals/run',
    {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    },
    userId
  )
}

export async function getEvalRuns(userId) {
  return apiFetch('/evals/runs', {}, userId)
}

export async function fetchExtractionPageBlob(documentId, pageNum) {
  const { token } = getStoredAuth()
  const headers = {}
  if (token) {
    headers.Authorization = `Bearer ${token}`
  }

  const response = await fetch(
    `${BASE_URL}/ingest/preview/page/${encodeURIComponent(documentId)}/${pageNum}`,
    { headers }
  )
  if (!response.ok) {
    throw new Error(`HTTP ${response.status}`)
  }
  const blob = await response.blob()
  return URL.createObjectURL(blob)
}
