import { useState, useEffect } from 'react'
import {
  Card,
  CardContent,
  Box,
  Typography,
  Divider,
  Button,
  Alert,
  TextField,
  MenuItem,
} from '@mui/material'
import AddCommentIcon from '@mui/icons-material/AddComment'
import { MessageList } from './MessageList'
import { MessageInput } from './MessageInput'
import { SuggestedQuestions } from './SuggestedQuestions'
import { DocumentContext } from './DocumentContext'
import { useChat } from '../../hooks/useChat'
import { useFileUpload } from '../../hooks/useFileUpload'

export function ChatBot() {
  const chat = useChat()
  const { documents, fetchDocuments } = useFileUpload()
  const [documentId, setDocumentId] = useState<number | undefined>(undefined)

  const {
    fetchSessions,
    fetchCapabilities,
    startNewSession,
    activeSession,
    mode,
    setMode,
  } = chat

  useEffect(() => {
    // Load documents too, so the context selector is populated on a direct
    // refresh of /chat (they're otherwise fetched only on the upload page).
    void fetchDocuments()
    void fetchSessions()
    void fetchCapabilities()
  }, [fetchDocuments, fetchSessions, fetchCapabilities])

  useEffect(() => {
    if (!activeSession) startNewSession()
  }, [activeSession, startNewSession])

  // "Расчёт по файлу" needs a document, so drop back to auto as soon as the
  // selection is cleared.
  useEffect(() => {
    if (documentId === undefined && mode === 'code_interpreter') setMode('auto')
  }, [documentId, mode, setMode])

  const handleSend = (text: string) => {
    void chat.sendMessage(text, documentId ?? null)
  }

  const handleSelectSession = (sessionId: string) => {
    if (!sessionId) return
    chat.selectSession(sessionId)
    const chosen = chat.sessions.find((s) => s.id === sessionId)
    setDocumentId(chosen?.documentId ?? undefined)
  }

  const activeSessionInHistory =
    chat.activeSession && chat.sessions.some((s) => s.id === chat.activeSession?.id)
      ? chat.activeSession.id
      : ''

  return (
    <Card sx={{ flex: 1, minHeight: 0, display: 'flex', flexDirection: 'column' }}>
      <CardContent sx={{ flex: 1, display: 'flex', flexDirection: 'column', gap: 1, overflow: 'hidden' }}>
        <Box display="flex" alignItems="center" justifyContent="space-between" gap={1} flexWrap="wrap">
          <Typography variant="h6">Чат-бот по документам</Typography>
          <Box display="flex" alignItems="center" gap={1}>
            {chat.sessions.length > 0 && (
              <TextField
                select
                size="small"
                label="История"
                value={activeSessionInHistory}
                onChange={(e) => handleSelectSession(e.target.value)}
                disabled={chat.isStreaming}
                InputLabelProps={{ shrink: true }}
                SelectProps={{ displayEmpty: true }}
                sx={{ minWidth: 180, maxWidth: 260 }}
              >
                <MenuItem value="" disabled>
                  Текущая сессия
                </MenuItem>
                {chat.sessions.map((session) => (
                  <MenuItem key={session.id} value={session.id}>
                    {session.title || 'Без названия'}
                  </MenuItem>
                ))}
              </TextField>
            )}
            <Button
              size="small"
              startIcon={<AddCommentIcon />}
              disabled={chat.isStreaming}
              onClick={() => chat.startNewSession(documentId ?? null)}
            >
              Новая сессия
            </Button>
          </Box>
        </Box>

        <DocumentContext
          documents={documents}
          value={documentId}
          onChange={setDocumentId}
          mode={mode}
          onModeChange={setMode}
          codeInterpreterAvailable={chat.codeInterpreterAvailable}
          disabled={chat.isStreaming}
        />
        <Divider />

        {chat.error && (
          <Alert severity="error" onClose={chat.clearError} sx={{ flexShrink: 0 }}>
            {chat.error}
          </Alert>
        )}

        <MessageList
          messages={chat.activeSession?.messages ?? []}
          isStreaming={chat.isStreaming}
          downloadingFileId={chat.downloadingFileId}
          onDownloadArtifact={chat.downloadArtifact}
          onRetryMessage={(id) => void chat.retryMessage(id, documentId ?? null)}
          onDismissFailedMessage={chat.dismissFailedMessage}
        />

        {chat.activeSession && chat.activeSession.messages.length === 0 && (
          <SuggestedQuestions onSelect={handleSend} />
        )}

        <MessageInput onSend={handleSend} disabled={chat.isStreaming} />
      </CardContent>
    </Card>
  )
}

export default ChatBot
