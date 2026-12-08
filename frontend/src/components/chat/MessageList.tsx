import { useEffect, useRef } from 'react'
import { Box, Typography, Avatar, Paper, Button } from '@mui/material'
import SmartToyIcon from '@mui/icons-material/SmartToy'
import PersonIcon from '@mui/icons-material/Person'
import DownloadIcon from '@mui/icons-material/Download'
import ErrorOutlineIcon from '@mui/icons-material/ErrorOutline'
import ReplayIcon from '@mui/icons-material/Replay'
import DeleteOutlineIcon from '@mui/icons-material/DeleteOutline'
import ReactMarkdown from 'react-markdown'
import type { Components } from 'react-markdown'
import remarkGfm from 'remark-gfm'
import type { ChatArtifact, ChatMessage } from '../../types/chat.types'
import { formatDate } from '../../utils/formatters'

interface Props {
  messages: ChatMessage[]
  isStreaming: boolean
  downloadingFileId?: string | null
  onDownloadArtifact?: (artifact: ChatArtifact) => void
  onRetryMessage?: (messageId: string) => void
  onDismissFailedMessage?: (messageId: string) => void
}

const MARKDOWN_COMPONENTS: Components = {
  table: ({ children }) => (
    <Box sx={{ overflowX: 'auto', my: 1 }}>
      <table>{children}</table>
    </Box>
  ),
}

const MARKDOWN_SX = {
  fontSize: '0.875rem',
  lineHeight: 1.55,
  wordBreak: 'break-word',
  '& p': { mt: 0, mb: 1 },
  '& p:last-child': { mb: 0 },
  '& h1, & h2, & h3, & h4, & h5, & h6': {
    mt: 1.5,
    mb: 0.75,
    fontWeight: 600,
    lineHeight: 1.3,
  },
  '& h1': { fontSize: '1.15rem' },
  '& h2': { fontSize: '1.05rem' },
  '& h3': { fontSize: '0.95rem' },
  '& ul, & ol': { mt: 0, mb: 1, pl: 2.5 },
  '& li': { mb: 0.25 },
  '& strong': { fontWeight: 600 },
  '& code': {
    fontFamily: 'ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace',
    fontSize: '0.82em',
    px: 0.5,
    py: 0.15,
    borderRadius: 1,
    bgcolor: 'action.hover',
  },
  '& pre': {
    overflowX: 'auto',
    p: 1.25,
    my: 1,
    borderRadius: 1.5,
    bgcolor: 'action.hover',
  },
  '& pre code': {
    p: 0,
    bgcolor: 'transparent',
  },
  '& table': {
    width: '100%',
    borderCollapse: 'collapse',
    fontSize: '0.8125rem',
  },
  '& th, & td': {
    border: '1px solid',
    borderColor: 'divider',
    px: 1,
    py: 0.5,
    textAlign: 'left',
  },
  '& th': {
    fontWeight: 600,
    bgcolor: 'action.hover',
  },
  '& blockquote': {
    m: 0,
    my: 1,
    pl: 1.5,
    borderLeft: '3px solid',
    borderColor: 'divider',
    color: 'text.secondary',
  },
} as const

