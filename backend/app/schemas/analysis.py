"""Analysis Pydantic schemas."""
from datetime import datetime
from typing import Any, List, Optional

from pydantic import BaseModel, Field


class BalanceSheetSchema(BaseModel):
    totalAssets: Optional[float] = None
    currentAssets: Optional[float] = None
    nonCurrentAssets: Optional[float] = None
    totalLiabilities: Optional[float] = None
    currentLiabilities: Optional[float] = None
    equity: Optional[float] = None
    inventory: Optional[float] = None
    accountsReceivable: Optional[float] = None
    cash: Optional[float] = None


class IncomeStatementSchema(BaseModel):
    revenue: Optional[float] = None
    costOfSales: Optional[float] = None
    grossProfit: Optional[float] = None
    operatingExpenses: Optional[float] = None
    operatingProfit: Optional[float] = None
    netProfit: Optional[float] = None
    interestExpense: Optional[float] = None


class CashFlowStatementSchema(BaseModel):
    operatingCashFlow: Optional[float] = None
    investingCashFlow: Optional[float] = None
    financingCashFlow: Optional[float] = None
    netCashFlow: Optional[float] = None


class FinancialRatiosSchema(BaseModel):
    currentRatio: Optional[float] = None
    quickRatio: Optional[float] = None
    roa: Optional[float] = None
    roe: Optional[float] = None
    ros: Optional[float] = None
    debtToEquity: Optional[float] = None
    assetTurnover: Optional[float] = None


class AnalysisMetaSchema(BaseModel):
    period: Optional[str] = None
    isIncomplete: bool = False
    missingFields: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


class RiskOut(BaseModel):
    id: int
    level: str
    title: str
    description: str
    recommendation: str
    metric: Optional[str] = None
    value: Optional[float] = None
    threshold: Optional[float] = None


class AnalysisResultSchema(BaseModel):
    id: int
    documentId: int
    createdAt: datetime
    balanceSheet: BalanceSheetSchema
    incomeStatement: IncomeStatementSchema
    cashFlowStatement: CashFlowStatementSchema
    ratios: FinancialRatiosSchema
    risks: List[RiskOut] = Field(default_factory=list)
    summary: str = ""
    meta: AnalysisMetaSchema = Field(default_factory=AnalysisMetaSchema)


class AnalysisSummarySchema(BaseModel):
    totalDocuments: int
    totalRisks: int
    criticalRisks: int
    averageRiskScore: float
    trend: List[Any] = Field(default_factory=list)


def analysis_to_out(a) -> AnalysisResultSchema:
    """Convert SQLAlchemy Analysis model to AnalysisResultSchema."""
    bs = a.balance_sheet or {}
    inc = a.income_statement or {}
    cf = a.cash_flow_statement or {}
    rat = a.ratios or {}
    raw_meta = getattr(a, "meta", None) or {}

    risks = []
    for r in (a.risks or []):
        risks.append(RiskOut(
            id=r.id,
            level=r.level.value if hasattr(r.level, "value") else str(r.level),
            title=r.title,
            description=r.description,
            recommendation=r.recommendation,
            metric=r.metric,
            value=r.value,
            threshold=r.threshold,
        ))

    return AnalysisResultSchema(
        id=a.id,
        documentId=a.document_id,
        createdAt=a.created_at,
        balanceSheet=BalanceSheetSchema(**{k: bs.get(k) for k in BalanceSheetSchema.model_fields}),
        incomeStatement=IncomeStatementSchema(**{k: inc.get(k) for k in IncomeStatementSchema.model_fields}),
        cashFlowStatement=CashFlowStatementSchema(**{k: cf.get(k) for k in CashFlowStatementSchema.model_fields}),
        ratios=FinancialRatiosSchema(**{k: rat.get(k) for k in FinancialRatiosSchema.model_fields}),
        risks=risks,
        summary=a.summary or "",
        meta=AnalysisMetaSchema(**raw_meta),
    )
