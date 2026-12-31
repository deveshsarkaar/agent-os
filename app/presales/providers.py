"""Provider interfaces for presales dispatch and reply drafting.

Dispatch (voice call / WhatsApp send) is behind an interface whose
only built-in implementation is honestly ``not_connected``: approving
a queued item records the approval and the not-connected state, it
never fabricates a placed call or a sent message.  A real telephony /
WhatsApp adapter (owned elsewhere) plugs in by implementing the same
``dispatch`` shape and being passed to the service functions.

Drafting is Gemini-only: with ``GEMINI_API_KEY`` set, replies are
drafted by Gemini; without it, deterministic templates in the buyer's
language are used and labelled ``drafted_by="template"``.  No other
model provider is consulted.  Optional lead scoring (e.g. Jev) is an
injected callable used for scoring only; by default no scorer is
configured and the score is reported as ``None`` / ``not_configured``.
"""
from __future__ import annotations

import os
from typing import Any, Callable, Dict, Optional, Protocol


class DispatchProvider(Protocol):
    name: str
    connected: bool

    def dispatch(self, kind: str, payload: Dict[str, Any]) -> Dict[str, Any]:
        """Attempt one approved dispatch; return a status dict."""
        ...


class NotConnectedProvider:
    """Default provider: no telephony/WhatsApp account is wired here."""

    name = "not_connected"
    connected = False

    def dispatch(self, kind: str, payload: Dict[str, Any]) -> Dict[str, Any]:
        return {
            "status": "approved_not_connected",
            "provider": self.name,
            "detail": ("%s approved but no %s provider is connected; "
                       "nothing was sent" % (kind, kind)),
        }


def default_provider() -> DispatchProvider:
    return NotConnectedProvider()


def provider_status() -> Dict[str, Any]:
    """Honest connection state for the presales status endpoint."""
    return {
        "voice": {"connected": False, "provider": "not_connected"},
        "whatsapp": {"connected": False, "provider": "not_connected"},
        "gemini_drafting": {
            "configured": bool(os.getenv("GEMINI_API_KEY")),
            "model": os.getenv("GEMINI_MODEL", "gemini-2.5-flash"),
        },
        "scoring": {"configured": False, "provider": "not_configured"},
    }


# ----------------------------------------------------------------------
# Reply drafting (Gemini when configured, labelled templates otherwise)
# ----------------------------------------------------------------------

_TEMPLATES = {
    "greeting": {
        "hi": "नमस्ते {name} जी, आपकी enquiry के लिए धन्यवाद। आप किस area में घर देख रहे हैं और आपका budget कितना है?",
        "hinglish": "Namaste {name} ji, aapki enquiry ke liye dhanyavaad. Aap kis area me ghar dekh rahe hain aur aapka budget kitna hai?",
        "en": "Hello {name}, thank you for your enquiry. Which area are you looking in, and what is your budget?",
    },
    "brochure": {
        "hi": "{name} जी, brochure भेजने के लिए तैयार है — approval के बाद यही WhatsApp पर आ जाएगा।",
        "hinglish": "{name} ji, brochure bhejne ke liye taiyaar hai — approval ke baad yahi WhatsApp par aa jayega.",
        "en": "{name}, the brochure is ready to share — it will arrive on this WhatsApp once approved.",
    },
    "brochure_unavailable": {
        "hi": "{name} जी, इस property का brochure अभी हमारे पास registered नहीं है। Team से confirm करके हम आपको जानकारी भेजेंगे।",
        "hinglish": "{name} ji, is property ka brochure abhi hamare paas registered nahi hai. Team se confirm karke hum aapko jaankari bhejenge.",
        "en": "{name}, no brochure is registered for this property yet. We will confirm with the team and share the details.",
    },
    "visit": {
        "hi": "{name} जी, site visit के लिए कौन सा दिन और समय ठीक रहेगा? आप दिन और समय बता दीजिए, हम booking कर देंगे।",
        "hinglish": "{name} ji, site visit ke liye kaun sa din aur samay theek rahega? Aap din aur samay bata dijiye, hum booking kar denge.",
        "en": "{name}, which day and time suit you for a site visit? Tell us the day and time and we will book it.",
    },
    "visit_booked": {
        "hi": "{name} जी, आपकी site visit {slot} के लिए book हो गई है। Team confirmation के लिए संपर्क करेगी।",
        "hinglish": "{name} ji, aapki site visit {slot} ke liye book ho gayi hai. Team confirmation ke liye sampark karegi.",
        "en": "{name}, your site visit is booked for {slot}. The team will contact you to confirm.",
    },
    "price": {
        "hi": "{name} जी, price property और area पर निर्भर है। आप budget और पसंद का area बता दीजिए, हम सही options भेजेंगे।",
        "hinglish": "{name} ji, price property aur area par nirbhar hai. Aap budget aur pasand ka area bata dijiye, hum sahi options bhejenge.",
        "en": "{name}, the price depends on the property and area. Share your budget and preferred area and we will send matching options.",
    },
    "handover": {
        "hi": "{name} जी, ठीक है — हमारी team का कोई सदस्य आपसे सीधे बात करेगा।",
        "hinglish": "{name} ji, theek hai — hamari team ka koi sadasya aapse seedhe baat karega.",
        "en": "{name}, understood — a member of our team will speak with you directly.",
    },
    "fallback": {
        "hi": "नमस्ते {name} जी, आपकी enquiry मिली। हम call पर संपर्क नहीं कर पाए, इसलिए WhatsApp पर लिख रहे हैं। आप किस area में और कितने budget में घर देख रहे हैं?",
        "hinglish": "Namaste {name} ji, aapki enquiry mili. Hum call par sampark nahi kar paaye, isliye WhatsApp par likh rahe hain. Aap kis area me aur kitne budget me ghar dekh rahe hain?",
        "en": "Hello {name}, we received your enquiry. We could not reach you by call, so we are writing on WhatsApp. Which area and budget are you looking at?",
    },
    "general": {
        "hi": "{name} जी, धन्यवाद। आप area, budget और BHK बता दीजिए — हम सही options और brochure भेजेंगे, और चाहें तो site visit भी book कर देंगे।",
        "hinglish": "{name} ji, dhanyavaad. Aap area, budget aur BHK bata dijiye — hum sahi options aur brochure bhejenge, aur chahein to site visit bhi book kar denge.",
        "en": "{name}, thank you. Share your area, budget and BHK — we will send matching options and the brochure, and can book a site visit too.",
    },
}


