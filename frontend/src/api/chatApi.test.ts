import { describe, it, expect, vi, beforeEach } from 'vitest'
import { apiClient } from './client'
import { ENDPOINTS } from './endpoints'
import { CODE_INTERPRETER_TIMEOUT_MS, chatApi, getChatRequestTimeout } from './chatApi'
import type { ChatRequest, ChatResponse } from '../types/chat.types'

vi.mock('./client', () => ({
  apiClient: {
    post: vi.fn(),
    get: vi.fn(),
    delete: vi.fn(),
  },
}))

describe('getChatRequestTimeout', () => {
  it('returns 330_000 ms for mode "auto"', () => {
    expect(getChatRequestTimeout('auto')).toBe(CODE_INTERPRETER_TIMEOUT_MS)
    expect(getChatRequestTimeout('auto')).toBe(330_000)
  })

  it('returns 330_000 ms for mode "code_interpreter"', () => {
    expect(getChatRequestTimeout('code_interpreter')).toBe(330_000)
  })

  it('returns 330_000 ms when mode is undefined', () => {
    expect(getChatRequestTimeout(undefined)).toBe(330_000)
  })

  it('returns undefined for mode "context" to use default client timeout', () => {
    expect(getChatRequestTimeout('context')).toBeUndefined()
  })
})

describe('chatApi.ask', () => {
  const mockResponse: ChatResponse = {
    answer: 'Ответ модели',
    sessionId: 'sess-1',
    mode: 'context',
  }

  beforeEach(() => {
    vi.mocked(apiClient.post).mockResolvedValue({ data: mockResponse })
  })

  it('passes 330_000 ms timeout for mode "auto"', async () => {
    const req: ChatRequest = { message: 'Собери таблицу', documentId: 1, mode: 'auto' }
    const result = await chatApi.ask(req)

    expect(result).toEqual(mockResponse)
    expect(apiClient.post).toHaveBeenCalledWith(ENDPOINTS.chat, req, { timeout: 330_000 })
  })

  it('passes 330_000 ms timeout for mode "code_interpreter"', async () => {
    const req: ChatRequest = { message: 'Построй график', documentId: 1, mode: 'code_interpreter' }
    await chatApi.ask(req)

    expect(apiClient.post).toHaveBeenCalledWith(ENDPOINTS.chat, req, { timeout: 330_000 })
  })

  it('passes 330_000 ms timeout when mode is undefined', async () => {
    const req: ChatRequest = { message: 'Вопрос без явного режима', documentId: 1 }
    await chatApi.ask(req)

    expect(apiClient.post).toHaveBeenCalledWith(ENDPOINTS.chat, req, { timeout: 330_000 })
  })

  it('uses default apiClient timeout for mode "context"', async () => {
    const req: ChatRequest = { message: 'Быстрый вопрос', documentId: 1, mode: 'context' }
    await chatApi.ask(req)

    expect(apiClient.post).toHaveBeenCalledWith(ENDPOINTS.chat, req, undefined)
  })

  it('forwards explicit null documentId with auto mode timeout', async () => {
    const req: ChatRequest = { message: 'Вопрос без документа', documentId: null, mode: 'auto' }
    await chatApi.ask(req)

    expect(apiClient.post).toHaveBeenCalledWith(ENDPOINTS.chat, req, { timeout: 330_000 })
  })
})
