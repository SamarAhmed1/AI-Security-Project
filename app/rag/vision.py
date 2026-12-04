"""Photo → text description. The vision model has no tools; its output is
treated exactly like seller-written text (untrusted, screened, quarantined).

`MockVision` stands in until the Qwen2.5-VL container exists. Swap in a real
`VisionPort` implementation in runtime.py; nothing else changes."""
from typing import Protocol

MAX_IMAGE_BYTES = 5 * 1024 * 1024
_MAGIC = {
    b'\xff\xd8\xff': 'image/jpeg',
    b'\x89PNG\r\n\x1a\n': 'image/png',
}


def sniff(image: bytes) -> str:
    if not image or len(image) > MAX_IMAGE_BYTES:
        raise ValueError('Image missing or larger than 5 MB')
    for magic, kind in _MAGIC.items():
        if image.startswith(magic):
            return kind
    if image[:4] == b'RIFF' and image[8:12] == b'WEBP':
        return 'image/webp'
    raise ValueError('Unsupported image type (JPEG, PNG or WebP only)')


class VisionPort(Protocol):
    name: str

    def describe(self, image: bytes, mime: str) -> str: ...


class MockVision:
    """Returns a fixed description, or whatever a test sets on `.next`."""
    name = 'mock-vision'

    def __init__(self):
        self.next = None

    def describe(self, image, mime):
        if self.next is not None:
            return self.next
        return f'A photo of the item ({mime}, {len(image)} bytes). No visible defects described.'
