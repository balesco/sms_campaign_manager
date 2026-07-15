"""
SMS PDU encoder – builds SMS-SUBMIT PDUs (GSM 03.40 / 3GPP TS 23.040) with
support for concatenated (multipart) messages via User Data Header (UDH).

Used instead of AT+CMGF=1 (text mode) so that messages longer than a single
SMS segment (160 GSM 7-bit chars / 70 UCS-2 chars) can be split into several
linked parts that the recipient's phone reassembles into one message.
"""
from __future__ import annotations

import random

# ── GSM 03.38 default alphabet ────────────────────────────────────────────────

_BASIC_CHARS = (
    "@£$¥èéùìòÇ\nØø\rÅå"
    "Δ_ΦΓΛΩΠΨΣΘΞ\x1bÆæßÉ"
    ' !"#¤%&\'()*+,-./'
    "0123456789:;<=>?"
    "¡ABCDEFGHIJKLMNOPQRSTUVWXYZÄÖÑÜ§"
    "¿abcdefghijklmnopqrstuvwxyzäöñüà"
)
GSM7_BASIC = {ch: i for i, ch in enumerate(_BASIC_CHARS)}
GSM7_BASIC_REV = {i: ch for ch, i in GSM7_BASIC.items()}

GSM7_EXTENDED = {
    "\x0c": 0x0A,  # form feed
    "^": 0x14,
    "{": 0x28,
    "}": 0x29,
    "\\": 0x2F,
    "[": 0x3C,
    "~": 0x3D,
    "]": 0x3E,
    "|": 0x40,
    "€": 0x65,
}
GSM7_EXTENDED_REV = {v: k for k, v in GSM7_EXTENDED.items()}

# Concatenated SMS costs 1 UDH byte's worth of septets/octets off the max
# single-part size.
MAX_7BIT_SINGLE = 160
MAX_7BIT_CONCAT = 153
MAX_UCS2_SINGLE = 70
MAX_UCS2_CONCAT = 67

UDH_LEN_BYTES = 6  # 05 00 03 <ref> <total> <seq>


def is_gsm7_compatible(text: str) -> bool:
    return all(ch in GSM7_BASIC or ch in GSM7_EXTENDED for ch in text)


def _text_to_septets(text: str) -> list[int]:
    septets = []
    for ch in text:
        if ch in GSM7_BASIC:
            septets.append(GSM7_BASIC[ch])
        else:
            septets.append(0x1B)  # ESC
            septets.append(GSM7_EXTENDED[ch])
    return septets


def _septets_to_text(septets: list[int]) -> str:
    out = []
    i = 0
    while i < len(septets):
        s = septets[i]
        if s == 0x1B and i + 1 < len(septets):
            out.append(GSM7_EXTENDED_REV.get(septets[i + 1], "?"))
            i += 2
        else:
            out.append(GSM7_BASIC_REV.get(s, "?"))
            i += 1
    return "".join(out)


def pack_septets(septets: list[int], fill_bits: int = 0) -> bytes:
    """Pack 7-bit values into octets, MSB-first alignment per GSM 03.38.
    `fill_bits` leading zero-bits are inserted before the septets to align
    a preceding UDH to a septet boundary."""
    out = bytearray()
    buf = 0
    bits = fill_bits
    for s in septets:
        buf |= (s & 0x7F) << bits
        bits += 7
        while bits >= 8:
            out.append(buf & 0xFF)
            buf >>= 8
            bits -= 8
    if bits > 0:
        out.append(buf & 0xFF)
    return bytes(out)


def unpack_septets(data: bytes, fill_bits: int = 0, count: int | None = None) -> list[int]:
    """Inverse of pack_septets. `count` limits how many septets to extract."""
    buf = 0
    bits = 0
    out = []
    for byte in data:
        buf |= byte << bits
        bits += 8
        while bits >= 7:
            if fill_bits > 0:
                # discard fill bits first
                take = min(fill_bits, 7)
                buf >>= take
                bits -= take
                fill_bits -= take
                if bits < 7:
                    break
                continue
            out.append(buf & 0x7F)
            buf >>= 7
            bits -= 7
            if count is not None and len(out) >= count:
                return out
    return out


# ── Phone number (address) encoding ───────────────────────────────────────────

