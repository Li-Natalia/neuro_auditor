import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, fireEvent, waitFor } from '@testing-library/react'
import { ChatBot } from './ChatBot'
import { chatApi } from '../../api/chatApi'
import { useChatStore } from '../../store/slices/chatSlice'
import { useDocumentStore } from '../../store/slices/documentSlice'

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

describe('ChatBot', () => {
  beforeEach(() => {
    useDocumentStore.setState({
      documents: [],
      isLoading: false,
      error: null,
      fetchDocuments: vi.fn().mockResolvedValue(undefined),
    })
    useChatStore.setState({
      sessions: [],
      activeSession: {
        id: 'sess-1',
        title: 'Тестовая сессия',
        createdAt: '2026-07-10T10:00:00.000Z',
        messages: [],
      },
      isStreaming: false,
      downloadingFileId: null,
      error: null,
      mode: 'auto',
      codeInterpreterAvailable: false,
      fetchSessions: vi.fn().mockResolvedValue(undefined),
      fetchCapabilities: vi.fn().mockResolvedValue(undefined),
    })
  })

  it('renders error alert and clears it when close button is clicked', () => {
    useChatStore.setState({
      error: 'Превышено время ожидания ответа от сервера. Попробуйте повторить запрос.',
    })

    render(<ChatBot />)

    const alert = screen.getByRole('alert')
    expect(alert).toHaveTextContent(
      'Превышено время ожидания ответа от сервера. Попробуйте повторить запрос.',
    )

    fireEvent.click(screen.getByRole('button', { name: /close/i }))

    expect(screen.queryByRole('alert')).not.toBeInTheDocument()
    expect(useChatStore.getState().error).toBeNull()
  })

  it('shows failed status and retries a failed user message', async () => {
    vi.mocked(chatApi.ask).mockResolvedValueOnce({
      answer: 'Повторный запрос успешен',
      sessionId: 'sess-1',
      mode: 'context',
    })

    useChatStore.setState({
      error: 'Ошибка AI-модели или сервис временно недоступен. Попробуйте позже.',
      activeSession: {
        id: 'sess-1',
        title: 'Тестовая сессия',
        createdAt: '2026-07-10T10:00:00.000Z',
        messages: [
          {
            id: 'msg-failed-1',
            role: 'user',
            content: 'Покажи динамику прибыли',
            createdAt: '2026-07-10T10:01:00.000Z',
            status: 'failed',
            errorMessage: 'Превышен лимит времени выполнения',
          },
        ],
      },
    })

    render(<ChatBot />)

    expect(screen.getByText('Не отправлено')).toBeInTheDocument()
    expect(screen.getByText('Превышен лимит времени выполнения')).toBeInTheDocument()
    const retryButton = screen.getByRole('button', { name: /повторить/i })
    expect(retryButton).toBeInTheDocument()
    expect(screen.getByRole('button', { name: /удалить/i })).toBeInTheDocument()

    fireEvent.click(retryButton)

    await waitFor(() => {
      expect(screen.getByText('Повторный запрос успешен')).toBeInTheDocument()
    })
    expect(screen.queryByText('Не отправлено')).not.toBeInTheDocument()
    expect(screen.queryByRole('alert')).not.toBeInTheDocument()
  })

  it('shows error alert when artifact download fails with a Blob JSON error', async () => {
    const errorBlob = new Blob([JSON.stringify({ detail: 'Нет доступа к файлу' })], {
      type: 'application/json',
    })
    vi.mocked(chatApi.downloadArtifact).mockRejectedValueOnce({
      response: { status: 403, data: errorBlob },
    })

    useChatStore.setState({
      activeSession: {
        id: 'sess-1',
        title: 'Сессия с файлом',
        createdAt: '2026-07-10T10:00:00.000Z',
        messages: [
          {
            id: 'msg-assistant-1',
            role: 'assistant',
            content: 'Готов файл расчёта',
            createdAt: '2026-07-10T10:02:00.000Z',
            mode: 'code_interpreter',
            artifacts: [{ fileId: 'file-1', filename: 'summary.xlsx' }],
          },
        ],
      },
    })

    render(<ChatBot />)

    fireEvent.click(screen.getByRole('button', { name: /summary\.xlsx/i }))

    const alert = await screen.findByRole('alert')
    expect(alert).toHaveTextContent('Нет доступа к файлу')
  })

  it('renders Markdown headings, bold text, and GFM tables in assistant replies safely', () => {
    useChatStore.setState({
      activeSession: {
        id: 'sess-md',
        title: 'Markdown тест',
        createdAt: '2026-07-10T10:00:00.000Z',
        messages: [
          {
            id: 'msg-md-1',
            role: 'assistant',
            content:
              '## Ключевые выводы\n\n**Выручка** выросла на 12%.\n\n| Показатель | Значение |\n| --- | --- |\n| Выручка | 1200 |\n\n<script>window.__xss = true</script>',
            createdAt: '2026-07-10T10:03:00.000Z',
            mode: 'context',
          },
        ],
      },
    })

    render(<ChatBot />)

    expect(screen.getByRole('heading', { name: 'Ключевые выводы' })).toBeInTheDocument()
    expect(screen.getByText('Выручка', { selector: 'strong' })).toBeInTheDocument()
    expect(screen.getByRole('table')).toBeInTheDocument()
    expect(screen.getByText('1200')).toBeInTheDocument()
    expect(document.querySelector('script')).toBeNull()
  })

  it('disables artifact button and shows downloading label while download is in progress', () => {
    useChatStore.setState({
      downloadingFileId: 'file-busy',
      activeSession: {
        id: 'sess-dl',
        title: 'Скачивание',
        createdAt: '2026-07-10T10:00:00.000Z',
        messages: [
          {
            id: 'msg-dl-1',
            role: 'assistant',
            content: 'Файл сформирован',
            createdAt: '2026-07-10T10:04:00.000Z',
            mode: 'code_interpreter',
            artifacts: [{ fileId: 'file-busy', filename: 'chart.png' }],
          },
        ],
      },
    })

    render(<ChatBot />)

    const button = screen.getByRole('button', { name: /скачивание\.\.\./i })
    expect(button).toBeDisabled()
  })
})
