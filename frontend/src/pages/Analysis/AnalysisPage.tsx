import { useEffect, useState } from 'react'
import { useSearchParams } from 'react-router-dom'
import { Typography, Box, MenuItem, TextField, Grid, Alert } from '@mui/material'
import { AnalysisResults } from '../../components/analysis/AnalysisResults'
import { useAnalysis } from '../../hooks/useAnalysis'
import { useFileUpload } from '../../hooks/useFileUpload'
import LoadingSpinner from '../../components/common/LoadingSpinner/LoadingSpinner'

export function AnalysisPage() {
  const [searchParams, setSearchParams] = useSearchParams()
  const {
    current,
    error,
    isLoading,
    fetchList,
    fetchByDocument,
    clearCurrent,
    clearError,
  } = useAnalysis()
  const { documents, fetchDocuments } = useFileUpload()

  const urlDocIdRaw = searchParams.get('documentId')
  const parsedUrlDocId: number | '' =
    urlDocIdRaw !== null && /^\d+$/.test(urlDocIdRaw) ? Number(urlDocIdRaw) : ''

  const [selectedDocumentId, setSelectedDocumentId] = useState<number | ''>(parsedUrlDocId)

  useEffect(() => {
    void fetchDocuments()
    void fetchList()
  }, [fetchDocuments, fetchList])

  useEffect(() => {
    setSelectedDocumentId(parsedUrlDocId)
    if (parsedUrlDocId !== '') {
      void fetchByDocument(parsedUrlDocId)
    } else {
      clearCurrent()
      clearError()
    }
  }, [parsedUrlDocId, fetchByDocument, clearCurrent, clearError])

  const handleSelect = (id: number | '') => {
    setSelectedDocumentId(id)
    if (id !== '') {
      setSearchParams({ documentId: String(id) })
    } else {
      setSearchParams({})
      clearCurrent()
      clearError()
    }
  }

  const completedDocs = documents.filter((d) => d.status === 'completed' || Boolean(d.analysisId))
  const selectValue = completedDocs.some((d) => d.id === selectedDocumentId)
    ? selectedDocumentId
    : ''

  return (
    <>
      <Typography variant="h4" mb={2} className="gradient-text">
        Анализ отчетности
      </Typography>
      <Grid container spacing={2}>
        <Grid item xs={12} md={4}>
          <TextField
            select
            label="Выберите документ"
            value={selectValue}
            onChange={(e) => handleSelect(e.target.value === '' ? '' : Number(e.target.value))}
            fullWidth
          >
            <MenuItem value="">— не выбран —</MenuItem>
            {completedDocs.map((d) => (
              <MenuItem key={d.id} value={d.id}>
                {d.name}
              </MenuItem>
            ))}
          </TextField>
        </Grid>
      </Grid>

      {error && (
        <Alert severity="error" onClose={clearError} sx={{ mt: 2, borderRadius: 2 }}>
          {error}
        </Alert>
      )}

      <Box mt={3}>
        {isLoading ? (
          <LoadingSpinner message="Анализируем отчет..." />
        ) : (
          <AnalysisResults result={selectedDocumentId !== '' ? current : null} />
        )}
      </Box>
    </>
  )
}

export default AnalysisPage
