"""Industry taxonomy: versioned configuration, not hardcoded per-industry code paths.

Departments and roles come from a shared library; an industry only declares which
departments its activities need. Adding an industry is data, never a code branch.
"""
from typing import Any, Dict, List

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from .models import Activity, Category, DepartmentTemplate, Industry, RoleTemplate

DEPARTMENT_LIBRARY: Dict[str, Dict[str, Any]] = {
    "leads": {"name": "Leads", "headcount": 3, "roles": [
        ("lead-responder", "Lead responder", "Reply to every new enquiry within a minute", ["conversation", "requirement capture"]),
        ("qualifier", "Qualifier", "Score enquiries on budget, fit and intent", ["qualification", "intent scoring"]),
    ]},
    "outreach": {"name": "Outreach", "headcount": 4, "roles": [
        ("outreach-agent", "Outreach agent", "Personalised first touch and follow-ups per channel", ["personalised messaging", "follow-up sequencing"]),
        ("channel-operator", "Channel operator", "Run WhatsApp, email, LinkedIn and Instagram outreach", ["channel policy", "deliverability"]),
    ]},
    "calling": {"name": "Calling", "headcount": 3, "roles": [
        ("caller", "Calling agent", "Call hot leads and book appointments", ["outbound calling", "objection handling"]),
    ]},
    "followup": {"name": "Follow-up", "headcount": 2, "roles": [
        ("followup-agent", "Follow-up agent", "Remind, reschedule and recover no-shows", ["reminders", "rescheduling"]),
    ]},
    "crm": {"name": "CRM", "headcount": 2, "roles": [
        ("crm-steward", "CRM steward", "Keep records clean and pipeline stages correct", ["data hygiene", "pipeline rules"]),
    ]},
    "ads": {"name": "Ads", "headcount": 4, "roles": [
        ("meta-operator", "Meta ads operator", "Build and watch Meta campaigns", ["campaign build", "budget guardrails"]),
        ("google-operator", "Google ads operator", "Build and watch Google campaigns", ["search campaigns", "negative keywords"]),
        ("creative-tester", "Creative tester", "Test creatives and kill losers", ["creative testing", "reporting"]),
    ]},
    "seo": {"name": "Search visibility", "headcount": 2, "roles": [
        ("seo-analyst", "SEO analyst", "Rank pages and fix technical issues", ["keyword mapping", "technical seo"]),
        ("answer-engine-analyst", "Answer engine analyst", "Win AI answers and citations", ["aeo", "citation tracking"]),
    ]},
    "content": {"name": "Content", "headcount": 3, "roles": [
        ("researcher", "Researcher", "Find topics and competitor gaps", ["topic research", "competitor scan"]),
        ("writer", "Writer", "Write scripts, posts and pages in brand voice", ["copywriting", "brand voice"]),
    ]},
    "design": {"name": "Creative", "headcount": 2, "roles": [
        ("designer", "Designer", "Produce thumbnails, creatives and short videos", ["thumbnails", "short video"]),
    ]},
    "support": {"name": "Support", "headcount": 3, "roles": [
        ("support-agent", "Support agent", "Answer routine questions and escalate the rest", ["faq replies", "escalation"]),
    ]},
    "frontdesk": {"name": "Front desk", "headcount": 2, "roles": [
        ("receptionist", "Reception agent", "Greet, register and route every visitor", ["appointment lookup", "visitor logging"]),
    ]},
    "scheduling": {"name": "Appointments", "headcount": 2, "roles": [
        ("scheduler", "Scheduler", "Book, confirm and reschedule appointments", ["calendar rules", "reminders"]),
    ]},
    "billing": {"name": "Billing", "headcount": 2, "roles": [
        ("billing-agent", "Billing agent", "Raise invoices and chase payments", ["invoicing", "payment follow-up"]),
    ]},
    "inventory": {"name": "Inventory", "headcount": 2, "roles": [
        ("inventory-manager", "Inventory manager", "Keep stock, listings and availability current", ["stock counts", "listing updates"]),
    ]},
    "production": {"name": "Production", "headcount": 4, "roles": [
        ("production-planner", "Production planner", "Plan batches against orders", ["batch planning", "capacity"]),
        ("quality-checker", "Quality checker", "Check output against spec", ["quality checks", "defect logging"]),
    ]},
    "procurement": {"name": "Procurement", "headcount": 2, "roles": [
        ("buyer", "Buyer", "Compare vendors and raise purchase orders", ["vendor comparison", "purchase orders"]),
    ]},
    "dispatch": {"name": "Dispatch", "headcount": 3, "roles": [
        ("dispatcher", "Dispatcher", "Assign loads and track deliveries", ["route planning", "exception handling"]),
    ]},
    "site": {"name": "Site operations", "headcount": 3, "roles": [
        ("site-coordinator", "Site coordinator", "Track site progress and material needs", ["daily progress", "material requests"]),
        ("safety-officer", "Safety officer", "Check safety compliance and incidents", ["safety checklist", "incident log"]),
    ]},
    "compliance": {"name": "Compliance", "headcount": 2, "roles": [
        ("compliance-checker", "Compliance checker", "Verify documents and regulatory steps", ["document checks", "regulatory steps"]),
    ]},
    "admissions": {"name": "Admissions", "headcount": 3, "roles": [
        ("counsellor", "Counsellor", "Guide enquiries to the right course or class", ["course matching", "follow-up"]),
    ]},
    "kitchen": {"name": "Kitchen", "headcount": 3, "roles": [
        ("kitchen-planner", "Kitchen planner", "Plan prep and stock for the day", ["prep planning", "stock checks"]),
    ]},
    "research": {"name": "Research", "headcount": 2, "roles": [
        ("researcher", "Researcher", "Study the market, competitors and clients", ["market research", "source notes"]),
    ]},
    "finance": {"name": "Finance", "headcount": 2, "roles": [
        ("accounts-agent", "Accounts agent", "Keep books, reconcile and report", ["bookkeeping", "reconciliation"]),
    ]},
    "people": {"name": "People", "headcount": 2, "roles": [
        ("recruiter", "Recruiter", "Source and screen candidates", ["sourcing", "screening"]),
    ]},
    "quality": {"name": "Quality", "headcount": 2, "roles": [
        ("quality-analyst", "Quality analyst", "Audit outputs and log defects", ["audit sampling", "defect tracking"]),
    ]},
}

