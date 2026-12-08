/** Russian display names for financial statement fields and risk metrics. */
export const FIELD_LABELS_RU: Record<string, string> = {
  totalAssets: 'Итого активов',
  currentAssets: 'Оборотные активы',
  nonCurrentAssets: 'Внеоборотные активы',
  totalLiabilities: 'Обязательства всего',
  currentLiabilities: 'Краткосрочные обязательства',
  equity: 'Собственный капитал',
  inventory: 'Запасы',
  accountsReceivable: 'Дебиторская задолженность',
  cash: 'Денежные средства',
  revenue: 'Выручка',
  costOfSales: 'Себестоимость',
  grossProfit: 'Валовая прибыль',
  operatingExpenses: 'Операционные расходы',
  operatingProfit: 'Прибыль от продаж',
  netProfit: 'Чистая прибыль',
  interestExpense: 'Проценты к уплате',
  operatingCashFlow: 'Операционный денежный поток',
  investingCashFlow: 'Инвестиционный денежный поток',
  financingCashFlow: 'Финансовый денежный поток',
  netCashFlow: 'Чистый денежный поток',
  currentRatio: 'Текущая ликвидность',
  quickRatio: 'Быстрая ликвидность',
  debtToEquity: 'Долг / капитал',
  roa: 'ROA',
  roe: 'ROE',
  ros: 'ROS',
  assetTurnover: 'Оборачиваемость активов',
  receivableToRevenue: 'Дебиторка / выручка',
  missingFields: 'Отсутствующие показатели',
}

export function getFieldLabelRu(key: string): string {
  return FIELD_LABELS_RU[key] ?? key
}
