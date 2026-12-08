import { Box, Grid, Card, CardContent, Typography } from '@mui/material'
import {
  BarChart,
  Bar,
  XAxis,
  YAxis,
  Tooltip,
  ResponsiveContainer,
  PieChart,
  Pie,
  Cell,
  Legend,
} from 'recharts'
import type { AnalysisResult } from '../../types/analysis.types'
import { palette } from '../../themes/tokens'
import { formatNumber } from '../../utils/formatters'

interface Props {
  result: AnalysisResult
}

interface AssetPoint {
  name: string
  value: number
  color: string
}

interface NumericPoint {
  name: string
  value: number
}

interface RatioPoint {
  name: string
  value: number
  fill: string
}

type ChartTooltipValue = number | string | Array<number | string>

function formatChartTooltip(value: ChartTooltipValue): string {
  if (typeof value === 'number') return formatNumber(value)
  if (typeof value === 'string') {
    const parsed = Number(value)
    return Number.isNaN(parsed) ? value : formatNumber(parsed)
  }
  return value.map((item) => (typeof item === 'number' ? formatNumber(item) : item)).join(', ')
}

function formatCompactAxis(value: number): string {
  const abs = Math.abs(value)
  const sign = value < 0 ? '-' : ''
  if (abs >= 1e9) return `${sign}${formatNumber(abs / 1e9, 1)} млрд`
  if (abs >= 1e6) return `${sign}${formatNumber(abs / 1e6, 1)} млн`
  if (abs >= 1e3) return `${sign}${formatNumber(abs / 1e3, 1)} тыс.`
  return formatNumber(value, 0)
}

function EmptyChartPlaceholder({
  message = 'Недостаточно данных для построения графика',
}: {
  message?: string
}) {
  return (
    <Box height={260} display="flex" alignItems="center" justifyContent="center">
      <Typography variant="body2" color="text.secondary">
        {message}
      </Typography>
    </Box>
  )
}

export function FinancialCharts({ result }: Props) {
  const { balanceSheet, incomeStatement, ratios, risks } = result

  const assetData: AssetPoint[] = [
    { name: 'Оборотные', value: balanceSheet.currentAssets, color: palette.primary },
    { name: 'Внеоборотные', value: balanceSheet.nonCurrentAssets, color: palette.secondary },
  ].flatMap<AssetPoint>((item) =>
    item.value != null ? [{ name: item.name, value: item.value, color: item.color }] : [],
  )

  const incomeData: NumericPoint[] = [
    { name: 'Выручка', value: incomeStatement.revenue },
    { name: 'Вал. приб.', value: incomeStatement.grossProfit },
    { name: 'Опер. приб.', value: incomeStatement.operatingProfit },
    { name: 'Чист. приб.', value: incomeStatement.netProfit },
  ].flatMap<NumericPoint>((item) =>
    item.value != null ? [{ name: item.name, value: item.value }] : [],
  )

  const riskData = [
    { name: 'Критич.', value: risks.filter((r) => r.level === 'critical').length, color: palette.error },
    { name: 'Средние', value: risks.filter((r) => r.level === 'medium').length, color: palette.warning },
    { name: 'Низкие', value: risks.filter((r) => r.level === 'low').length, color: palette.success },
  ].filter((item) => item.value > 0)

  const ratioData: RatioPoint[] = [
    { name: 'Тек. ликв.', value: ratios.currentRatio, fill: palette.primary },
    { name: 'Быстр. ликв.', value: ratios.quickRatio, fill: palette.secondary },
    { name: 'ROA %', value: ratios.roa, fill: palette.success },
    { name: 'ROE %', value: ratios.roe, fill: palette.info },
  ].flatMap<RatioPoint>((item) =>
    item.value != null ? [{ name: item.name, value: item.value, fill: item.fill }] : [],
  )

  return (
    <Grid container spacing={2}>
      <Grid item xs={12} md={6}>
        <Card>
          <CardContent>
            <Typography variant="subtitle1" mb={2}>Структура активов</Typography>
            {assetData.length > 0 ? (
              <ResponsiveContainer width="100%" height={260}>
                <BarChart data={assetData}>
                  <XAxis dataKey="name" />
                  <YAxis width={76} tickFormatter={formatCompactAxis} />
                  <Tooltip formatter={formatChartTooltip} />
                  <Bar dataKey="value" radius={[8, 8, 0, 0]}>
                    {assetData.map((item) => (
                      <Cell key={item.name} fill={item.color} />
                    ))}
                  </Bar>
                </BarChart>
              </ResponsiveContainer>
            ) : (
              <EmptyChartPlaceholder />
            )}
          </CardContent>
        </Card>
      </Grid>

      <Grid item xs={12} md={6}>
        <Card>
          <CardContent>
            <Typography variant="subtitle1" mb={2}>Отчёт о прибылях и убытках</Typography>
            {incomeData.length > 0 ? (
              <ResponsiveContainer width="100%" height={260}>
                <BarChart data={incomeData}>
                  <XAxis dataKey="name" interval={0} />
                  <YAxis width={76} tickFormatter={formatCompactAxis} />
                  <Tooltip formatter={formatChartTooltip} />
                  <Bar dataKey="value" fill={palette.primary} radius={[8, 8, 0, 0]} />
                </BarChart>
              </ResponsiveContainer>
            ) : (
              <EmptyChartPlaceholder />
            )}
          </CardContent>
        </Card>
      </Grid>

      <Grid item xs={12} md={6}>
        <Card>
          <CardContent>
            <Typography variant="subtitle1" mb={2}>Распределение рисков</Typography>
            {riskData.length > 0 ? (
              <ResponsiveContainer width="100%" height={260}>
                <PieChart>
                  <Pie data={riskData} dataKey="value" nameKey="name" innerRadius={50} outerRadius={90} label>
                    {riskData.map((d) => (
                      <Cell key={d.name} fill={d.color} />
                    ))}
                  </Pie>
                  <Legend />
                  <Tooltip formatter={formatChartTooltip} />
                </PieChart>
              </ResponsiveContainer>
            ) : (
              <EmptyChartPlaceholder message="Риски не выявлены" />
            )}
          </CardContent>
        </Card>
      </Grid>

      <Grid item xs={12} md={6}>
        <Card>
          <CardContent>
            <Typography variant="subtitle1" mb={2}>Финансовые коэффициенты</Typography>
            {ratioData.length > 0 ? (
              <ResponsiveContainer width="100%" height={260}>
                <BarChart
                  layout="vertical"
                  data={ratioData}
                  margin={{ top: 4, right: 16, left: 8, bottom: 4 }}
                >
                  <XAxis type="number" />
                  <YAxis type="category" dataKey="name" width={115} />
                  <Tooltip formatter={formatChartTooltip} />
                  <Bar dataKey="value" radius={[0, 8, 8, 0]}>
                    {ratioData.map((item) => (
                      <Cell key={item.name} fill={item.fill} />
                    ))}
                  </Bar>
                </BarChart>
              </ResponsiveContainer>
            ) : (
              <EmptyChartPlaceholder />
            )}
          </CardContent>
        </Card>
      </Grid>
    </Grid>
  )
}

export default FinancialCharts
