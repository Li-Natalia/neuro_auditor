import type { RiskLevel } from '../utils/constants'

export interface BalanceSheet {
  totalAssets: number | null
  currentAssets: number | null
  nonCurrentAssets: number | null
  totalLiabilities: number | null
  currentLiabilities: number | null
  equity: number | null
  inventory?: number | null
  accountsReceivable?: number | null
  cash?: number | null
}

export interface IncomeStatement {
  revenue: number | null
  costOfSales: number | null
  grossProfit: number | null
  operatingExpenses: number | null
  operatingProfit: number | null
  netProfit: number | null
  interestExpense?: number | null
}

export interface CashFlowStatement {
  operatingCashFlow: number | null
  investingCashFlow: number | null
  financingCashFlow: number | null
  netCashFlow: number | null
}

export interface FinancialRatios {
  currentRatio: number | null
  quickRatio: number | null
  roa: number | null
  roe: number | null
  ros: number | null
  debtToEquity: number | null
  assetTurnover: number | null
}

export interface AnalysisMeta {
  period?: string | null
  isIncomplete: boolean
  missingFields: string[]
  warnings: string[]
}

export interface Risk {
  id: number
  level: RiskLevel
  title: string
  description: string
  recommendation: string
  metric?: string | null
  value?: number | null
  threshold?: number | null
}

export interface AnalysisResult {
  id: number
  documentId: number
  createdAt: string
  balanceSheet: BalanceSheet
  incomeStatement: IncomeStatement
  cashFlowStatement: CashFlowStatement
  ratios: FinancialRatios
  risks: Risk[]
  summary: string
  meta?: AnalysisMeta
}

export interface AnalysisSummary {
  totalDocuments: number
  totalRisks: number
  criticalRisks: number
  averageRiskScore: number
  trend: { period: string; value: number }[]
}
