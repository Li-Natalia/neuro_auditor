import { create } from 'zustand'
import { chatApi } from '../../api/chatApi'
import type { ChatArtifact, ChatMessage, ChatMode, ChatSession } from '../../types/chat.types'
import { downloadBlob, extractErrorMessage } from '../../utils/helpers'

function makeId(): string {
  return Date.now().toString(36) + Math.random().toString(36).slice(2, 8)
}

function upsertSession(sessions: ChatSession[], updated: ChatSession): ChatSession[] {
  const exists = sessions.some((s) => s.id === updated.id)
  if (!exists) return [updated, ...sessions]
  return sessions.map((s) => (s.id === updated.id ? updated : s))
}

interface ChatState {
  sessions: ChatSession[]
  activeSession: ChatSession | null
  isStreaming: boolean
  downloadingFileId: string | null
  error: string | null
  mode: ChatMode
  codeInterpreterAvailable: boolean
  fetchSessions: () => Promise<void>
  fetchCapabilities: () => Promise<void>
  setMode: (mode: ChatMode) => void
  startNewSession: (documentId?: number | null) => void
  selectSession: (id: string) => void
  sendMessage: (content: string, documentId?: number | null) => Promise<void>
  retryMessage: (messageId: string, documentId?: number | null) => Promise<void>
  dismissFailedMessage: (messageId: string) => void
  downloadArtifact: (artifact: ChatArtifact) => Promise<void>
  clearError: () => void
}

