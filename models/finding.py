
from enum import Enum
from pydantic import BaseModel, Field


class Severity(str, Enum):
    CRITICAL = "critical"
    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"


class Category(str, Enum):
    CODE_QUALITY = "code_quality"
    PERFORMANCE = "performance"
    SECURITY = "security"


class Confidence(str, Enum):
    CONFIRMED = "confirmed"
    NEEDS_VERIFICATION = "needs_verification"


class Finding(BaseModel):

    file: str = Field(
        ...,
        min_length=1,
        description="Relative repository file path."
    )

    line_number: int = Field(
        ...,
        ge=1,
        description="Line number in the reviewed source revision."
    )

    severity: Severity

    category: Category

    title: str = Field(..., min_length=1)

    description: str = Field(..., min_length=1)

    evidence: str = Field(..., min_length=1)

    impact: str = Field(..., min_length=1)

    confidence: Confidence

    suggested_fix: str = Field(..., min_length=1)