def template_reply(intent: str, language: str, name: str,
                   slot: str = "") -> str:
    table = _TEMPLATES.get(intent) or _TEMPLATES["general"]
    text = table.get(language) or table["en"]
    return text.format(name=name or "ji", slot=slot)


def draft_reply(intent: str, language: str, name: str, message: str = "",
                slot: str = "") -> Dict[str, str]:
    """Draft one WhatsApp reply; Gemini if configured, else template.

    The draft is only ever queued for approval -- drafting never sends.
    A Gemini failure falls back to the template and says so.
    """
    fallback = template_reply(intent, language, name, slot=slot)
    api_key = os.getenv("GEMINI_API_KEY", "")
    if not api_key:
        return {"body": fallback, "drafted_by": "template"}
    try:
        import httpx

        model = os.getenv("GEMINI_MODEL", "gemini-2.5-flash")
        lang_name = {"hi": "Hindi (Devanagari script)",
                     "hinglish": "Hinglish (Roman Hindi)",
                     "en": "English"}[language]
        prompt = (
            "You are a real-estate presales assistant on WhatsApp. "
            "Reply in %s, at most two short sentences, factual only: "
            "never promise a price, discount or approval. Buyer name: "
            "%s. Intent: %s. Buyer message: %s. Suggested reply to "
            "improve: %s" % (lang_name, name, intent, message, fallback))
        response = httpx.post(
            "https://generativelanguage.googleapis.com/v1beta/models/"
            "%s:generateContent" % model,
            params={"key": api_key},
            json={"contents": [{"role": "user",
                                "parts": [{"text": prompt}]}],
                  "generationConfig": {"temperature": 0.2,
                                       "maxOutputTokens": 300}},
            timeout=30)
        response.raise_for_status()
        data = response.json()
        candidates = data.get("candidates") or []
        parts = ((candidates[0] if candidates else {}).get("content")
                 or {}).get("parts") or []
        text = "".join(p.get("text", "") for p in parts).strip()
        if text:
            return {"body": text, "drafted_by": "gemini"}
    except Exception:
        pass
    return {"body": fallback, "drafted_by": "template"}


# Optional scoring hook: a callable lead-dict -> score, injected by the
# caller (e.g. a Jev-backed scorer).  Scoring only -- it never sends,
# approves or books anything.
Scorer = Callable[[Dict[str, Any]], Optional[float]]


def score_lead(scorer: Optional[Scorer],
               lead: Dict[str, Any]) -> Dict[str, Any]:
    if scorer is None:
        return {"score": None, "source": "not_configured"}
    try:
        value = scorer(lead)
    except Exception:
        return {"score": None, "source": "scorer_error"}
    return {"score": value, "source": "injected_scorer"}