export const useChatStore = create<ChatState>((set, get) => ({
  sessions: [],
  activeSession: null,
  isStreaming: false,
  downloadingFileId: null,
  error: null,
  mode: 'auto',
  codeInterpreterAvailable: false,

  async fetchSessions() {
    try {
      const sessions = await chatApi.listSessions()
      set({ sessions })
    } catch (e) {
      set({ error: await extractErrorMessage(e) })
    }
  },

  async fetchCapabilities() {
    try {
      const caps = await chatApi.getCapabilities()
      set({ codeInterpreterAvailable: caps.codeInterpreter === true })
    } catch {
      // Best-effort probe: if it fails the mode toggle stays hidden and every
      // request keeps going out in plain "context" mode.
      set({ codeInterpreterAvailable: false })
    }
  },

  setMode(mode) {
    set({ mode })
  },

  startNewSession(documentId) {
    const session: ChatSession = {
      id: makeId(),
      title: 'Новая сессия',
      documentId: documentId ?? null,
      createdAt: new Date().toISOString(),
      messages: [],
    }
    set({ activeSession: session, error: null })
  },

  selectSession(id) {
    const session = get().sessions.find((s) => s.id === id) || null
    set({ activeSession: session, error: null })
  },

  async sendMessage(content, documentId) {
    if (!content.trim()) return
    const normalizedDocumentId: number | null = documentId ?? null
    set({ isStreaming: true, error: null })

    let session = get().activeSession
    if (!session) {
      session = {
        id: makeId(),
        title: content.trim().slice(0, 40),
        documentId: normalizedDocumentId,
        createdAt: new Date().toISOString(),
        messages: [],
      }
      set({ activeSession: session })
    }

    const targetSessionId = session.id
    const userMsg: ChatMessage = {
      id: makeId(),
      role: 'user',
      content,
      createdAt: new Date().toISOString(),
      status: 'sent',
    }
    const sessionWithUserMsg: ChatSession = {
      ...session,
      documentId: normalizedDocumentId,
      messages: [...session.messages, userMsg],
    }

    set((s) => ({
      activeSession:
        s.activeSession?.id === targetSessionId
          ? {
              ...s.activeSession,
              documentId: normalizedDocumentId,
              messages: [...s.activeSession.messages, userMsg],
            }
          : s.activeSession,
      sessions: s.sessions.map((item) =>
        item.id === targetSessionId
          ? {
              ...item,
              documentId: normalizedDocumentId,
              messages: [...item.messages, userMsg],
            }
          : item,
      ),
    }))

    // Keep 'auto' intact even without a document so file/chart requests return an explicit 422.
    const { mode: selectedMode, codeInterpreterAvailable } = get()
    const mode: ChatMode = codeInterpreterAvailable ? selectedMode : 'context'

    try {
      const res = await chatApi.ask({
        message: content,
        documentId: normalizedDocumentId,
        sessionId: targetSessionId,
        mode,
      })
      const artifacts = res.artifacts ?? []
      const assistantMsg: ChatMessage = {
        id: makeId(),
        role: 'assistant',
        content: res.answer,
        createdAt: new Date().toISOString(),
        mode: res.mode,
        // Code Interpreter outputs: rendered as download buttons under the answer.
        artifacts: artifacts.length > 0 ? artifacts : undefined,
        status: 'sent',
      }
      set((s) => {
        const isStillActive = s.activeSession?.id === targetSessionId
        const baseSession =
          (isStillActive && s.activeSession) ||
          s.sessions.find((item) => item.id === targetSessionId) ||
          sessionWithUserMsg
        const updatedSession: ChatSession = {
          ...baseSession,
          id: res.sessionId || baseSession.id,
          title:
            baseSession.title === 'Новая сессия'
              ? content.trim().slice(0, 40)
              : baseSession.title,
          documentId: normalizedDocumentId,
          messages: [...baseSession.messages, assistantMsg],
        }
        const cleanedSessions =
          updatedSession.id !== targetSessionId
            ? s.sessions.filter((item) => item.id !== targetSessionId)
            : s.sessions
        return {
          activeSession: isStillActive ? updatedSession : s.activeSession,
          sessions: upsertSession(cleanedSessions, updatedSession),
          isStreaming: false,
        }
      })
    } catch (e) {
      const message = await extractErrorMessage(e, 'Не удалось отправить сообщение')
      set((s) => {
        const markFailed = (sess: ChatSession): ChatSession => ({
          ...sess,
          messages: sess.messages.map((msg) =>
            msg.id === userMsg.id
              ? { ...msg, status: 'failed' as const, errorMessage: message }
              : msg,
          ),
        })
        const isStillActive = s.activeSession?.id === targetSessionId
        return {
          activeSession:
            isStillActive && s.activeSession ? markFailed(s.activeSession) : s.activeSession,
          sessions: s.sessions.map((item) =>
            item.id === targetSessionId ? markFailed(item) : item,
          ),
          isStreaming: false,
          error: isStillActive ? message : s.error,
        }
      })
    }
  },

  async retryMessage(messageId, documentId) {
    const session = get().activeSession
    if (!session || get().isStreaming) return
    const failedMsg = session.messages.find((m) => m.id === messageId && m.status === 'failed')
    if (!failedMsg) return

    const targetSessionId = session.id
    set((s) => {
      const withoutFailed = (sess: ChatSession): ChatSession => ({
        ...sess,
        messages: sess.messages.filter((m) => m.id !== messageId),
      })
      return {
        activeSession:
          s.activeSession?.id === targetSessionId
            ? withoutFailed(s.activeSession)
            : s.activeSession,
        sessions: s.sessions.map((item) =>
          item.id === targetSessionId ? withoutFailed(item) : item,
        ),
        error: null,
      }
    })

    const resolvedDocumentId = documentId === undefined ? (session.documentId ?? null) : documentId
    await get().sendMessage(failedMsg.content, resolvedDocumentId)
  },

  dismissFailedMessage(messageId) {
    set((s) => {
      const targetSessionId = s.activeSession?.id
      const dropFailed = (sess: ChatSession): ChatSession => ({
        ...sess,
        messages: sess.messages.filter(
          (m) => !(m.id === messageId && m.status === 'failed'),
        ),
      })
      return {
        activeSession: s.activeSession ? dropFailed(s.activeSession) : s.activeSession,
        sessions: targetSessionId
          ? s.sessions.map((item) => (item.id === targetSessionId ? dropFailed(item) : item))
          : s.sessions,
      }
    })
  },

  async downloadArtifact(artifact) {
    set({ error: null, downloadingFileId: artifact.fileId })
    try {
      const blob = await chatApi.downloadArtifact(artifact.fileId)
      downloadBlob(blob, artifact.filename)
    } catch (e) {
      const message = await extractErrorMessage(e, 'Не удалось скачать файл')
      set({ error: message })
    } finally {
      set({ downloadingFileId: null })
    }
  },

  clearError() {
    set({ error: null })
  },
}))
