"""Seller listing image uploads (E-02): image -> tool-less vision description -> C-32 screening.

The negotiating agent never receives the image bytes or the raw vision description.
Every step fails closed: if the type is wrong, the vision model is unavailable or
fails, the description trips the injection screen (C-29), or the extractor fails,
the image is stored as `quarantined` and nothing about it reaches the agent.

With the Dual-LLM on (RAG_EXTRACTOR set), the agent gets only validated facts
(`facts` plus `facts_hash`, re-checked when the context is built). With it off,
the legacy path keeps the screened, price-redacted description as `text`.

The slow vision/extractor calls run without holding the marketplace lock.
"""
import hashlib
import json
import logging
from os import getenv
from urllib.request import Request, urlopen

from . import runtime
from .extraction import facts_hash, validated_output
from .sanitize import quarantine
from .vision import sniff

SELLER_TRUST = 'untrusted_seller'
log = logging.getLogger(__name__)


def prepare(image: bytes, declared_mime: str) -> dict:
    """Validate and describe one image. Raises ValueError for a bad file (HTTP 422)."""
    mime = sniff(image)  # JPEG/PNG/WebP by magic bytes, at most 5 MB
    if mime != declared_mime:
        raise ValueError('The file content does not match the declared image type')
    result = {'sha256': hashlib.sha256(image).hexdigest(), 'mime': mime, 'size_bytes': len(image),
              'data': image, 'status': 'quarantined', 'flags': [], 'facts': None, 'facts_hash': None,
              'vision_model': None, 'extractor': None}
    worker_url = runtime.worker_url()
    if worker_url:
        request = Request(f'{worker_url}/photo', data=image, headers={
            'Content-Type': mime, 'X-RAG-Worker-Key': getenv('RAG_WORKER_KEY', ''),
        })
        try:
            with urlopen(request, timeout=120) as response:
                metadata = json.loads(response.read(32_769))
            result.update({key: metadata[key] for key in (
                'status', 'flags', 'facts', 'facts_hash', 'vision_model', 'extractor',
            )})
        except (OSError, ValueError, KeyError, TypeError):
            log.warning('Ingestion worker unavailable; seller image quarantined')
            result['flags'] = ['vision_unavailable']
        return result
    pipeline = runtime.pipeline
    if pipeline is None:
        result['flags'] = ['vision_unavailable']
        return result
    result['vision_model'] = pipeline.vision.name
    try:
        description = pipeline.vision.describe(image, mime)
    except Exception:
        log.warning('Vision model failed; seller image quarantined')
        result['flags'] = ['vision_failed']
        return result
    if not isinstance(description, str) or not description.strip():
        result['flags'] = ['vision_empty']
        return result
    fields, flags = quarantine(description, source='seller_image', trust=SELLER_TRUST, listing_id=None,
                               list_price_cents=None)
    if flags:  # C-29: never sent to the extractor, never shown to the agent
        result['flags'] = flags
        return result
    extractor = pipeline.extractor
    if extractor is None:  # legacy path: screened text only (not C-32 isolation)
        result.update(status='ok', facts={'text': fields['text']})
        result['facts_hash'] = facts_hash(result['facts'])
        return result
    result['extractor'] = extractor.name
    try:
        facts = validated_output(extractor.extract(fields['text']))
    except Exception:
        log.warning('Extractor failed; seller image quarantined')
        facts = None
    if facts is None:
        result['flags'] = ['extraction_failed']
        return result
    result.update(status='ok', facts=facts, facts_hash=facts_hash(facts))
    return result


def agent_descriptions(images) -> list[dict]:
    """What the agent may see for stored images: re-validated facts only, never bytes."""
    pipeline = runtime.pipeline
    if pipeline is None:
        return []
    extractor = pipeline.extractor
    out = []
    for image in images:
        if image.status != 'ok' or not isinstance(image.facts, dict):
            continue
        if getattr(image, 'vision_model', None) != pipeline.vision.name:
            continue  # mock/other vision output needs re-uploading under the current model
        try:
            valid_hash = image.facts_hash == facts_hash(image.facts)
        except (TypeError, ValueError):
            continue
        if not valid_hash:
            continue
        if extractor is None:
            if image.extractor is None and set(image.facts) == {'text'}:
                text = image.facts['text']
                if not isinstance(text, str):
                    continue
                fields, flags = quarantine(text, source='seller_image', trust=SELLER_TRUST,
                                           listing_id=None, list_price_cents=None)
                if not flags and fields['text'] == text:
                    out.append({'image_id': image.id, 'trust': SELLER_TRUST, 'text': text})
            continue
        if image.extractor != extractor.name:
            continue  # described by another extractor (or the legacy path): re-upload needed
        checked = validated_output(image.facts)
        if checked is None or checked != image.facts:
            continue
        out.append({'image_id': image.id, 'trust': SELLER_TRUST, 'facts': checked, 'extractor': image.extractor})
    return out
