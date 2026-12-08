import { useState, useMemo, useEffect } from 'react'
import { Grid, Box, Typography, Alert, AlertTitle, Card, CardContent } from '@mui/material'
import type { AnalysisResult, Risk } from '../../types/analysis.types'
import { getFieldLabelRu } from '../../utils/analysisLabels'
import { FinancialCharts } from './FinancialCharts'
import { ReportDetails } from './ReportDetails'
import { RiskCard } from './RiskCard'
import { RiskFilters } from './RiskFilters'

interface Props {
  result: AnalysisResult | null
}

export function AnalysisResults({ result }: Props) {
  const [filteredRisks, setFilteredRisks] = useState<Risk[] | null>(null)

  useEffect(() => {
    setFilteredRisks(null)
  }, [result?.id])

  const risks = useMemo(() => filteredRisks ?? result?.risks ?? [], [filteredRisks, result])

  if (!result) {
    return (
      <Alert severity="info" sx={{ borderRadius: 2 }}>
        Выберите документ, чтобы увидеть результаты анализа.
      </Alert>
    )
  }

  const meta = result.meta
  const warnings = meta?.warnings ?? []
  const missingFields = meta?.missingFields ?? []
  const showMetaWarning = Boolean(meta?.isIncomplete || warnings.length > 0)
  const period = meta?.period?.trim()
  const summary = result.summary?.trim()

  return (
    <Box className="fade-in" display="flex" flexDirection="column" gap={2}>
      {(period || summary) && (
        <Card>
          <CardContent sx={{ py: 2, '&:last-child': { pb: 2 } }}>
            {period && (
              <Typography variant="subtitle2" color="text.secondary" mb={summary ? 0.75 : 0}>
                Отчётный период: {period}
              </Typography>
            )}
            {summary && (
              <Typography variant="body2" sx={{ whiteSpace: 'pre-wrap' }}>
                {summary}
              </Typography>
            )}
          </CardContent>
        </Card>
      )}
      {showMetaWarning && (
        <Alert severity="warning" sx={{ borderRadius: 2 }}>
          {meta?.isIncomplete && <AlertTitle>Анализ неполный</AlertTitle>}
          {warnings.length > 0 ? (
            <Box component="ul" sx={{ m: 0, pl: 2.5 }}>
              {warnings.map((warning, idx) => (
                <li key={idx}>
                  <Typography variant="body2">{warning}</Typography>
                </li>
              ))}
            </Box>
          ) : missingFields.length > 0 ? (
            <Typography variant="body2">
              Не найдены показатели: {missingFields.map(getFieldLabelRu).join(', ')}.
            </Typography>
          ) : (
            <Typography variant="body2">
              Часть финансовых показателей отсутствует в исходном документе.
            </Typography>
          )}
        </Alert>
      )}
      <FinancialCharts result={result} />
      <ReportDetails result={result} />

      <Box>
        <Typography variant="h6" mb={1}>Выявленные риски</Typography>
        <RiskFilters key={result.id} risks={result.risks} onFilter={setFilteredRisks} />
        <Grid container spacing={2} sx={{ mt: 1 }}>
          {risks.length === 0 && (
            <Typography color="text.secondary" sx={{ p: 2 }}>
              Риски не выявлены
            </Typography>
          )}
          {risks.map((risk) => (
            <Grid item xs={12} md={6} key={risk.id}>
              <RiskCard risk={risk} />
            </Grid>
          ))}
        </Grid>
      </Box>
    </Box>
  )
}

export default AnalysisResults
