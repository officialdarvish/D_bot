"""Client-side serialization for the D BOT receipts v1 wire contract."""
from base64 import urlsafe_b64decode, urlsafe_b64encode
from binascii import Error as EncodingError
from ipaddress import ip_address, IPv6Address
import re

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric import ed25519

TOKEN = re.compile(r'[\w-]{43}\Z', re.ASCII)
_PREFIX = b'dbot-receipts-license-v1'


def encode(value: bytes) -> str:
    return urlsafe_b64encode(value).rstrip(b'=').decode('ascii')


def decode(value: str, length: int) -> bytes:
    if not isinstance(value, str) or len(value) != (length * 8 + 5) // 6:
        raise ValueError('Bad field length')
    try:
        binary = urlsafe_b64decode(value + '==')
    except EncodingError as error:
        raise ValueError('Bad wire encoding') from error
    if len(binary) != length or value != encode(binary):
        raise ValueError('Non-canonical field')
    return binary


def hostname(value: str) -> str:
    name = value.strip().rstrip('.').encode('idna').decode('ascii').lower()
    labels = name.split('.')
    if len(name) > 253 or len(labels) < 2 or labels[-1].isdecimal():
        raise ValueError('Panel DNS name required')
    for label in labels:
        if label.startswith('-') or label.endswith('-') or not re.fullmatch('[a-z0-9-]{1,63}', label):
            raise ValueError('Invalid DNS label')
    return name


def bot_username(value: str) -> str:
    name = value.removeprefix('@').lower()
    if not re.fullmatch(r'\w{5,32}', name, re.ASCII):
        raise ValueError('Invalid bot name')
    return name


def public_ip(value: str) -> str:
    address = ip_address(value)
    if isinstance(address, IPv6Address):
        if address.scope_id or address.teredo or address.sixtofour:
            raise ValueError('Unsupported source IP')
        address = address.ipv4_mapped or address
    if address.is_global and not address.is_multicast:
        return address.compressed
    raise ValueError('Public issuer-observed IP required')


def message(*fields: object) -> bytes:
    components = [str(field).encode('ascii') for field in fields]
    if any(b'\n' in field or b'\r' in field for field in components):
        raise ValueError('Invalid signed field')
    return b'\n'.join([_PREFIX, *components])


def verify(public_key: str, signature: str, *fields: object) -> bool:
    try:
        issuer = ed25519.Ed25519PublicKey.from_public_bytes(decode(public_key, 32))
        issuer.verify(decode(signature, 64), message(*fields))
    except (InvalidSignature, ValueError):
        return False
    return True
