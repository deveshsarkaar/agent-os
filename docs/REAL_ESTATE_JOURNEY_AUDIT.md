# Real-estate journey audit (base: platform-foundation)

End-to-end coverage for every real-estate journey against the code on
`platform-foundation`, in `tests/test_real_estate_journeys.py`. Deep
flows that exist only in open PR #168 (`app/realestate`: builder
projects/units/price sheets, channel partners/commissions, leases/rent
invoices/maintenance, NRI desk, portal intake) are **not duplicated**
here; the table says exactly which part of each journey awaits that
merge.

| Journey | Covered on base (tested end to end) | Awaits PR #168 |
|---|---|---|
| Buyer | Lead intake + same-day dedupe, property match, visit book/complete, follow-up task, status pipeline new→won, sold excluded from match, reports totals | Portal lead intake events |
| Seller | Listing create, price update, match visibility, sold blocks booking/match and pending-visit reschedule/completion (cancel still allowed), archive idempotent | — |
| Landlord | Rental listing (`property_type=rent`, monthly price), tenant lead, visit, follow-up, type-filtered inventory | Leases, rent invoices, maintenance tickets |
| Tenant | Intake, contacted→qualified→visit_booked, visit, overdue follow-up flips due once (no sending) | Lease, rent payment, maintenance |
| Builder | Units as listings, top-5 match, one unit sold hides only that unit, active-unit filter | Projects, units, price sheets |
| Channel partner | Partner-sourced lead (`source=channel-partner:<name>`), per-source dedupe, visit, source visible in lead list | Partner records, lead assignment, commission |
| NRI | International phone intake, tz-aware visit slot stored as UTC, email follow-up, no invented options when nothing matches | NRI desk / timezone-aware scheduled replies |

## Gaps found on base and fixed in this change

1. **Lead status pipeline had no API.** `app/leads/status.py` existed
   but nothing exposed it and `GET /api/leads` did not return `status`,
   so no journey could move a lead to won/lost. Added
   `PATCH /api/leads/{id}/status` (tenant-scoped: cross-tenant 404,
   unknown status 422, illegal move 409, same status idempotent) and
   `status`/`status_changed_at` in the lead list.
2. **Won leads still got follow-up touches.** `app/followups.py`
   excluded only `closed`/`lost`; a `won` lead kept receiving due
   touches and hot-lead call alerts. Terminal stages are now
   `won`/`lost`/`closed` for both `due_touch` and `needs_call`.
3. **Pending visits on a sold/archived property could be rescheduled
   or completed.** Booking already rejected non-active properties;
   reschedule and `completed` outcome now conflict (409) too, while
   cancel/no-show stay allowed so the queue can be cleaned up.
4. **Lead intake accepted non-positive budgets and over-long fields**
   (a 500 on VARCHAR-enforcing backends). Budget must be > 0 and
   name/source/message lengths mirror the columns (422).

## Known base limitations (not fixed here)

- Same buyer arriving via two sources on one day creates two leads
  (dedupe key is phone+source+day); cross-source merge is not on base.
- `visits_completed` in reports counts by slot day, not completion day
  (documented in `app/reports/metrics.py`); a visit completed early
  for a future slot appears in that slot's window.
- No rental/lease, commission, builder-project or NRI-desk entities on
  base — all in PR #168, to be re-audited after it merges.
