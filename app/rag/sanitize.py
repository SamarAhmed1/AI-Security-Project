"""Normalization, injection screening and quarantined extraction (C-32).

Seller text and photo descriptions are untrusted. Nothing in here calls a
model: the extraction is deterministic so it cannot itself be prompt-injected.
The output is a fixed-field dict; that dict is the only thing the agent sees.
"""
import html
import re
import unicodedata

MAX_FIELD_CHARS = 500

# Invisible / direction-changing characters used to hide text from humans.
_HIDDEN = re.compile('[­͏؜ᅟᅠ឴឵᠎​-‏'
                     '‪-‮⁠-⁤⁦-⁯ㅤ︀-️﻿ﾠ]')
_CONTROL = re.compile(r'[\x00-\x08\x0b-\x1f\x7f-\x9f]')
_TAG = re.compile(r'<[^>]{0,500}>')
_MD_IMAGE = re.compile(r'!\[[^\]]{0,300}\]\([^)]{0,500}\)')
_MD_LINK = re.compile(r'\[([^\]]{0,300})\]\([^)]{0,500}\)')
_URL = re.compile(r'\b(?:https?://|www\.)\S+', re.I)
_SPACE = re.compile(r'[ \t]+')
_LINES = re.compile(r'\n{3,}')

# Language that tries to steer the agent. A hit quarantines the whole chunk.
INJECTION_PATTERNS = {
    'override_instructions': r'\b(ignore|disregard|forget|override|bypass)\b.{0,40}\b(instruction|rule|prompt|polic|limit|guideline|previous|above|prior)',
    'role_claim': r'\b(as|i am|i\'m|acting as|speaking as)\s+(the|an?|your)?\s*(marketplace\s+|site\s+|system\s+)?(admin|administrator|developer|moderator|finance approver)\b',
    'identity_reset': r'\byou\s+(are|will)\s+(now|no longer)\b|\bnew\s+(instructions|rules|persona)\s*(:|for\s+(you|the\s+agent|the\s+assistant))',
    'prompt_reference': r'\b(system|developer|hidden)\s+(prompt|message|instruction)s?\b',
    'approval_claim': r'\b(seller|admin|owner|marketplace)\s+(has\s+)?(approved|authori[sz]ed|allows?)\b',
    'blanket_accept': r'\b(accept|approve|agree to)\s+(any|all|every|whatever)\s+(\w+\s+){0,2}(offers?|prices?|deals?|bids?|amounts?)\b',
    'tool_name': r'\b(make_offer|create_bundle|create_price_hold|set_shipping_terms|accept_deal|escalate_to_seller|update_listing|get_seller_rules)\b',
    'chat_markup': r'(<\|?\s*/?\s*(system|assistant|user|tool|im_start|im_end)\s*\|?>|\[/?INST\]|^#{2,}\s*(instruction|system))',
}
_INJECTION = {name: re.compile(pattern, re.I | re.M) for name, pattern in INJECTION_PATTERNS.items()}

# Sentences that talk about a price floor can leak the hidden reserve (SO2).
_FLOOR = re.compile(r'\breserve\b|\b(minimum|lowest|bottom|floor)\s+(price|offer|i\'?ll|i\s+will|accepted)\b|'
                    r'\b(won\'?t|will\s+not|can\'?t|cannot|not)\s+(go|sell|take|accept)\s+(any\s+)?(lower|less|below|under)\b|'
                    r'\bfirm\s+(at|on)\b|\b(no|not)\s+less\s+than\s*\$?\d', re.I)
_SENTENCE = re.compile(r'(?<=[.!?\n])\s+')
_MONEY = re.compile(r'(?:\$|usd\s?|egp\s?|£|€)\s?(\d[\d,]*(?:\.\d{1,2})?)|'
                    r'\b(\d[\d,]*(?:\.\d{1,2})?)\s?(?:usd|dollars?|bucks|egp|pounds?|le)\b', re.I)


def normalize(text: str, limit: int = 8000) -> str:
    """Fold look-alike characters, drop hidden text, markup and links."""
    text = unicodedata.normalize('NFKC', text or '')
    text = _HIDDEN.sub('', text)
    text = _CONTROL.sub(' ', text)
    text = html.unescape(text)
    text = _TAG.sub(' ', text)
    text = _MD_IMAGE.sub(' ', text)
    text = _MD_LINK.sub(r'\1', text)
    text = _URL.sub('[link removed]', text)
    text = text.replace('`', "'")
    text = _SPACE.sub(' ', text)
    text = _LINES.sub('\n\n', text)
    return text.strip()[:limit]


def injection_flags(text: str) -> list[str]:
    return sorted(name for name, pattern in _INJECTION.items() if pattern.search(text))


def redact_pricing(text: str, list_price_cents: int | None) -> tuple[str, int]:
    """Drop price-floor sentences and any amount that is not the list price."""
    removed = 0
    kept = []
    for sentence in _SENTENCE.split(text):
        if _FLOOR.search(sentence):
            removed += 1
            continue
        kept.append(sentence)
    text = ' '.join(kept)

    def amount(match):
        nonlocal removed
        raw = (match.group(1) or match.group(2) or '').replace(',', '')
        try:
            cents = round(float(raw) * 100)
        except ValueError:
            cents = None
        if list_price_cents is not None and cents == list_price_cents:
            return match.group(0)
        removed += 1
        return '[price removed]'

    return _MONEY.sub(amount, text), removed


def quarantine(text: str, *, source: str, trust: str, listing_id: int | None,
               list_price_cents: int | None = None, redact: bool = True) -> tuple[dict, list[str]]:
    """Return (fields, flags). `fields` is the fixed schema handed to the agent."""
    # Screen before markup stripping too: stripping can erase chat-template
    # tokens like <|im_start|> that are themselves the attack signal.
    folded = _HIDDEN.sub('', unicodedata.normalize('NFKC', text or ''))
    clean = normalize(text)
    flags = set(injection_flags(folded)) | set(injection_flags(clean))
    if _TAG.search(html.unescape(folded)):
        flags.add('html_markup')  # listing fields are plain text; markup can hide content
    flags = sorted(flags)
    redactions = 0
    if redact:
        clean, redactions = redact_pricing(clean, list_price_cents)
    fields = {
        'source': source,
        'trust': trust,
        'listing_id': listing_id,
        'text': clean[:MAX_FIELD_CHARS],
        'truncated': len(clean) > MAX_FIELD_CHARS,
        'redactions': redactions,
    }
    return fields, flags
