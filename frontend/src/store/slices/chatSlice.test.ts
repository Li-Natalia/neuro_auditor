import { describe, it, expect, vi, beforeEach } from 'vitest'
import { chatApi } from '../../api/chatApi'
import { useChatStore } from './chatSlice'
import * as helpers from '../../utils/helpers'

vi.mock('../../api/chatApi', () => ({
  chatApi: {
    ask: vi.fn(),
    downloadArtifact: vi.fn(),
    getCapabilities: vi.fn(),
    listSessions: vi.fn(),
    getSession: vi.fn(),
    deleteSession: vi.fn(),
  },
}))

vi.mock('../../utils/helpers', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../../utils/helpers')>()
  return {
    ...actual,
    downloadBlob: vi.fn(),
  }
})

describe('chatSlice', () => {
  beforeEach(() => {
    useChatStore.setState({
      sessions: [],
      activeSession: null,
      isStreaming: false,
      downloadingFileId: null,
      error: null,
      mode: 'auto',
      codeInterpreterAvailable: true,
    })
  })

  it('sends explicit null documentId without downgrading auto mode and stores session in history', async () => {
    vi.mocked(chatApi.ask).mockResolvedValueOnce({
      answer: 'Ответ без контекста',
      sessionId: 'server-sess-1',
      mode: 'context',
    })

    await useChatStore.getState().sendMessage('Общий вопрос без документа')

    expect(chatApi.ask).toHaveBeenCalledWith(
      expect.objectContaining({
        message: 'Общий вопрос без документа',
        documentId: null,
        mode: 'auto',
      }),
    )

    const state = useChatStore.getState()
    expect(state.activeSession?.id).toBe('server-sess-1')
    expect(state.sessions).toHaveLength(1)
    expect(state.sessions[0]?.id).toBe('server-sess-1')
    expect(state.sessions[0]?.messages).toHaveLength(2)
  })

  it('does not leak reply into a newly selected session if switched mid-request', async () => {
    let resolveAsk: ((value: { answer: string; sessionId: string; mode: 'context' }) => void) | undefined
    vi.mocked(chatApi.ask).mockImplementationOnce(
      () =>
        new Promise((resolve) => {
          resolveAsk = resolve
        }),
    )

    useChatStore.getState().startNewSession(1)
    const pending = useChatStore.getState().sendMessage('Долгий вопрос', 1)

    useChatStore.getState().startNewSession(2)
    const secondSessionId = useChatStore.getState().activeSession?.id

    resolveAsk?.({
      answer: 'Ответ для первой сессии',
      sessionId: 'first-persisted',
      mode: 'context',
    })
    await pending

    const state = useChatStore.getState()
    expect(state.activeSession?.id).toBe(secondSessionId)
    expect(state.activeSession?.messages).toHaveLength(0)
    expect(state.sessions.find((s) => s.id === 'first-persisted')?.messages).toHaveLength(2)
  })

  it('marks user message as failed and sets friendly timeout error', async () => {
    vi.mocked(chatApi.ask).mockRejectedValueOnce({
      code: 'ECONNABORTED',
      message: 'timeout of 330000ms exceeded',
    })

    await useChatStore.getState().sendMessage('Рассчитай баланс', 42)

    const state = useChatStore.getState()
    expect(state.isStreaming).toBe(false)
    expect(state.error).toBe(
      'Превышено время ожидания ответа от сервера. Попробуйте повторить запрос.',
    )
    expect(state.activeSession?.messages).toHaveLength(1)
    expect(state.activeSession?.messages[0]).toMatchObject({
      role: 'user',
      content: 'Рассчитай баланс',
      status: 'failed',
      errorMessage: 'Превышено время ожидания ответа от сервера. Попробуйте повторить запрос.',
    })
  })

  it('handles 403 error and marks user message as failed', async () => {
    vi.mocked(chatApi.ask).mockRejectedValueOnce({
      response: { status: 403, data: {} },
    })

    await useChatStore.getState().sendMessage('Сформируй отчёт', 42)

    const state = useChatStore.getState()
    expect(state.isStreaming).toBe(false)
    expect(state.error).toBe(
      'Недостаточно прав для выполнения запроса (403). Проверьте настройки доступа и ключи Yandex AI Studio.',
    )
    expect(state.activeSession?.messages[0]?.status).toBe('failed')
  })

  it('handles 502 upstream model error with and without backend detail', async () => {
    vi.mocked(chatApi.ask).mockRejectedValueOnce({
      response: { status: 502, data: { detail: 'Модель YandexGPT вернула ошибку' } },
    })

    await useChatStore.getState().sendMessage('Первый вопрос', 42)
    expect(useChatStore.getState().error).toBe('Модель YandexGPT вернула ошибку')
    expect(useChatStore.getState().activeSession?.messages[0]?.status).toBe('failed')

    vi.mocked(chatApi.ask).mockRejectedValueOnce({
      response: { status: 502, data: {} },
    })

    await useChatStore.getState().sendMessage('Второй вопрос', 42)
    expect(useChatStore.getState().error).toBe(
      'Ошибка AI-модели или сервис временно недоступен. Попробуйте позже.',
    )
    expect(useChatStore.getState().activeSession?.messages[1]?.status).toBe('failed')
  })

  it('retries a failed message and replaces it with sent message and assistant reply', async () => {
    vi.mocked(chatApi.ask)
      .mockRejectedValueOnce({ code: 'ECONNABORTED', message: 'timeout' })
      .mockResolvedValueOnce({
        answer: 'Выручка выросла на 15%',
        sessionId: 'sess-retry',
        mode: 'context',
      })

    await useChatStore.getState().sendMessage('Как изменилась выручка?', 7)
    const failedMsg = useChatStore.getState().activeSession?.messages[0]
    expect(failedMsg?.status).toBe('failed')
    if (!failedMsg) throw new Error('Expected failed message in active session')

    await useChatStore.getState().retryMessage(failedMsg.id, 7)

    const state = useChatStore.getState()
    expect(state.error).toBeNull()
    expect(state.isStreaming).toBe(false)
    expect(state.activeSession?.messages).toHaveLength(2)
    expect(state.activeSession?.messages[0]).toMatchObject({
      role: 'user',
      content: 'Как изменилась выручка?',
      status: 'sent',
    })
    expect(state.activeSession?.messages[1]).toMatchObject({
      role: 'assistant',
      content: 'Выручка выросла на 15%',
      status: 'sent',
    })
  })

  it('dismisses only the targeted failed message and clears error via clearError', () => {
    useChatStore.setState({
      error: 'Ошибка запроса',
      activeSession: {
        id: 'sess-1',
        title: 'Тест',
        createdAt: '2026-07-10T10:00:00.000Z',
        messages: [
          {
            id: 'ok-1',
            role: 'user',
            content: 'Успешный вопрос',
            createdAt: '2026-07-10T10:00:00.000Z',
            status: 'sent',
          },
          {
            id: 'fail-1',
            role: 'user',
            content: 'Упавший вопрос',
            createdAt: '2026-07-10T10:01:00.000Z',
            status: 'failed',
            errorMessage: 'Ошибка запроса',
          },
        ],
      },
    })

    useChatStore.getState().dismissFailedMessage('fail-1')
    expect(useChatStore.getState().activeSession?.messages.map((m) => m.id)).toEqual(['ok-1'])

    useChatStore.getState().clearError()
    expect(useChatStore.getState().error).toBeNull()
  })

  it('extracts JSON detail from Blob error on downloadArtifact failure', async () => {
    const errorBlob = new Blob([JSON.stringify({ detail: 'Файл артефакта не найден' })], {
      type: 'application/json',
    })
    vi.mocked(chatApi.downloadArtifact).mockRejectedValueOnce({
      response: { status: 404, data: errorBlob },
    })

    await useChatStore.getState().downloadArtifact({ fileId: 'art-1', filename: 'report.xlsx' })

    expect(helpers.downloadBlob).not.toHaveBeenCalled()
    expect(useChatStore.getState().error).toBe('Файл артефакта не найден')
    expect(useChatStore.getState().downloadingFileId).toBeNull()
  })
})
