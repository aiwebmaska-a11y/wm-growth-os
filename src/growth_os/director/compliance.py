"""Pre-flight ad copy & creative compliance linter (Meta India Financial Services, RBI, Google, LinkedIn)."""

from __future__ import annotations

import re
from typing import Any

from pydantic import BaseModel, Field


class ComplianceIssue(BaseModel):
    severity: str                             # blocker | warning
    rule: str
    matched_text: str
    fix_suggestion: str


class ComplianceReport(BaseModel):
    passed: bool
    score: int                                # 0-100
    issues: list[ComplianceIssue] = Field(default_factory=list)
    checklist: list[str] = Field(default_factory=list)


# Patterns that trigger Meta India Financial Products & Services / Personal Attributes rejections
BLOCKER_PATTERNS: list[tuple[str, str, str]] = [
    (
        r"\b(struggling with debt|in debt|debt trap|financial crunch|need cash urgently|broke|bad credit|low cibil)\b",
        "Meta Personal Attributes / Financial Distress Policy",
        "Reframe around positive capability: e.g., 'Check your eligible personal loan limit in 60 seconds' instead of calling out debt or distress.",
    ),
    (
        r"\b(guaranteed approval|100% approval|no credit check|instant approval for everyone)\b",
        "Misleading Financial Claim (Meta & RBI Digital Lending)",
        "Use transparent eligibility phrasing: 'Subject to eligibility & CIBIL check' and state realistic decision timeline.",
    ),
    (
        r"\b(payday loan|salary advance|repay in \d+ days|7[- ]day loan|14[- ]day loan|30[- ]day loan|60[- ]day loan)\b",
        "Meta Prohibited Short-Term (<90 day) / Payday Loan Policy",
        "Explicitly state minimum repayment tenure > 90 days (e.g., 'Flexible tenure: 6 to 60 months').",
    ),
]

WARNING_PATTERNS: list[tuple[str, str, str]] = [
    (
        r"\b(zero fees|no fees|0% interest|free loan)\b",
        "Hidden Fee / Truth-in-Lending Ambiguity",
        "Disclose processing fee & APR range clearly (e.g., 'APR 11.99%–24% p.a., transparent processing fee') so ads pass review.",
    ),
    (
        r"\b(you|your)\b.*\b(loan rejected|rejected by bank|facing trouble)\b",
        "Implied Personal Attribute",
        "Speak about the product or general comparison ('Why smart borrowers compare EMI before applying') rather than accusing the viewer.",
    ),
]


def lint_ad_creative(
    text: str,
    *,
    niche: str = "Personal Loans",
    has_apr_disclosure: bool = False,
    has_tenure_over_90d: bool = False,
) -> ComplianceReport:
    """Scan ad hook, body, CTA, or script for Meta India Financial Services & RBI compliance."""
    issues: list[ComplianceIssue] = []

    for pattern, rule, fix in BLOCKER_PATTERNS:
        for m in re.finditer(pattern, text, flags=re.IGNORECASE):
            issues.append(
                ComplianceIssue(
                    severity="blocker",
                    rule=rule,
                    matched_text=m.group(0),
                    fix_suggestion=fix,
                )
            )

    for pattern, rule, fix in WARNING_PATTERNS:
        for m in re.finditer(pattern, text, flags=re.IGNORECASE):
            issues.append(
                ComplianceIssue(
                    severity="warning",
                    rule=rule,
                    matched_text=m.group(0),
                    fix_suggestion=fix,
                )
            )

    if "loan" in niche.lower() or "credit" in niche.lower() or "loan" in text.lower():
        if not has_apr_disclosure and not re.search(r"\b(apr|interest|p\.a\.|%)\b", text, re.IGNORECASE):
            issues.append(
                ComplianceIssue(
                    severity="warning",
                    rule="APR & Lender Transparency (Meta / RBI)",
                    matched_text="(missing APR / interest range)",
                    fix_suggestion="Include sample APR range (e.g., 'APR 12%–24% p.a.') and RBI-registered NBFC/partner name in primary text & landing page.",
                )
            )
        if not has_tenure_over_90d and not re.search(r"\b(months|year|years|tenure)\b", text, re.IGNORECASE):
            issues.append(
                ComplianceIssue(
                    severity="warning",
                    rule="Minimum >90-Day Tenure Disclosure (Meta Loans Policy)",
                    matched_text="(missing tenure > 90 days)",
                    fix_suggestion="State tenure explicitly (e.g., 'Tenure: 6 to 60 months') so Meta doesn't misclassify it as a <90-day payday loan.",
                )
            )

    blockers = sum(1 for i in issues if i.severity == "blocker")
    warnings = sum(1 for i in issues if i.severity == "warning")
    score = max(0, 100 - blockers * 35 - warnings * 12)

    return ComplianceReport(
        passed=(blockers == 0),
        score=score,
        issues=issues,
        checklist=[
            "Age targeting set to 18+ (mandatory for financial products)",
            "Principal RBI-registered NBFC/Bank verified in Meta Business Manager",
            "Meta Instant Form uses Conditional Logic ('Close Form' for ineligible salary/city)",
            "Repayment tenure >= 6 months (>90 days) stated on ad & landing page",
        ],
    )
