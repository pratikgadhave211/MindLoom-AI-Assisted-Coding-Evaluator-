from pydantic import BaseModel, StrictBool


class Prompt(BaseModel):
    prompt: str
    request_id: str | None = None

class FileSave(BaseModel):
    path: str
    content: str
    expected_version: str

class SubmissionRequest(BaseModel):
    request_id: str

class AttemptRequest(BaseModel):
    challenge_id: str | None = None

class ApprovalDecision(BaseModel):
    call_id: str
    approval_id: str
    approved: StrictBool
