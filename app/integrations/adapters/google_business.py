"""Google Business Profile reviews: list a location's reviews, reply to one.

Provider notes, from Google's Business Profile v4 reference:

* ``accounts.locations.reviews.list`` is
  ``GET https://mybusiness.googleapis.com/v4/{parent=accounts/*/locations/*}/reviews``
  with optional ``pageSize`` (maximum 50), ``pageToken`` and ``orderBy``
  (``rating``, ``rating desc`` or ``updateTime desc``).
* ``accounts.locations.reviews.updateReply`` is
  ``PUT https://mybusiness.googleapis.com/v4/{name=accounts/*/locations/*/reviews/*}/reply``
  with a ``ReviewReply`` body; it creates the reply when the review has none.
* Both need an OAuth 2.0 access token carrying
  ``https://www.googleapis.com/auth/business.manage`` and only work for a
  verified location.

Every identifier fills exactly one URL path segment, so each one is validated
before it is placed in a path, and a provider error is reported by status code
only: no request URL and no credential ever reaches an error message.
"""

from __future__ import annotations

import re

from .base import Adapter, AdapterResult, IntegrationError

_SEGMENT = re.compile(r"[A-Za-z0-9_-]{1,128}")
_REVIEW = re.compile(r"[A-Za-z0-9_-]{1,256}")
_ORDERS = ("rating", "rating desc", "updateTime desc")
_MAX_COMMENT = 4096


def _segment(provider: str, value: object, name: str) -> str:
    if not isinstance(value, str) or not _SEGMENT.fullmatch(value):
        raise IntegrationError(f"{provider}: invalid or missing {name}")
    return value


class GoogleBusinessAdapter(Adapter):
    key = "google_business"
    department = "content"
    auth = ("GOOGLE_BUSINESS_PROFILE_ACCESS_TOKEN",)
    base_url = "https://mybusiness.googleapis.com"

    def tools(self) -> list[dict]:
        return [
            {
                "name": "google_business_list_reviews",
                "description": (
                    "List the reviews of one verified Google Business Profile "
                    "location, with its average rating and review count."
                ),
                "input_schema": {
                    "type": "object",
                    "properties": {
                        "account_id": {
                            "type": "string",
                            "pattern": "^[A-Za-z0-9_-]{1,128}$",
                            "description": "Business Profile account ID, without the 'accounts/' prefix.",
                        },
                        "location_id": {
                            "type": "string",
                            "pattern": "^[A-Za-z0-9_-]{1,128}$",
                            "description": "Verified location ID, without the 'locations/' prefix.",
                        },
                        "page_size": {
                            "type": "integer",
                            "minimum": 1,
                            "maximum": 50,
                            "description": "Reviews per page; the provider's maximum is 50.",
                        },
                        "page_token": {
                            "type": "string",
                            "minLength": 1,
                            "description": "nextPageToken from a previous page.",
                        },
                        "order_by": {
                            "type": "string",
                            "enum": list(_ORDERS),
                            "description": "Provider sort order; defaults to newest update first.",
                        },
                    },
                    "required": ["account_id", "location_id"],
                    "additionalProperties": False,
                },
            },
            {
                "name": "google_business_reply_to_review",
                "description": (
                    "Create or replace the public reply to one review on a "
                    "verified location."
                ),
                "input_schema": {
                    "type": "object",
                    "properties": {
                        "account_id": {
                            "type": "string",
                            "pattern": "^[A-Za-z0-9_-]{1,128}$",
                            "description": "Business Profile account ID.",
                        },
                        "location_id": {
                            "type": "string",
                            "pattern": "^[A-Za-z0-9_-]{1,128}$",
                            "description": "Verified location ID.",
                        },
                        "review_id": {
                            "type": "string",
                            "pattern": "^[A-Za-z0-9_-]{1,256}$",
                            "description": "Review ID from google_business_list_reviews.",
                        },
                        "comment": {
                            "type": "string",
                            "minLength": 1,
                            "maxLength": _MAX_COMMENT,
                            "description": "Reply text published on the location's profile.",
                        },
                    },
                    "required": ["account_id", "location_id", "review_id", "comment"],
                    "additionalProperties": False,
                },
            },
        ]

    def _execute(self, action: str, params: dict) -> AdapterResult:
        token = self.secret(self.auth[0])
        account = _segment(self.key, params.get("account_id"), "account_id")
        location = _segment(self.key, params.get("location_id"), "location_id")
        parent = f"/v4/accounts/{account}/locations/{location}"
        headers = {"Authorization": f"Bearer {token}"}
        if action == "google_business_list_reviews":
            query: dict[str, object] = {}
            page_size = params.get("page_size")
            if page_size is not None:
                if type(page_size) is not int or not 1 <= page_size <= 50:
                    raise IntegrationError(f"{self.key}: invalid page_size")
                query["pageSize"] = page_size
            page_token = params.get("page_token")
            if page_token is not None:
                if not isinstance(page_token, str) or not 1 <= len(page_token) <= 4096:
                    raise IntegrationError(f"{self.key}: invalid page_token")
                query["pageToken"] = page_token
            order = params.get("order_by")
            if order is not None:
                if order not in _ORDERS:
                    raise IntegrationError(f"{self.key}: invalid order_by")
                query["orderBy"] = order
            payload = self.json(self.call("GET", f"{parent}/reviews", headers=headers, params=query))
            reviews = payload.get("reviews")
            if reviews is not None and not isinstance(reviews, list):
                raise IntegrationError(f"{self.key}: invalid reviews response")
            cursor = payload.get("nextPageToken")
            return self.result(action, cursor if isinstance(cursor, str) else "", payload)
        review = params.get("review_id")
        if not isinstance(review, str) or not _REVIEW.fullmatch(review):
            raise IntegrationError(f"{self.key}: invalid or missing review_id")
        comment = params.get("comment")
        if not isinstance(comment, str) or not comment.strip() or len(comment) > _MAX_COMMENT:
            raise IntegrationError(f"{self.key}: comment must be 1-4096 characters")
        payload = self.json(
            self.call(
                "PUT", f"{parent}/reviews/{review}/reply",
                headers=headers, json={"comment": comment},
            )
        )
        updated = payload.get("updateTime")
        return self.result(action, updated if isinstance(updated, str) else review, payload)


ADAPTER = GoogleBusinessAdapter()
