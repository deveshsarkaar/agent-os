"""HubSpot CRM v3 contacts, deals and deal notes, using a private app token."""

from datetime import UTC, date, datetime
from typing import Annotated, Callable

from pydantic import (
    BaseModel,
    ConfigDict,
    EmailStr,
    Field,
    ValidationError,
    model_validator,
)

from ._crm_writeback import StageValue, resolve_stage, stage_map, writeback_result
from .base import Adapter, AdapterResult, IntegrationError

_RECORD_ID = r"^[1-9][0-9]{0,29}$"


class _ContactFields(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    first_name: str | None = Field(default=None, serialization_alias="firstname")
    last_name: str | None = Field(default=None, serialization_alias="lastname")
    phone: str | None = None
    company: str | None = None


class _CreateContact(_ContactFields):
    email: EmailStr


class _UpdateContact(_ContactFields):
    contact_id: Annotated[str, Field(pattern=_RECORD_ID)]
    email: EmailStr | None = None


class _DealNote(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    deal_id: Annotated[str, Field(pattern=_RECORD_ID, max_length=30)]
    body: Annotated[str, Field(min_length=1, max_length=65536)]


class _DealStage(BaseModel):
    """Move one deal to a pipeline stage, named by ID or by label."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    deal_id: Annotated[str, Field(pattern=_RECORD_ID, max_length=30)]
    stage_id: Annotated[str, Field(pattern=_RECORD_ID, max_length=30)] | None = None
    stage_label: Annotated[str, Field(min_length=1, max_length=120)] | None = None
    pipeline_id: Annotated[str, Field(pattern=_RECORD_ID, max_length=30)] | None = None

    @model_validator(mode="after")
    def _one_stage_reference(self) -> "_DealStage":
        if (self.stage_id is None) == (self.stage_label is None):
            raise ValueError("provide exactly one of stage_id or stage_label")
        return self


class _DealSearch(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    query: Annotated[str, Field(min_length=1, max_length=200)]
    limit: Annotated[int, Field(ge=1, le=20)] = 5
    pipeline_id: Annotated[str, Field(pattern=_RECORD_ID, max_length=30)] | None = None


class _DealCreate(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    dealname: Annotated[str, Field(min_length=1, max_length=200)]
    stage_id: Annotated[str, Field(pattern=_RECORD_ID, max_length=30)] | None = None
    pipeline_id: Annotated[str, Field(pattern=_RECORD_ID, max_length=30)] | None = None
    amount: Annotated[str, Field(pattern=r"^[0-9]{1,12}(\.[0-9]{1,2})?$")] | None = None
    close_date: date | None = None
    description: Annotated[str, Field(max_length=2000)] | None = None


class _StageWrite(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    deal_id: Annotated[str, Field(pattern=_RECORD_ID, max_length=30)]
    stage: StageValue


_ACTIONS: dict[str, tuple[type[BaseModel], str, str]] = {
    "hubspot_create_contact": (
        _CreateContact,
        "Create a HubSpot contact with a unique email.",
        "_create_contact",
    ),
    "hubspot_update_contact": (
        _UpdateContact,
        "Update supplied fields on an existing HubSpot contact by CRM ID.",
        "_update_contact",
    ),
    "hubspot_create_deal_note": (
        _DealNote,
        "Add a note to an existing HubSpot deal by CRM ID.",
        "_deal_note",
    ),
    "hubspot_update_deal_stage": (
        _DealStage,
        "Move an existing deal to a pipeline stage, by stage ID or by stage label.",
        "_update_deal_stage",
    ),
    "hubspot_find_deal": (
        _DealSearch,
        "Search deals by name text and return their IDs, stages and pipelines.",
        "_find_deal",
    ),
    "hubspot_update_lead_stage": (
        _StageWrite,
        "Write one canonical pipeline stage back to a HubSpot deal.",
        "_update_lead_stage",
    ),
    "hubspot_create_deal": (
        _DealCreate,
        "Create a deal, optionally in a given pipeline and stage.",
        "_create_deal",
    ),
}


class HubSpotAdapter(Adapter):
    key = "hubspot"
    department = "sales"
    auth = ("HUBSPOT_ACCESS_TOKEN",)
    base_url = "https://api.hubapi.com"

    def tools(self) -> list[dict]:
        return [
            {
                "name": name,
                "description": description,
                "input_schema": model.model_json_schema(),
            }
            for name, (model, description, _handler) in _ACTIONS.items()
        ]

    def _execute(self, action: str, params: dict) -> AdapterResult:
        model, _description, handler_name = _ACTIONS[action]
        try:
            args = model.model_validate(params)
        except ValidationError:
            raise IntegrationError(f"{self.key}: invalid input for {action}") from None
        handler: Callable[[str, BaseModel], AdapterResult] = getattr(self, handler_name)
        return handler(action, args)

    def _headers(self) -> dict:
        return {"Authorization": f"Bearer {self.secret('HUBSPOT_ACCESS_TOKEN')}"}

    def _create_contact(self, action: str, args: _CreateContact) -> AdapterResult:
        properties = args.model_dump(by_alias=True, exclude_none=True)
        raw = self.json(self.call("POST", "/crm/v3/objects/contacts",
                                  headers=self._headers(), json={"properties": properties}))
        return self.result(action, self._record_id(raw), raw)

    def _update_contact(self, action: str, args: _UpdateContact) -> AdapterResult:
        properties = args.model_dump(by_alias=True, exclude={"contact_id"}, exclude_none=True)
        if not properties:
            raise IntegrationError(f"{self.key}: provide at least one contact field to update")
        raw = self.json(self.call("PATCH", f"/crm/v3/objects/contacts/{args.contact_id}",
                                  headers=self._headers(), json={"properties": properties}))
        return self.result(action, self._record_id(raw), raw)

    def _deal_note(self, action: str, args: _DealNote) -> AdapterResult:
        raw = self.json(self.call(
            "POST",
            "/crm/v3/objects/notes",
            headers=self._headers(),
            json={
                "properties": {
                    "hs_timestamp": datetime.now(UTC)
                    .isoformat(timespec="milliseconds")
                    .replace("+00:00", "Z"),
                    "hs_note_body": args.body,
                },
                "associations": [
                    {
                        "to": {"id": int(args.deal_id)},
                        "types": [
                            {
                                "associationCategory": "HUBSPOT_DEFINED",
                                "associationTypeId": 214,
                            }
                        ],
                    }
                ],
            },
        ))
        return self.result(action, self._record_id(raw), raw)

    def _update_deal_stage(self, action: str, args: _DealStage) -> AdapterResult:
        stage = args.stage_id or self._stage_id_for_label(args.stage_label or "", args.pipeline_id)
        raw = self.json(self.call(
            "PATCH",
            f"/crm/v3/objects/deals/{args.deal_id}",
            headers=self._headers(),
            json={"properties": {"dealstage": stage}},
        ))
        return self.result(action, self._record_id(raw), raw)

    def _update_lead_stage(self, action: str, args: _StageWrite) -> AdapterResult:
        value = resolve_stage(self.key, stage_map(self.key), args.stage)
        raw = self.json(self.call(
            "PATCH",
            f"/crm/v3/objects/deals/{args.deal_id}",
            headers=self._headers(),
            json={"properties": {"dealstage": value}},
        ))
        return writeback_result(self.key, action, args.deal_id, args.stage, value, raw)

    def _find_deal(self, action: str, args: _DealSearch) -> AdapterResult:
        body: dict = {
            "query": args.query,
            "limit": args.limit,
            "properties": ["dealname", "dealstage", "pipeline", "amount", "closedate"],
        }
        if args.pipeline_id:
            body["filterGroups"] = [{
                "filters": [{"propertyName": "pipeline", "operator": "EQ",
                             "value": args.pipeline_id}],
            }]
        raw = self.json(self.call("POST", "/crm/v3/objects/deals/search",
                                  headers=self._headers(), json=body))
        results = raw.get("results")
        if not isinstance(results, list):
            raise IntegrationError(f"{self.key}: response lacks deal results")
        first = results[0].get("id") if results and isinstance(results[0], dict) else None
        if first is None:
            return self.result(action, None, raw)
        return self.result(action, self._record_id({"id": first}), raw)

    def _create_deal(self, action: str, args: _DealCreate) -> AdapterResult:
        properties = {"dealname": args.dealname}
        if args.stage_id:
            properties["dealstage"] = args.stage_id
        if args.pipeline_id:
            properties["pipeline"] = args.pipeline_id
        if args.amount is not None:
            properties["amount"] = args.amount
        if args.close_date is not None:
            properties["closedate"] = args.close_date.isoformat()
        if args.description is not None:
            properties["description"] = args.description
        raw = self.json(self.call("POST", "/crm/v3/objects/deals",
                                  headers=self._headers(), json={"properties": properties}))
        return self.result(action, self._record_id(raw), raw)

    def _stage_id_for_label(self, label: str, pipeline_id: str | None) -> str:
        """Resolve one stage label to its ID, refusing anything ambiguous."""
        params = {"pipelineId": pipeline_id} if pipeline_id else None
        raw = self.json(self.call("GET", "/crm/v3/pipelines/deals",
                                  headers=self._headers(), params=params))
        pipelines = raw.get("results")
        if not isinstance(pipelines, list):
            raise IntegrationError(f"{self.key}: response lacks deal pipelines")
        wanted = label.strip().casefold()
        ids = {
            str(stage.get("id"))
            for pipeline in pipelines if isinstance(pipeline, dict)
            # The provider filters by pipelineId, but a label must never
            # resolve across pipelines even if it answers with all of them.
            if pipeline_id is None or str(pipeline.get("id")) == pipeline_id
            for stage in (pipeline.get("stages") or []) if isinstance(stage, dict)
            if str(stage.get("label", "")).strip().casefold() == wanted
            and str(stage.get("id", "")).isdigit()
        }
        if len(ids) != 1:
            raise IntegrationError(
                f"{self.key}: stage label matches no single pipeline stage"
            )
        return ids.pop()

    def _record_id(self, raw: dict) -> str:
        record_id = raw.get("id")
        if (
            raw.get("status") == "error"
            or not isinstance(record_id, str)
            or not record_id.isascii()
            or not record_id.isdigit()
        ):
            raise IntegrationError(f"{self.key}: response did not confirm a record ID")
        return record_id


ADAPTER = HubSpotAdapter()
