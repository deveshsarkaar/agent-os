"""The twelve real-estate outreach templates, in Hinglish and English.

Every template carries the same three shapes so a caller never has to compose
prose itself:

``whatsapp``      the message body sent through a WhatsApp provider;
``sms``           a short version that fits two SMS segments;
``email``         a subject and body pair.

Text is data, not code: the placeholders are the template's ``variables`` and
nothing else is substituted. Keeping the copy here means the wording can be
reviewed in one place, and a test can prove every template renders in every
channel and language.

The Hinglish copy is roman script, the way Indian brokers actually type on
WhatsApp: Hindi sentence order with English nouns, respectful "aap", and no
Devanagari, so it survives any provider that only accepts GSM-7.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Mapping

LANGUAGES = ("hinglish", "en")
CHANNELS = ("whatsapp", "email", "sms")


@dataclass(frozen=True)
class Template:
    """One outreach message in every channel and language."""

    key: str
    title: str
    description: str
    variables: tuple[str, ...]
    whatsapp: Mapping[str, str]
    sms: Mapping[str, str]
    email: Mapping[str, tuple[str, str]]


def _template(
    key: str,
    title: str,
    description: str,
    variables: tuple[str, ...],
    whatsapp: tuple[str, str],
    sms: tuple[str, str],
    email: tuple[tuple[str, str], tuple[str, str]],
) -> Template:
    """Build one template from ``(hinglish, en)`` pairs, in a fixed order."""
    return Template(
        key=key,
        title=title,
        description=description,
        variables=variables,
        whatsapp={"hinglish": whatsapp[0], "en": whatsapp[1]},
        sms={"hinglish": sms[0], "en": sms[1]},
        email={"hinglish": email[0], "en": email[1]},
    )


TEMPLATES: tuple[Template, ...] = (
    _template(
        key="portal_lead_reply",
        title="Portal lead reply",
        description=(
            "First reply to a 99acres, Housing.com or MagicBricks enquiry, sent "
            "within minutes so the lead does not go cold."
        ),
        variables=("lead_name", "project_name", "property_type", "agent_name", "agent_phone"),
        whatsapp=(
            "Namaste {lead_name} ji,\n\n"
            "Aapki {project_name} ke liye enquiry hum tak pahunch gayi hai. "
            "Abhi {project_name} mein {property_type} ke limited options available hain.\n\n"
            "Main {agent_name} hoon. Aap apni requirement bata dein, main 2-3 sahi options "
            "bhej deta hoon.\n\n"
            "- {agent_name}, {agent_phone}",
            "Hi {lead_name},\n\n"
            "Thanks for your enquiry about {project_name}. We have a limited set of "
            "{property_type} options available right now.\n\n"
            "I'm {agent_name}. Tell me what you're looking for and I'll send two or three "
            "options that actually fit.\n\n"
            "- {agent_name}, {agent_phone}",
        ),
        sms=(
            "Namaste {lead_name}, {project_name} ({property_type}) ki enquiry mil gayi hai. "
            "{agent_name} ({agent_phone}) aapko matching options bhejenge.",
            "Hi {lead_name}, thanks for your {project_name} ({property_type}) enquiry. "
            "{agent_name} ({agent_phone}) will send matching options shortly.",
        ),
        email=(
            (
                "{project_name}: aapki enquiry par options ready hain",
                "Namaste {lead_name} ji,\n\n"
                "{project_name} ke liye aapki enquiry hum tak pahunch gayi hai. Dhanyavaad.\n\n"
                "Abhi {project_name} mein {property_type} ke limited options hain. Aap apna "
                "budget aur preferred area bata dein, to main sirf wahi options bhejunga jo "
                "aapke kaam ke hain.\n\n"
                "Is email ka reply kar dein ya {agent_phone} par message kar dein - main aaj "
                "hi options bhej dunga.\n\n"
                "Dhanyavaad,\n{agent_name}\n{agent_phone}",
            ),
            (
                "{project_name}: options for your enquiry",
                "Hi {lead_name},\n\n"
                "Thanks for your enquiry about {project_name}.\n\n"
                "We currently have a limited set of {property_type} options. If you share "
                "your budget and preferred area, I'll send only the options that fit.\n\n"
                "Reply to this email or message me on {agent_phone} and I'll send them today.\n\n"
                "Thanks,\n{agent_name}\n{agent_phone}",
            ),
        ),
    ),
    _template(
        key="budget_area_query",
        title="Budget and area query",
        description=(
            "Qualifying question when a lead has shown interest but not yet said "
            "what they can spend or where they want to buy."
        ),
        variables=("lead_name", "project_name", "agent_name"),
        whatsapp=(
            "Namaste {lead_name} ji,\n\n"
            "{project_name} ke liye aapka interest note kar liya. Sahi options chunne ke "
            "liye do cheezein bata dein:\n"
            "1. Budget (lakh ya crore mein)\n"
            "2. Area ya locality jo aap prefer karte hain\n\n"
            "Aapka reply milte hi main matching options bhej dunga.\n\n"
            "- {agent_name}",
            "Hi {lead_name},\n\n"
            "Noted your interest in {project_name}. To shortlist properly, could you share "
            "two things:\n"
            "1. Your budget (in lakh or crore)\n"
            "2. The area or locality you prefer\n\n"
            "I'll send matching options as soon as you reply.\n\n"
            "- {agent_name}",
        ),
        sms=(
            "Namaste {lead_name}, {project_name} ke liye budget aur preferred area bata "
            "dein - main matching options bhej dunga. - {agent_name}",
            "Hi {lead_name}, please share your budget and preferred area for {project_name} "
            "and I'll send matching options. - {agent_name}",
        ),
        email=(
            (
                "{project_name}: budget aur area confirm kar lein",
                "Namaste {lead_name} ji,\n\n"
                "{project_name} ke liye aapka interest note kar liya.\n\n"
                "Sahi options shortlist karne ke liye do cheezein chahiye: aapka budget "
                "(lakh ya crore mein) aur preferred area ya locality.\n\n"
                "Reply kar dein, main usi din matching options bhej dunga.\n\n"
                "Dhanyavaad,\n{agent_name}",
            ),
            (
                "{project_name}: your budget and preferred area",
                "Hi {lead_name},\n\n"
                "Noted your interest in {project_name}.\n\n"
                "To shortlist properly I need two things: your budget (in lakh or crore) and "
                "the area or locality you prefer.\n\n"
                "Reply here and I'll send matching options the same day.\n\n"
                "Thanks,\n{agent_name}",
            ),
        ),
    ),
    _template(
        key="price_sheet",
        title="Price sheet and floor plans",
        description=(
            "Sends the current price sheet link with the price range stated up front, "
            "so the lead does not have to ask for it."
        ),
        variables=("lead_name", "project_name", "price_range", "price_sheet_url", "agent_name"),
        whatsapp=(
            "Namaste {lead_name} ji,\n\n"
            "{project_name} ki price sheet aur floor plans yahan hain:\n{price_sheet_url}\n\n"
            "Current range: {price_range}. Rates builder ke hisaab se change ho sakte hain, "
            "isliye booking se pehle confirm kar lena better hai.\n\n"
            "Koi specific unit dekhni ho to batayein.\n\n"
            "- {agent_name}",
            "Hi {lead_name},\n\n"
            "Here is the {project_name} price sheet with floor plans:\n{price_sheet_url}\n\n"
            "Current range: {price_range}. Rates change with the builder's revisions, so it "
            "is worth confirming before you book.\n\n"
            "Tell me if you want a specific unit looked at.\n\n"
            "- {agent_name}",
        ),
        sms=(
            "Namaste {lead_name}, {project_name} ki price sheet: {price_sheet_url} "
            "(range {price_range}). Koi unit dekhni ho to batayein. - {agent_name}",
            "Hi {lead_name}, {project_name} price sheet: {price_sheet_url} "
            "(range {price_range}). Ask me about any specific unit. - {agent_name}",
        ),
        email=(
            (
                "{project_name}: price sheet aur floor plans",
                "Namaste {lead_name} ji,\n\n"
                "{project_name} ki price sheet aur floor plans is link par hain:\n"
                "{price_sheet_url}\n\n"
                "Current range {price_range} hai. Rates builder ke revisions ke saath badalte "
                "hain, isliye booking se pehle current rate confirm kar lein.\n\n"
                "Koi specific unit ya floor dekhna ho to batayein, main uski details bhej dunga.\n\n"
                "Dhanyavaad,\n{agent_name}",
            ),
            (
                "{project_name}: price sheet and floor plans",
                "Hi {lead_name},\n\n"
                "The {project_name} price sheet and floor plans are here:\n{price_sheet_url}\n\n"
                "The current range is {price_range}. Rates move with the builder's revisions, "
                "so please confirm the current rate before booking.\n\n"
                "If you want a specific unit or floor, tell me and I'll send its details.\n\n"
                "Thanks,\n{agent_name}",
            ),
        ),
    ),
    _template(
        key="site_visit_confirm",
        title="Site visit confirmation",
        description=(
            "Confirms a booked visit with time, address and the host's number, and asks "
            "the lead to call on arrival."
        ),
        variables=(
            "lead_name", "project_name", "visit_time", "site_address", "agent_name", "agent_phone",
        ),
        whatsapp=(
            "Namaste {lead_name} ji,\n\n"
            "{project_name} ki site visit confirm ho gayi hai.\n\n"
            "Kab: {visit_time}\n"
            "Kahan: {site_address}\n\n"
            "Aapke host: {agent_name}, {agent_phone}. Pahunchne par call kar dein.\n\n"
            "Time badalna ho to pehle bata dein, main adjust kar dunga.",
            "Hi {lead_name},\n\n"
            "Your {project_name} site visit is confirmed.\n\n"
            "When: {visit_time}\n"
            "Where: {site_address}\n\n"
            "Your host: {agent_name}, {agent_phone}. Call on arrival.\n\n"
            "If you need a different time, tell me in advance and I'll adjust it.",
        ),
        sms=(
            "Namaste {lead_name}, {project_name} site visit confirm: {visit_time}, "
            "{site_address}. Host {agent_name} {agent_phone}.",
            "Hi {lead_name}, {project_name} site visit confirmed: {visit_time}, "
            "{site_address}. Host {agent_name} {agent_phone}.",
        ),
        email=(
            (
                "{project_name}: site visit confirm - {visit_time}",
                "Namaste {lead_name} ji,\n\n"
                "{project_name} ki aapki site visit confirm ho gayi hai.\n\n"
                "Kab: {visit_time}\n"
                "Kahan: {site_address}\n"
                "Aapke host: {agent_name}, {agent_phone}\n\n"
                "Pahunchne par {agent_phone} par call kar dein.\n\n"
                "Time badalna ho to pehle bata dein.\n\n"
                "Dhanyavaad,\n{agent_name}",
            ),
            (
                "{project_name}: site visit confirmed - {visit_time}",
                "Hi {lead_name},\n\n"
                "Your {project_name} site visit is confirmed.\n\n"
                "When: {visit_time}\n"
                "Where: {site_address}\n"
                "Your host: {agent_name}, {agent_phone}\n\n"
                "Call {agent_phone} when you arrive.\n\n"
                "If you need to change the time, tell me in advance.\n\n"
                "Thanks,\n{agent_name}",
            ),
        ),
    ),
    _template(
        key="site_visit_reminder",
        title="Site visit reminder",
        description="Short reminder the evening before or the morning of a booked visit.",
        variables=("lead_name", "project_name", "visit_time", "site_address", "agent_name"),
        whatsapp=(
            "Namaste {lead_name} ji,\n\n"
            "Reminder: {project_name} ki site visit {visit_time} ko hai.\n\n"
            "Address: {site_address}\n"
            "Aapke host: {agent_name}\n\n"
            "Aane mein koi dikkat ho to pehle bata dein, main time adjust kar dunga.",
            "Hi {lead_name},\n\n"
            "Reminder: your {project_name} site visit is at {visit_time}.\n\n"
            "Address: {site_address}\n"
            "Your host: {agent_name}\n\n"
            "If coming is difficult, tell me in advance and I'll adjust the time.",
        ),
        sms=(
            "Namaste {lead_name}, reminder: {project_name} site visit {visit_time} ko hai. "
            "{site_address}. - {agent_name}",
            "Hi {lead_name}, reminder: {project_name} site visit is at {visit_time}. "
            "{site_address}. - {agent_name}",
        ),
        email=(
            (
                "Yaad dilana: {project_name} site visit - {visit_time}",
                "Namaste {lead_name} ji,\n\n"
                "Yaad dilana chahta hoon: {project_name} ki site visit {visit_time} ko hai.\n\n"
                "Address: {site_address}\n"
                "Aapke host: {agent_name}\n\n"
                "Koi dikkat ho to pehle bata dein.\n\n"
                "Dhanyavaad,\n{agent_name}",
            ),
            (
                "Reminder: {project_name} site visit - {visit_time}",
                "Hi {lead_name},\n\n"
                "A reminder that your {project_name} site visit is at {visit_time}.\n\n"
                "Address: {site_address}\n"
                "Your host: {agent_name}\n\n"
                "Tell me in advance if anything gets in the way.\n\n"
                "Thanks,\n{agent_name}",
            ),
        ),
    ),
    _template(
        key="no_show_followup",
        title="No-show follow-up",
        description=(
            "Sent after a missed visit, without blame, offering a reschedule link so the "
            "lead can pick a new slot themselves."
        ),
        variables=("lead_name", "project_name", "visit_time", "reschedule_url", "agent_name"),
        whatsapp=(
            "Namaste {lead_name} ji,\n\n"
            "Aaj {visit_time} ki {project_name} site visit par aap nahi aa paaye. Koi baat "
            "nahi - traffic ya plan change ho jata hai.\n\n"
            "Apne hisaab se naya time chun lein: {reschedule_url}\n"
            "Ya mujhe reply kar dein, main slot book kar dunga.\n\n"
            "- {agent_name}",
            "Hi {lead_name},\n\n"
            "You couldn't make the {project_name} visit at {visit_time}. No problem - traffic "
            "and plans change.\n\n"
            "Pick a new time that suits you: {reschedule_url}\n"
            "Or just reply and I'll book the slot for you.\n\n"
            "- {agent_name}",
        ),
        sms=(
            "Namaste {lead_name}, aaj {visit_time} ki {project_name} visit miss ho gayi. Naya "
            "time yahan chunein: {reschedule_url} - {agent_name}",
            "Hi {lead_name}, the {project_name} visit at {visit_time} was missed. Pick a new "
            "time here: {reschedule_url} - {agent_name}",
        ),
        email=(
            (
                "{project_name}: naya site visit time chun lein",
                "Namaste {lead_name} ji,\n\n"
                "Aaj {visit_time} ki {project_name} site visit par aap nahi aa paaye. Koi "
                "baat nahi.\n\n"
                "Apne hisaab se naya time chun lein: {reschedule_url}\n\n"
                "Ya is email ka reply kar dein, main slot book kar dunga.\n\n"
                "Dhanyavaad,\n{agent_name}",
            ),
            (
                "{project_name}: pick a new site visit time",
                "Hi {lead_name},\n\n"
                "You couldn't make the {project_name} visit at {visit_time}. No problem at all.\n\n"
                "Pick a new time that suits you: {reschedule_url}\n\n"
                "Or reply to this email and I'll book it for you.\n\n"
                "Thanks,\n{agent_name}",
            ),
        ),
    ),
    _template(
        key="post_visit_followup",
        title="Post-visit follow-up",
        description=(
            "Thanks the lead after a visit, asks for their honest reaction and offers "
            "alternatives instead of pushing the same unit."
        ),
        variables=("lead_name", "project_name", "agent_name", "agent_phone"),
        whatsapp=(
            "Namaste {lead_name} ji,\n\n"
            "{project_name} ki site visit ke liye dhanyavaad. Property kaisi lagi - koi sawal "
            "ya concern hai?\n\n"
            "Agar kuch aur options dekhne hain to bata dein. Main aapke budget ke andar 2-3 "
            "aur options bhej sakta hoon.\n\n"
            "- {agent_name}, {agent_phone}",
            "Hi {lead_name},\n\n"
            "Thanks for visiting {project_name}. How did it feel - any questions or concerns?\n\n"
            "If you'd like to see more options, tell me. I can send two or three more within "
            "your budget.\n\n"
            "- {agent_name}, {agent_phone}",
        ),
        sms=(
            "Namaste {lead_name}, {project_name} visit ke liye dhanyavaad. Property kaisi "
            "lagi? Koi sawal ho to batayein. - {agent_name} {agent_phone}",
            "Hi {lead_name}, thanks for visiting {project_name}. How did it feel? Any "
            "questions, just ask. - {agent_name} {agent_phone}",
        ),
        email=(
            (
                "{project_name}: visit ke baad aapka feedback",
                "Namaste {lead_name} ji,\n\n"
                "{project_name} ki site visit ke liye dhanyavaad.\n\n"
                "Property kaisi lagi? Koi sawal, concern ya comparison chahiye to bata dein. "
                "Agar ye unit fit nahi baith rahi, to main aapke budget ke andar 2-3 aur "
                "options bhej sakta hoon.\n\n"
                "Aap {agent_phone} par bhi message kar sakte hain.\n\n"
                "Dhanyavaad,\n{agent_name}",
            ),
            (
                "{project_name}: your feedback after the visit",
                "Hi {lead_name},\n\n"
                "Thanks for visiting {project_name}.\n\n"
                "How did it feel? If you have questions, concerns or want a comparison, tell "
                "me. And if this unit doesn't fit, I can send two or three more within your "
                "budget.\n\n"
                "You can also message me on {agent_phone}.\n\n"
                "Thanks,\n{agent_name}",
            ),
        ),
    ),
    _template(
        key="price_drop",
        title="Price drop alert",
        description=(
            "Tells a lead who already enquired that the rate came down, with the old and "
            "new price and how long the new rate holds."
        ),
        variables=(
            "lead_name", "project_name", "old_price", "new_price", "valid_until", "agent_name",
        ),
        whatsapp=(
            "Namaste {lead_name} ji,\n\n"
            "{project_name} mein price revise hui hai:\n"
            "Pehle: {old_price}\n"
            "Ab: {new_price}\n\n"
            "Ye rate {valid_until} tak valid hai. Aap pehle dekh chuke hain, isliye batana "
            "zaroori laga.\n\n"
            "- {agent_name}",
            "Hi {lead_name},\n\n"
            "The {project_name} price has been revised:\n"
            "Before: {old_price}\n"
            "Now: {new_price}\n\n"
            "This rate holds until {valid_until}. You had already looked at it, so I thought "
            "you should know.\n\n"
            "- {agent_name}",
        ),
        sms=(
            "Namaste {lead_name}, {project_name} ka price {old_price} se {new_price} ho gaya "
            "hai. {valid_until} tak valid. - {agent_name}",
            "Hi {lead_name}, the {project_name} price moved from {old_price} to {new_price}. "
            "Valid until {valid_until}. - {agent_name}",
        ),
        email=(
            (
                "{project_name}: price revise hui - {new_price}",
                "Namaste {lead_name} ji,\n\n"
                "{project_name} mein price revise hui hai.\n\n"
                "Pehle: {old_price}\n"
                "Ab: {new_price}\n"
                "Valid: {valid_until} tak\n\n"
                "Aap pehle is project ko dekh chuke hain, isliye ye update bhej raha hoon. "
                "Naye rate par unit availability confirm karne ke liye reply kar dein.\n\n"
                "Dhanyavaad,\n{agent_name}",
            ),
            (
                "{project_name}: price revised to {new_price}",
                "Hi {lead_name},\n\n"
                "The {project_name} price has been revised.\n\n"
                "Before: {old_price}\n"
                "Now: {new_price}\n"
                "Valid until: {valid_until}\n\n"
                "You had already looked at this project, so here is the update. Reply and "
                "I'll confirm unit availability at the new rate.\n\n"
                "Thanks,\n{agent_name}",
            ),
        ),
    ),
    _template(
        key="rent_reminder",
        title="Rent reminder",
        description=(
            "Polite rent reminder for a tenant, with the amount, due date and a payment "
            "link, and an out if they have already paid."
        ),
        variables=("tenant_name", "property_name", "rent_amount", "due_date", "payment_link"),
        whatsapp=(
            "Namaste {tenant_name} ji,\n\n"
            "{property_name} ka rent {rent_amount} {due_date} tak due hai.\n\n"
            "Payment link: {payment_link}\n\n"
            "Agar payment ho chuka hai to is message ko ignore kar dein. Koi dikkat ho to "
            "batayein.",
            "Hi {tenant_name},\n\n"
            "The {property_name} rent of {rent_amount} is due by {due_date}.\n\n"
            "Payment link: {payment_link}\n\n"
            "If you have already paid, please ignore this message. Tell me if anything is "
            "difficult.",
        ),
        sms=(
            "Namaste {tenant_name}, {property_name} ka rent {rent_amount} {due_date} tak due "
            "hai. Pay: {payment_link}",
            "Hi {tenant_name}, {property_name} rent of {rent_amount} is due by {due_date}. "
            "Pay: {payment_link}",
        ),
        email=(
            (
                "{property_name}: rent {due_date} tak due hai",
                "Namaste {tenant_name} ji,\n\n"
                "{property_name} ka rent {rent_amount} {due_date} tak due hai.\n\n"
                "Payment link: {payment_link}\n\n"
                "Agar payment ho chuka hai to is email ko ignore kar dein. Kisi bhi dikkat "
                "ke liye reply kar dein.\n\n"
                "Dhanyavaad",
            ),
            (
                "Rent reminder - {property_name} ({due_date})",
                "Hi {tenant_name},\n\n"
                "The {property_name} rent of {rent_amount} is due by {due_date}.\n\n"
                "Payment link: {payment_link}\n\n"
                "If you have already paid, please ignore this email. Reply if anything is "
                "difficult.\n\n"
                "Thanks",
            ),
        ),
    ),
    _template(
        key="nri_followup",
        title="NRI follow-up",
        description=(
            "Follow-up for an overseas buyer: a video walkthrough instead of a physical "
            "visit, and a slot in their own time."
        ),
        variables=("lead_name", "project_name", "agent_name", "video_call_url"),
        whatsapp=(
            "Namaste {lead_name} ji,\n\n"
            "Aap India se bahar hain, isliye main aapke time ke hisaab se baat kar sakta hoon. "
            "{project_name} ka virtual walkthrough video call par ho sakta hai:\n"
            "{video_call_url}\n\n"
            "Apna convenient slot bata dein (IST mein), main confirm kar dunga. Documents, "
            "agreement aur payment sab online ho jayega.\n\n"
            "- {agent_name}",
            "Hi {lead_name},\n\n"
            "Since you're outside India, I can work around your time zone. I can do a live "
            "video walkthrough of {project_name} instead of a physical visit:\n"
            "{video_call_url}\n\n"
            "Send me a slot that suits you (IST) and I'll confirm it. Documents, agreement "
            "and payment can all be completed online.\n\n"
            "- {agent_name}",
        ),
        sms=(
            "Namaste {lead_name}, {project_name} ka virtual walkthrough video call par kar "
            "sakte hain: {video_call_url}. Apna slot batayein. - {agent_name}",
            "Hi {lead_name}, we can do a live video walkthrough of {project_name}: "
            "{video_call_url}. Send a slot that suits you. - {agent_name}",
        ),
        email=(
            (
                "{project_name}: aapke time zone par video walkthrough",
                "Namaste {lead_name} ji,\n\n"
                "Aap India se bahar hain, isliye {project_name} ka virtual walkthrough video "
                "call par kar sakte hain:\n{video_call_url}\n\n"
                "Apna convenient slot bata dein (IST mein), main confirm kar dunga. Documents, "
                "agreement aur payment sab online process ho jayega.\n\n"
                "Dhanyavaad,\n{agent_name}",
            ),
            (
                "{project_name}: a video walkthrough in your time zone",
                "Hi {lead_name},\n\n"
                "Since you're outside India, we can do a live video walkthrough of "
                "{project_name}:\n{video_call_url}\n\n"
                "Send me a slot that suits you (IST) and I'll confirm it. Documents, the "
                "agreement and payment can all be handled online.\n\n"
                "Thanks,\n{agent_name}",
            ),
        ),
    ),
    _template(
        key="loan_eligibility",
        title="Home loan eligibility",
        description=(
            "Indicative loan eligibility and EMI for a lead, worded so the figure is never "
            "mistaken for a bank approval."
        ),
        variables=("lead_name", "loan_amount", "emi_amount", "bank_name", "agent_name"),
        whatsapp=(
            "Namaste {lead_name} ji,\n\n"
            "Home loan par ek update: {bank_name} ke saath {loan_amount} tak eligibility "
            "check ho sakti hai, approx EMI {emi_amount} per month.\n\n"
            "Ye indicative hai - final approval bank ke documents aur credit check par depend "
            "karta hai. Paperwork mein main help kar sakta hoon.\n\n"
            "- {agent_name}",
            "Hi {lead_name},\n\n"
            "A home loan update: with {bank_name}, eligibility can go up to {loan_amount}, "
            "at roughly {emi_amount} per month.\n\n"
            "This is indicative - final approval depends on the bank's document check and "
            "credit review. I can help with the paperwork.\n\n"
            "- {agent_name}",
        ),
        sms=(
            "Namaste {lead_name}, {loan_amount} home loan par approx EMI {emi_amount}/month "
            "({bank_name}). Indicative hai, final bank decide karega. - {agent_name}",
            "Hi {lead_name}, up to {loan_amount} home loan at about {emi_amount}/month "
            "({bank_name}). Indicative only, the bank decides. - {agent_name}",
        ),
        email=(
            (
                "Home loan eligibility - approx {loan_amount}",
                "Namaste {lead_name} ji,\n\n"
                "{bank_name} ke saath {loan_amount} tak home loan eligibility check ho sakti "
                "hai, approx EMI {emi_amount} per month.\n\n"
                "Ye figure indicative hai. Final approval bank ke documents, income proof aur "
                "credit check par depend karta hai.\n\n"
                "Aap chahein to main documents ki list bhej doon aur application process mein "
                "help kar doon.\n\n"
                "Dhanyavaad,\n{agent_name}",
            ),
            (
                "Home loan eligibility - about {loan_amount}",
                "Hi {lead_name},\n\n"
                "With {bank_name}, home loan eligibility can go up to {loan_amount}, at "
                "roughly {emi_amount} per month.\n\n"
                "That figure is indicative. Final approval depends on the bank's document "
                "check, income proof and credit review.\n\n"
                "If you want, I can send the document list and help with the application.\n\n"
                "Thanks,\n{agent_name}",
            ),
        ),
    ),
    _template(
        key="review_request",
        title="Review request",
        description=(
            "Asks a happy client for a one-minute review, and gives an unhappy one a "
            "private way to raise it first."
        ),
        variables=("lead_name", "project_name", "review_url", "agent_name"),
        whatsapp=(
            "Namaste {lead_name} ji,\n\n"
            "{project_name} ke saath aapka experience kaisa raha? Aapka feedback dusre buyers "
            "ki madad karta hai.\n\n"
            "Ek minute lagega: {review_url}\n\n"
            "Agar kuch theek nahi laga ho to pehle mujhe bata dein - main theek karne ki "
            "koshish karunga.\n\n"
            "- {agent_name}",
            "Hi {lead_name},\n\n"
            "How was your experience with {project_name}? Your feedback helps other buyers.\n\n"
            "It takes a minute: {review_url}\n\n"
            "If something didn't feel right, tell me first - I'd rather fix it.\n\n"
            "- {agent_name}",
        ),
        sms=(
            "Namaste {lead_name}, {project_name} ke experience par 1 minute ka review dein: "
            "{review_url} - {agent_name}",
            "Hi {lead_name}, would you leave a one-minute review of {project_name}? "
            "{review_url} - {agent_name}",
        ),
        email=(
            (
                "{project_name}: ek minute ka review?",
                "Namaste {lead_name} ji,\n\n"
                "{project_name} ke saath aapka experience kaisa raha?\n\n"
                "Agar sab theek raha, to ek minute ka review bada help karega:\n{review_url}\n\n"
                "Aur agar kuch theek nahi laga, to pehle mujhe bata dein - main theek karne "
                "ki koshish karunga.\n\n"
                "Dhanyavaad,\n{agent_name}",
            ),
            (
                "{project_name}: a one-minute review?",
                "Hi {lead_name},\n\n"
                "How was your experience with {project_name}?\n\n"
                "If it went well, a one-minute review would help a lot:\n{review_url}\n\n"
                "And if something didn't feel right, tell me first - I'd rather fix it.\n\n"
                "Thanks,\n{agent_name}",
            ),
        ),
    ),
)
