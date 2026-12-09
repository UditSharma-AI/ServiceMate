"""Pydantic types for model output and conversation state.

TurnUnderstanding holds everything the assignment asks to capture for a turn. The model produces
`requests` (intent + entities). The safety-relevant fields - missing information, required tool, tool
arguments, whether confirmation is needed, workflow state - are derived in code by enrich(), because a
language model must not be able to decide that a change needs no confirmation.
"""
from __future__ import annotations

from enum import Enum
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from tools.registry import ForgetKey


class Intent(str, Enum):
    bill = "bill_enquiry"
    outage = "outage_enquiry"
    meter = "meter_reading"
    account = "account_info"
    mem_save = "memory_save"
    mem_recall = "memory_recall"
    mem_forget = "memory_forget"
    confirm = "confirm"
    deny = "deny"
    greeting = "greeting"
    oos = "out_of_scope"


class Request(BaseModel):
    """One ask, as extracted by the model."""
    model_config = ConfigDict(extra="ignore", str_strip_whitespace=True)
    intent: Intent
    month: str | None = None
    area: str | None = None
    reading: int | None = Field(None, ge=0, le=9_999_999)
    customer_id: str | None = None
    fact_key: ForgetKey | None = None
    fact_value: str | None = Field(None, max_length=160)

    @field_validator("month", "area", "customer_id", "fact_value", mode="before")
    @classmethod
    def _blank(cls, v):
        return None if isinstance(v, str) and v.strip().lower() in {"", "null", "none", "n/a", "unknown"} else v

    @field_validator("reading", mode="before")
    @classmethod
    def _num(cls, v):
        if isinstance(v, str):
            v = v.replace(",", "").strip()
            return int(v) if v.isdigit() else None
        return v


class ModelUnderstanding(BaseModel):
    """Exactly what the model must return."""
    model_config = ConfigDict(extra="ignore")
    requests: list[Request] = Field(min_length=1, max_length=4)


Status = Literal["open", "need_info", "awaiting_confirmation", "done", "refused", "failed"]


class TrackedRequest(Request):
    """A request plus its code-derived plan and progress."""
    missing: list[str] = []
    required_tool: str | None = None
    tool_args: dict = {}
    confirmation_required: bool = False
    status: Status = "open"
    outcome_tool: str | None = None
    outcome: dict = {}
    error_code: str | None = None
    error_message: str | None = None
    action_id: str | None = None


class TurnUnderstanding(BaseModel):
    requests: list[TrackedRequest]
    customer_id: str
    workflow_state: str = "idle"
    source: Literal["model", "model_repaired", "reprompt", "rules", "fast_path"] = "model"
    repairs: list[str] = []


class ReActStep(BaseModel):
    model_config = ConfigDict(extra="ignore")
    thought: str = Field("", max_length=400)
    action: str
    args: dict = {}


class StepRecord(BaseModel):
    """One think-act-observe cycle, persisted so an interrupted turn can be resumed."""
    thought: str
    action: str
    args: dict = {}
    source: Literal["model", "planner", "workflow"]
    ok: bool
    observation: str
    rejected: bool = False


class ConversationState(BaseModel):
    """Kept outside the model, in sessions.state_json, and saved after every step."""
    session_id: str
    customer_id: str
    turn_no: int = 0
    workflow: Literal["idle", "acting", "collecting", "awaiting_confirmation"] = "idle"
    requests: list[TrackedRequest] = []
    waiting_for: str | None = None       # slot name: reading | area | fact_value
    waiting_intent: Intent | None = None
    steps: list[StepRecord] = []
    last_intent: str | None = None

    def brief(self) -> str:
        """The compact form that goes into prompts."""
        out = [f"workflow: {self.workflow}"]
        if self.waiting_for:
            out.append(f"waiting for customer to give: {self.waiting_for} (for {self.waiting_intent.value})")
        return "; ".join(out)


UNDERSTAND_SCHEMA = {
    "type": "object",
    "properties": {"requests": {"type": "array", "minItems": 1, "maxItems": 3, "items": {
        "type": "object",
        "properties": {
            "intent": {"type": "string", "enum": [i.value for i in Intent]},
            "month": {"type": "string", "maxLength": 20},
            "area": {"type": "string", "maxLength": 30},
            "reading": {"type": "integer"},
            "customer_id": {"type": "string", "maxLength": 8},
            "fact_key": {"type": "string", "enum": ["preferred_name", "contact_channel", "language", "alternate_area",
                                                    "availability", "home_equipment", "note", "history", "all"]},
            "fact_value": {"type": "string", "maxLength": 80},
        },
        "required": ["intent"], "additionalProperties": False}}},
    "required": ["requests"], "additionalProperties": False,
}


def act_schema(tools: list[str]) -> dict:
    return {
        "type": "object",
        "properties": {
            "thought": {"type": "string", "maxLength": 120},
            "action": {"type": "string", "enum": tools + ["finish"]},
            "args": {"type": "object", "properties": {
                "month": {"type": "string", "maxLength": 20}, "area": {"type": "string", "maxLength": 30},
                "reading": {"type": "integer"}, "key": {"type": "string", "maxLength": 20},
                "value": {"type": "string", "maxLength": 80}}, "additionalProperties": False},
        },
        "required": ["thought", "action", "args"], "additionalProperties": False,
    }