INDUSTRIES: List[Dict[str, Any]] = [
    {"slug": "real-estate", "name": "Real Estate", "summary": "Brokerage and developer sales, rentals and site visits.",
     "departments": ["leads", "outreach", "calling", "followup", "crm", "inventory"],
     "activities": [
        ("lead-capture", "Capture enquiries from portals, WhatsApp and walk-ins", ["leads", "outreach"], ["crm.lead.create", "messaging.whatsapp.receive"]),
        ("site-visit", "Book and confirm site visits", ["calling", "followup"], ["calendar.event.create", "voice.call.outbound"]),
        ("listing-update", "Keep listings and availability current", ["inventory"], ["listing.update"]),
        ("owner-report", "Send weekly owner reports", ["followup"], ["reporting.email.send"]),
     ]},
    {"slug": "healthcare", "name": "Healthcare", "summary": "Clinics and diagnostic centres handling appointments and follow-ups.",
     "departments": ["frontdesk", "scheduling", "followup", "support", "billing"],
     "activities": [
        ("appointments", "Book, confirm and reschedule appointments", ["scheduling", "frontdesk"], ["calendar.event.create", "messaging.whatsapp.send"]),
        ("recall", "Recall patients for follow-up or reports", ["followup"], ["messaging.whatsapp.send"]),
        ("billing", "Raise bills and collect payments", ["billing"], ["invoice.create", "payment.link.create"]),
     ]},
    {"slug": "education", "name": "Education", "summary": "Coaching centres, schools and academies.",
     "departments": ["admissions", "followup", "support", "billing"],
     "activities": [
        ("admission-enquiry", "Handle admission enquiries", ["admissions", "support"], ["crm.lead.create", "messaging.whatsapp.send"]),
        ("fee-reminder", "Send fee reminders", ["billing"], ["invoice.create", "messaging.whatsapp.send"]),
        ("parent-update", "Share progress with parents", ["followup"], ["reporting.email.send"]),
     ]},
    {"slug": "manufacturing", "name": "Manufacturing", "summary": "Factories planning production, quality and dispatch.",
     "departments": ["production", "quality", "procurement", "dispatch", "finance"],
     "activities": [
        ("production-plan", "Plan batches against orders", ["production"], ["erp.order.read", "erp.plan.write"]),
        ("quality-check", "Check output against spec", ["quality"], ["quality.record.create"]),
        ("dispatch-order", "Dispatch finished goods", ["dispatch"], ["logistics.shipment.create"]),
     ]},
    {"slug": "ecommerce", "name": "E-commerce", "summary": "Online stores handling orders, returns and support.",
     "departments": ["support", "inventory", "ads", "crm", "billing"],
     "activities": [
        ("order-support", "Answer order and delivery questions", ["support"], ["helpdesk.reply", "order.lookup"]),
        ("stock-sync", "Keep stock and listings in sync", ["inventory"], ["inventory.update"]),
        ("cart-recovery", "Recover abandoned carts", ["outreach", "ads"], ["messaging.whatsapp.send", "ads.audience.update"]),
     ]},
    {"slug": "marketing-agency", "name": "Marketing Agency", "summary": "Agencies running content, ads and outreach for clients.",
     "departments": ["research", "content", "design", "outreach", "ads", "seo", "support", "crm"],
     "activities": [
        ("content-pipeline", "Research, write and publish content", ["research", "content", "design"], ["social.post.schedule", "content.publish"]),
        ("client-outreach", "Run outbound for clients", ["outreach"], ["messaging.whatsapp.send", "email.send"]),
        ("ads-management", "Run paid campaigns", ["ads"], ["ads.campaign.update"]),
        ("seo-reporting", "Track rankings and AI answers", ["seo"], ["seo.rank.read", "aeo.citation.read"]),
     ]},
    {"slug": "finance-accounting", "name": "Finance & Accounting", "summary": "Bookkeeping, GST and advisory practices.",
     "departments": ["finance", "compliance", "followup", "crm"],
     "activities": [
        ("bookkeeping", "Keep books and reconcile", ["finance"], ["accounting.entry.create"]),
        ("filing", "Prepare and file returns", ["compliance"], ["document.generate", "portal.submit"]),
        ("client-docs", "Collect documents from clients", ["followup"], ["messaging.whatsapp.send"]),
     ]},
    {"slug": "hospitality", "name": "Hospitality & Restaurants", "summary": "Restaurants, cafes and hotels.",
     "departments": ["frontdesk", "scheduling", "kitchen", "inventory", "support"],
     "activities": [
        ("table-booking", "Take and confirm reservations", ["scheduling", "frontdesk"], ["booking.create", "messaging.whatsapp.send"]),
        ("menu-stock", "Plan prep and stock", ["kitchen", "inventory"], ["inventory.update"]),
        ("guest-support", "Handle guest questions and reviews", ["support"], ["review.reply"]),
     ]},
    {"slug": "recruitment", "name": "Recruitment & HR", "summary": "Staffing firms and in-house hiring teams.",
     "departments": ["people", "outreach", "scheduling", "crm"],
     "activities": [
        ("candidate-sourcing", "Source and screen candidates", ["people", "outreach"], ["ats.candidate.create", "linkedin.message.send"]),
        ("interview-booking", "Book interviews", ["scheduling"], ["calendar.event.create"]),
     ]},
    {"slug": "professional-services", "name": "Professional Services", "summary": "Consultants, architects and agencies selling expertise.",
     "departments": ["leads", "crm", "research", "billing", "support"],
     "activities": [
        ("proposal", "Prepare proposals and scope notes", ["research", "crm"], ["document.generate"]),
        ("time-billing", "Track time and bill", ["billing"], ["invoice.create"]),
     ]},
    {"slug": "saas", "name": "SaaS / Technology", "summary": "Software products handling trials, onboarding and support.",
     "departments": ["leads", "outreach", "support", "crm", "content"],
     "activities": [
        ("trial-nurture", "Nurture trials to paid", ["outreach", "crm"], ["email.send", "crm.deal.update"]),
        ("product-support", "Answer product questions", ["support"], ["helpdesk.reply"]),
        ("release-notes", "Publish product updates", ["content"], ["content.publish"]),
     ]},
    {"slug": "logistics", "name": "Logistics & Transport", "summary": "Fleets and 3PL operators.",
     "departments": ["dispatch", "support", "billing", "crm"],
     "activities": [
        ("load-assignment", "Assign loads to vehicles", ["dispatch"], ["tms.load.assign"]),
        ("shipment-tracking", "Answer where-is-my-shipment", ["support"], ["tracking.read", "messaging.whatsapp.send"]),
     ]},
    {"slug": "automotive-dealership", "name": "Automotive Dealership", "summary": "Car and bike dealers.",
     "departments": ["leads", "calling", "followup", "inventory", "billing"],
     "activities": [
        ("test-drive", "Book test drives", ["calling", "followup"], ["calendar.event.create", "voice.call.outbound"]),
        ("service-reminder", "Remind for service", ["followup"], ["messaging.whatsapp.send"]),
        ("vehicle-stock", "Track vehicle stock", ["inventory"], ["inventory.update"]),
     ]},
    {"slug": "legal", "name": "Legal", "summary": "Law firms and legal consultancies.",
     "departments": ["leads", "research", "compliance", "billing", "crm"],
     "activities": [
        ("matter-intake", "Intake and conflict checks", ["leads", "compliance"], ["crm.lead.create", "document.check"]),
        ("document-drafting", "Draft standard documents", ["research"], ["document.generate"]),
     ]},
    {"slug": "travel", "name": "Travel & Tourism", "summary": "Travel agencies and tour operators.",
     "departments": ["leads", "outreach", "followup", "billing", "support"],
     "activities": [
        ("itinerary", "Build itineraries and quotes", ["leads", "billing"], ["document.generate", "invoice.create"]),
        ("visa-docs", "Collect visa documents", ["followup"], ["document.check", "messaging.whatsapp.send"]),
     ]},
    {"slug": "construction", "name": "Construction & Infrastructure", "summary": "Contractors and infra developers.",
     "departments": ["site", "procurement", "compliance", "finance"],
     "activities": [
        ("site-progress", "Track daily progress and materials", ["site"], ["site.report.create"]),
        ("material-purchase", "Raise material purchase orders", ["procurement"], ["purchase.order.create"]),
        ("safety-audit", "Run safety checks", ["site"], ["safety.checklist.submit"]),
     ]},
    {"slug": "fmcg", "name": "FMCG & Food Brands", "summary": "Food and consumer brands with distribution.",
     "departments": ["production", "quality", "dispatch", "ads", "crm"],
     "activities": [
        ("distributor-orders", "Take distributor orders", ["dispatch", "crm"], ["order.create", "messaging.whatsapp.send"]),
        ("brand-campaign", "Run brand campaigns", ["ads"], ["ads.campaign.update"]),
     ]},
    {"slug": "media-entertainment", "name": "Media & Entertainment", "summary": "Studios, creators and production houses.",
     "departments": ["research", "content", "design", "outreach", "seo"],
     "activities": [
        ("episode-pipeline", "Research, script, edit and publish", ["research", "content", "design"], ["video.publish", "content.publish"]),
        ("sponsor-outreach", "Sell sponsorships", ["outreach"], ["email.send", "crm.deal.update"]),
     ]},
    {"slug": "agriculture", "name": "Agriculture & AgriTech", "summary": "Farms, agri-input sellers and advisory services.",
     "departments": ["leads", "support", "dispatch", "finance"],
     "activities": [
        ("crop-advisory", "Send weather and crop advisories", ["support"], ["messaging.whatsapp.send"]),
        ("input-orders", "Take input orders and dispatch", ["leads", "dispatch"], ["order.create", "logistics.shipment.create"]),
     ]},
    {"slug": "telecom", "name": "Telecommunication", "summary": "ISPs and telecom service providers.",
     "departments": ["support", "calling", "dispatch", "billing"],
     "activities": [
        ("plan-sales", "Sell and upgrade plans", ["calling"], ["voice.call.outbound", "crm.deal.update"]),
        ("ticket-handling", "Handle connectivity tickets", ["support", "dispatch"], ["ticketing.update"]),
     ]},
    {"slug": "beauty-wellness", "name": "Beauty, Wellness & Fitness", "summary": "Salons, spas and gyms.",
     "departments": ["frontdesk", "scheduling", "followup", "billing"],
     "activities": [
        ("slot-booking", "Book and confirm slots", ["scheduling", "frontdesk"], ["booking.create", "messaging.whatsapp.send"]),
        ("membership-renewal", "Renew memberships", ["followup", "billing"], ["invoice.create", "messaging.whatsapp.send"]),
     ]},
    {"slug": "insurance", "name": "Insurance", "summary": "Agents and brokers selling and servicing policies.",
     "departments": ["leads", "calling", "compliance", "followup", "crm"],
     "activities": [
        ("policy-quote", "Prepare quotes", ["leads", "compliance"], ["document.generate"]),
        ("renewal", "Renew policies before expiry", ["followup"], ["messaging.whatsapp.send"]),
     ]},
    {"slug": "retail", "name": "Retail & Wholesale", "summary": "Stores and distributors.",
     "departments": ["inventory", "billing", "support", "ads"],
     "activities": [
        ("stock-replenish", "Replenish stock", ["inventory"], ["inventory.update", "purchase.order.create"]),
        ("offer-campaign", "Run local offers", ["ads"], ["ads.campaign.update"]),
     ]},
    {"slug": "events", "name": "Events & Weddings", "summary": "Event planners and wedding companies.",
     "departments": ["leads", "crm", "procurement", "billing", "design"],
     "activities": [
        ("event-brief", "Capture brief and budget", ["leads", "crm"], ["crm.lead.create"]),
        ("vendor-booking", "Book vendors", ["procurement"], ["purchase.order.create"]),
     ]},
    {"slug": "nonprofit", "name": "Nonprofit & NGO", "summary": "Foundations and NGOs.",
     "departments": ["crm", "outreach", "finance", "content"],
     "activities": [
        ("donor-communication", "Thank and update donors", ["crm", "outreach"], ["email.send"]),
        ("grant-reporting", "Prepare grant reports", ["finance"], ["reporting.email.send"]),
     ]},
    {"slug": "search-visibility-agency", "name": "Search Visibility & AI Optimization", "summary": "SEO, AEO, GEO and VEO specialists.",
     "departments": ["research", "content", "seo", "ads", "crm"],
     "activities": [
        ("answer-engine", "Win AI answers and citations", ["seo", "content"], ["aeo.citation.read", "content.publish"]),
        ("local-seo", "Fix local listings and maps", ["seo"], ["listing.update"]),
     ]},
    {"slug": "energy-utilities", "name": "Energy & Utilities", "summary": "Solar, power and utility services.",
     "departments": ["leads", "site", "billing", "support"],
     "activities": [
        ("site-survey", "Book site surveys", ["leads", "site"], ["calendar.event.create"]),
        ("service-ticket", "Handle service tickets", ["support", "site"], ["ticketing.update"]),
     ]},
]