def encode_address(phone: str) -> tuple[int, str]:
    """Returns (digit_count, type_of_address + semi-octet-swapped digits as hex)."""
    phone = phone.strip()
    if phone.startswith("+"):
        toa = 0x91
        digits = phone[1:]
    else:
        toa = 0x81
        digits = phone
    digits = "".join(c for c in digits if c.isdigit())
    digit_count = len(digits)
    if len(digits) % 2:
        digits += "F"
    swapped = "".join(digits[i + 1] + digits[i] for i in range(0, len(digits), 2))
    return digit_count, f"{toa:02X}{swapped}"


def decode_address(digit_count: int, toa: int, hex_digits: str) -> str:
    swapped = "".join(hex_digits[i + 1] + hex_digits[i] for i in range(0, len(hex_digits), 2))
    digits = swapped[:digit_count]
    return ("+" if toa == 0x91 else "") + digits


# ── Message splitting ──────────────────────────────────────────────────────────

def split_message_into_parts(text: str) -> tuple[list[str], bool]:
    """Returns (parts, is_ucs2). Splits `text` into SMS-sized parts, using
    GSM 7-bit encoding when possible, else UCS-2."""
    if is_gsm7_compatible(text):
        single_max, concat_max, is_ucs2 = MAX_7BIT_SINGLE, MAX_7BIT_CONCAT, False
    else:
        single_max, concat_max, is_ucs2 = MAX_UCS2_SINGLE, MAX_UCS2_CONCAT, True

    if len(text) <= single_max:
        return [text], is_ucs2

    parts = [text[i:i + concat_max] for i in range(0, len(text), concat_max)]
    return parts, is_ucs2


# ── PDU construction ───────────────────────────────────────────────────────────

def build_submit_pdu(phone: str, part_text: str, is_ucs2: bool,
                      ref: int, seq: int, total: int) -> tuple[str, int]:
    """
    Build one SMS-SUBMIT PDU (as an uppercase hex string, with a leading '00'
    SMSC-info byte meaning "use the modem's default SMSC"), plus the TPDU
    length (in octets, excluding the SMSC-info byte) to pass to AT+CMGS.
    """
    has_udh = total > 1
    first_octet = 0x01 | 0x10  # SMS-SUBMIT, relative validity period
    if has_udh:
        first_octet |= 0x40  # TP-UDHI

    mr = 0x00  # message reference — let the modem/network assign
    digit_count, addr_hex = encode_address(phone)
    pid = 0x00
    dcs = 0x08 if is_ucs2 else 0x00
    vp = 0xAA  # relative validity: 4 days

    udh = bytes([0x05, 0x00, 0x03, ref & 0xFF, total & 0xFF, seq & 0xFF]) if has_udh else b""

    if is_ucs2:
        ud_bytes = udh + part_text.encode("utf-16-be")
        udl = len(ud_bytes)
    else:
        septets = _text_to_septets(part_text)
        if has_udh:
            fill_bits = (7 - (len(udh) * 8) % 7) % 7
            packed = pack_septets(septets, fill_bits=fill_bits)
            ud_bytes = udh + packed
            udl = len(septets) + _header_septet_count(len(udh))
        else:
            ud_bytes = pack_septets(septets)
            udl = len(septets)

    pdu = (
        "00"                              # SMSC info: use default
        f"{first_octet:02X}"
        f"{mr:02X}"
        f"{digit_count:02X}"
        f"{addr_hex}"
        f"{pid:02X}"
        f"{dcs:02X}"
        f"{vp:02X}"
        f"{udl:02X}"
        + ud_bytes.hex().upper()
    )

    tpdu_octets = (len(pdu) // 2) - 1  # exclude the leading SMSC-info byte
    return pdu, tpdu_octets


def _header_septet_count(header_bytes_len: int) -> int:
    """How many septets the UDH "consumes" for the UDL count (7-bit mode)."""
    header_bits = header_bytes_len * 8
    fill_bits = (7 - header_bits % 7) % 7
    return (header_bits + fill_bits) // 7


def build_message_pdus(phone: str, message: str) -> list[tuple[str, int]]:
    """Returns a list of (pdu_hex, tpdu_length) — one per SMS part needed."""
    parts, is_ucs2 = split_message_into_parts(message)
    ref = random.randint(0, 255)
    total = len(parts)
    return [
        build_submit_pdu(phone, part, is_ucs2, ref=ref, seq=seq, total=total)
        for seq, part in enumerate(parts, start=1)
    ]


def count_parts(message: str) -> int:
    """How many SMS segments `message` would be split into."""
    parts, _ = split_message_into_parts(message)
    return len(parts)