export function MessageList({
  messages,
  isStreaming,
  downloadingFileId,
  onDownloadArtifact,
  onRetryMessage,
  onDismissFailedMessage,
}: Props) {
  const scrollRef = useRef<HTMLDivElement>(null)

  useEffect(() => {
    if (typeof scrollRef.current?.scrollIntoView === 'function') {
      scrollRef.current.scrollIntoView({ behavior: 'smooth' })
    }
  }, [messages, isStreaming])

  if (messages.length === 0) {
    return (
      <Box flex={1} display="flex" alignItems="center" justifyContent="center">
        <Typography color="text.secondary">
          Задайте вопрос по загруженным отчётам
        </Typography>
      </Box>
    )
  }

  return (
    <Box flex={1} sx={{ overflowY: 'auto', px: 1, py: 2 }}>
      {messages.map((msg) => {
        const isUser = msg.role === 'user'
        const isAssistant = msg.role === 'assistant'
        const isFailed = msg.status === 'failed'
        const artifacts = msg.artifacts ?? []
        return (
          <Box
            key={msg.id}
            display="flex"
            justifyContent={isUser ? 'flex-end' : 'flex-start'}
            mb={1.5}
          >
            {!isUser && (
              <Avatar sx={{ width: 32, height: 32, mr: 1, bgcolor: 'secondary.main' }}>
                <SmartToyIcon fontSize="small" />
              </Avatar>
            )}
            <Paper
              sx={{
                maxWidth: '75%',
                minWidth: 0,
                px: 2,
                py: 1.5,
                borderRadius: 3,
                border: isFailed ? '1px solid' : undefined,
                borderColor: isFailed ? 'error.main' : undefined,
                bgcolor: isFailed
                  ? 'rgba(239, 68, 68, 0.08)'
                  : isUser
                    ? undefined
                    : 'background.paper',
                background:
                  isUser && !isFailed ? 'linear-gradient(135deg,#2563EB,#7C3AED)' : undefined,
                color: isFailed ? 'text.primary' : isUser ? '#fff' : 'text.primary',
                boxShadow: 1,
              }}
            >
              {isAssistant ? (
                <Box sx={MARKDOWN_SX}>
                  <ReactMarkdown remarkPlugins={[remarkGfm]} components={MARKDOWN_COMPONENTS}>
                    {msg.content}
                  </ReactMarkdown>
                </Box>
              ) : (
                <Typography variant="body2" sx={{ whiteSpace: 'pre-wrap' }}>
                  {msg.content}
                </Typography>
              )}
              {artifacts.length > 0 && (
                <Box display="flex" flexWrap="wrap" gap={0.5} mt={1}>
                  {artifacts.map((artifact) => {
                    const isDownloading = downloadingFileId === artifact.fileId
                    return (
                      <Button
                        key={artifact.fileId}
                        size="small"
                        variant="outlined"
                        startIcon={<DownloadIcon />}
                        disabled={isDownloading}
                        onClick={() => onDownloadArtifact?.(artifact)}
                        sx={{ textTransform: 'none' }}
                      >
                        {isDownloading ? 'Скачивание...' : artifact.filename}
                      </Button>
                    )
                  })}
                </Box>
              )}
              {isFailed && (
                <Box mt={1} display="flex" flexDirection="column" gap={0.5}>
                  <Box display="flex" alignItems="center" flexWrap="wrap" gap={1}>
                    <Box display="inline-flex" alignItems="center" gap={0.5} color="error.main">
                      <ErrorOutlineIcon sx={{ fontSize: 16 }} />
                      <Typography variant="caption" color="error.main" fontWeight={600}>
                        Не отправлено
                      </Typography>
                    </Box>
                    {onRetryMessage && (
                      <Button
                        size="small"
                        color="error"
                        variant="outlined"
                        startIcon={<ReplayIcon fontSize="small" />}
                        disabled={isStreaming}
                        onClick={() => onRetryMessage(msg.id)}
                        sx={{ textTransform: 'none', py: 0.25, px: 1, minHeight: 0 }}
                      >
                        Повторить
                      </Button>
                    )}
                    {onDismissFailedMessage && (
                      <Button
                        size="small"
                        color="inherit"
                        variant="text"
                        startIcon={<DeleteOutlineIcon fontSize="small" />}
                        disabled={isStreaming}
                        onClick={() => onDismissFailedMessage(msg.id)}
                        sx={{
                          textTransform: 'none',
                          py: 0.25,
                          px: 1,
                          minHeight: 0,
                          color: 'text.secondary',
                        }}
                      >
                        Удалить
                      </Button>
                    )}
                  </Box>
                  {msg.errorMessage && (
                    <Typography variant="caption" color="error.main" sx={{ display: 'block' }}>
                      {msg.errorMessage}
                    </Typography>
                  )}
                </Box>
              )}
              <Typography variant="caption" sx={{ opacity: 0.7, display: 'block', mt: 0.5 }}>
                {msg.mode === 'code_interpreter' ? 'Расчёт по файлу (Code Interpreter) · ' : ''}
                {formatDate(msg.createdAt)}
              </Typography>
            </Paper>
            {isUser && (
              <Avatar
                sx={{
                  width: 32,
                  height: 32,
                  ml: 1,
                  bgcolor: isFailed ? 'error.main' : 'primary.main',
                }}
              >
                <PersonIcon fontSize="small" />
              </Avatar>
            )}
          </Box>
        )
      })}
      {isStreaming && (
        <Box display="flex" gap={1} px={1}>
          <Avatar sx={{ width: 32, height: 32, bgcolor: 'secondary.main' }}>
            <SmartToyIcon fontSize="small" />
          </Avatar>
          <Typography color="text.secondary" sx={{ alignSelf: 'center' }}>
            печатает...
          </Typography>
        </Box>
      )}
      <div ref={scrollRef} />
    </Box>
  )
}

export default MessageList
