from pydantic import BaseModel, Field


class MaterialSummary(BaseModel):
    file_id: int
    name: str
    revision: str
    kind: str
    total_parts: int
    indexed_chars: int
    partial: bool
    warnings: list[str]


class ReadingPosition(BaseModel):
    part: int = Field(gt=0)
    revision: str = Field(pattern=r'^[a-f0-9]{64}$')


class MaterialPart(BaseModel):
    part: int
    location: str
    text: str
    citation: str
    target_path: str
    first_row: int | None = None


class MaterialRead(BaseModel):
    document: MaterialSummary
    reading_part: int = 1
    parts: list[MaterialPart]
    next_call: dict | None
    boundary: str


class MaterialHit(BaseModel):
    file_id: int
    name: str
    part: int
    location: str
    revision: str
    excerpt: str
    score: int
    next_call: dict


class MaterialSearch(BaseModel):
    query: str
    hits: list[MaterialHit]
    errors: list[dict]
    documents: list[MaterialSummary]
    coverage: dict
    next_call: dict | None
    boundary: str


class DocumentQuery(BaseModel):
    query: str = Field(min_length=1, max_length=200)
    file_id: int | None = Field(default=None, gt=0)
    project_id: int | None = Field(default=None, gt=0)
    before_file_id: int | None = Field(default=None, gt=0)


class DocumentName(BaseModel):
    file_id: int
    name: str


class DocumentHit(DocumentName):
    revision: str
    parts: list[int]
    location: str
    excerpt: str


class DocumentError(DocumentName):
    error: str


class DocumentResults(BaseModel):
    terms: list[str]
    hits: list[DocumentHit]
    partial: list[DocumentName]
    errors: list[DocumentError]
    checked: int
    remaining: int
    next_before: int | None


class SourceReference(BaseModel):
    source_id: int = Field(gt=0)
    part: int = Field(gt=0)
    revision: str = Field(pattern=r'^[a-f0-9]{64}$')
    quote: str = Field(min_length=1, max_length=500)