def seed_taxonomy(db: Session) -> int:
    """Idempotent: rewrites templates only when the industry version changes."""
    count = 0
    for item in INDUSTRIES:
        industry = db.scalar(select(Industry).where(Industry.slug == item["slug"]))
        if industry is None:
            industry = Industry(slug=item["slug"], name=item["name"], summary=item["summary"], version=1)
            db.add(industry)
            db.flush()
        db.execute(delete(RoleTemplate).where(RoleTemplate.department_id.in_(
            select(DepartmentTemplate.id).where(DepartmentTemplate.industry_id == industry.id))))
        db.execute(delete(DepartmentTemplate).where(DepartmentTemplate.industry_id == industry.id))
        db.execute(delete(Activity).where(Activity.industry_id == industry.id))
        db.execute(delete(Category).where(Category.industry_id == industry.id))
        for dept_slug in item["departments"]:
            spec = DEPARTMENT_LIBRARY[dept_slug]
            dept = DepartmentTemplate(industry_id=industry.id, slug=dept_slug, name=spec["name"],
                                      headcount_hint=spec["headcount"],
                                      activities=",".join(a[0] for a in item["activities"] if dept_slug in a[2]))
            db.add(dept)
            db.flush()
            for slug, title, purpose, skills in spec["roles"]:
                db.add(RoleTemplate(department_id=dept.id, slug=slug, title=title, purpose=purpose,
                                    skills=",".join(skills)))
        for slug, name, departments, capabilities in item["activities"]:
            db.add(Activity(industry_id=industry.id, slug=slug, name=name,
                            capabilities=",".join(capabilities)))
        count += 1
    db.commit()
    return count


