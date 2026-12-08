import { describe, it, expect } from 'vitest'
import { render, screen } from '@testing-library/react'
import { ReportDetails } from './ReportDetails'
import type { AnalysisResult } from '../../types/analysis.types'

function buildResult(overrides?: Partial<AnalysisResult>): AnalysisResult {
  return {
    id: 1,
    documentId: 10,
    createdAt: '2026-07-10T10:00:00.000Z',
    balanceSheet: {
      totalAssets: 500,
      currentAssets: 0,
      nonCurrentAssets: null,
      totalLiabilities: 200,
      currentLiabilities: 0,
      equity: 300,
      accountsReceivable: null,
      inventory: undefined,
      cash: 0,
    },
    incomeStatement: {
      revenue: 400,
      costOfSales: 0,
      grossProfit: 400,
      operatingExpenses: null,
      operatingProfit: 0,
      interestExpense: null,
      netProfit: 100,
    },
    cashFlowStatement: {
      operatingCashFlow: 120,
      investingCashFlow: -20,
      financingCashFlow: 0,
      netCashFlow: 100,
    },
    ratios: {
      currentRatio: null,
      quickRatio: 0,
      roa: null,
      roe: 0,
      ros: 25,
      debtToEquity: null,
      assetTurnover: 0.8,
    },
    risks: [],
    summary: 'Итог',
    ...overrides,
  }
}

function getRowCells(label: string): string[] {
  const row = screen.getByText(label).closest('tr')
  if (!row) throw new Error(`Row not found for label: ${label}`)
  return Array.from(row.querySelectorAll('td')).map((cell) => cell.textContent ?? '')
}

describe('ReportDetails', () => {
  it('displays null and undefined metrics as em-dash and explicit zero as 0 in balance, P&L, and ratios', () => {
    render(<ReportDetails result={buildResult()} />)

    // Balance sheet: explicit 0 stays "0", missing values become "—"
    expect(getRowCells('Оборотные активы')[1]).toBe('0')
    expect(getRowCells('Денежные средства')[1]).toBe('0')
    expect(getRowCells('Краткосрочные обязательства')[1]).toBe('0')
    expect(getRowCells('Внеоборотные активы')[1]).toBe('—')
    expect(getRowCells('Дебиторская задолженность')[1]).toBe('—')
    expect(getRowCells('Запасы')[1]).toBe('—')
    expect(getRowCells('Всего активов')[1]).toBe('500')

    // Income statement (ОПиУ): explicit 0 stays "0", missing values become "—"
    expect(screen.getByText('Отчёт о прибылях и убытках (ОПиУ)')).toBeInTheDocument()
    expect(getRowCells('Выручка')[1]).toBe('400')
    expect(getRowCells('Себестоимость')[1]).toBe('0')
    expect(getRowCells('Операционные расходы')[1]).toBe('—')
    expect(getRowCells('Операционная прибыль')[1]).toBe('0')
    expect(getRowCells('Проценты к уплате')[1]).toBe('—')
    expect(getRowCells('Чистая прибыль')[1]).toBe('100')

    // Ratios: null becomes "—", explicit 0 stays "0" or "0%", column header is "Ориентир"
    expect(screen.getByRole('columnheader', { name: 'Ориентир' })).toBeInTheDocument()
    expect(screen.queryByRole('columnheader', { name: 'Норма' })).not.toBeInTheDocument()
    expect(getRowCells('Коэффициент текущей ликвидности')[1]).toBe('—')
    expect(getRowCells('Коэффициент быстрой ликвидности')[1]).toBe('0')
    expect(getRowCells('Коэффициент быстрой ликвидности')[2]).toBe('≥ 1.0')
    expect(getRowCells('ROA (рентаб. активов)')[1]).toBe('—')
    expect(getRowCells('ROE (рентаб. капитала)')[1]).toBe('0%')
    expect(getRowCells('Долг / капитал')[1]).toBe('—')
  })

  it('renders disclaimer about demonstration ratio thresholds', () => {
    render(<ReportDetails result={buildResult()} />)

    expect(
      screen.getByText(
        'Указанные пороговые значения носят демонстрационный характер и не универсальны для всех отраслей.',
      ),
    ).toBeInTheDocument()
  })
})