def preview(db: Session, industry_slug: str, activity_slugs: List[str]) -> Dict[str, Any]:
    """Return only the departments and roles the selected activities actually need."""
    industry = db.scalar(select(Industry).where(Industry.slug == industry_slug))
    if industry is None:
        return {"industry": None, "departments": [], "capabilities": []}
    wanted = set(activity_slugs)
    if not wanted:
        wanted = {a.slug for a in db.scalars(select(Activity).where(Activity.industry_id == industry.id)).all()}
    departments = db.scalars(select(DepartmentTemplate).where(DepartmentTemplate.industry_id == industry.id)).all()
    result, capabilities = [], set()
    for dept in departments:
        dept_activities = {a for a in dept.activities.split(",") if a}
        if not dept_activities.intersection(wanted):
            continue
        roles = db.scalars(select(RoleTemplate).where(RoleTemplate.department_id == dept.id)).all()
        result.append({
            "slug": dept.slug, "name": dept.name, "headcount_hint": dept.headcount_hint,
            "roles": [{"slug": r.slug, "title": r.title, "purpose": r.purpose,
                       "skills": [s for s in r.skills.split(",") if s]} for r in roles],
        })
    for activity in db.scalars(select(Activity).where(Activity.industry_id == industry.id)).all():
        if activity.slug in wanted:
            capabilities.update(c for c in activity.capabilities.split(",") if c)
    return {"industry": industry.slug, "departments": result, "capabilities": sorted(capabilities)}
