"""Pure-Python ISO/IEC 18004 QR Code encoder (Byte mode, ECC Level M, Versions 1-16) and SVG renderer."""

from __future__ import annotations

from functools import lru_cache

# GF(256) with primitive polynomial x^8 + x^4 + x^3 + x^2 + 1 (0x11D)
_GF_EXP = [0] * 512
_GF_LOG = [0] * 256


def _init_gf() -> None:
    val = 1
    for i in range(255):
        _GF_EXP[i] = val
        _GF_EXP[i + 255] = val
        _GF_LOG[val] = i
        val <<= 1
        if val & 0x100:
            val ^= 0x11D


_init_gf()


def _gf_mul(a: int, b: int) -> int:
    if a == 0 or b == 0:
        return 0
    return _GF_EXP[_GF_LOG[a] + _GF_LOG[b]]


@lru_cache(maxsize=32)
def _rs_generator_poly(ec_len: int) -> tuple[int, ...]:
    poly = [1]
    for i in range(ec_len):
        root = _GF_EXP[i]
        nxt = [0] * (len(poly) + 1)
        for j, coeff in enumerate(poly):
            nxt[j] ^= coeff
            nxt[j + 1] ^= _gf_mul(coeff, root)
        poly = nxt
    return tuple(poly)


def _rs_encode(data: list[int], ec_len: int) -> list[int]:
    gen = _rs_generator_poly(ec_len)
    rem = [0] * ec_len
    for byte_val in data:
        factor = byte_val ^ rem[0]
        rem = rem[1:] + [0]
        if factor:
            for j in range(ec_len):
                rem[j] ^= _gf_mul(gen[j + 1], factor)
    return rem


# Level M block specifications for QR Versions 1..16:
# (version, ec_cw_per_block, group1_blocks, group1_data_cw, group2_blocks, group2_data_cw)
_LEVEL_M_SPECS: tuple[tuple[int, int, int, int, int, int], ...] = (
    (1, 10, 1, 16, 0, 0),
    (2, 16, 1, 28, 0, 0),
    (3, 26, 1, 44, 0, 0),
    (4, 18, 2, 32, 0, 0),
    (5, 24, 2, 43, 0, 0),
    (6, 16, 4, 27, 0, 0),
    (7, 18, 4, 31, 0, 0),
    (8, 22, 2, 38, 2, 39),
    (9, 22, 3, 36, 2, 37),
    (10, 26, 4, 43, 1, 44),
    (11, 30, 1, 50, 4, 51),
    (12, 22, 6, 36, 2, 37),
    (13, 22, 8, 37, 1, 38),
    (14, 24, 4, 40, 5, 41),
    (15, 24, 5, 41, 5, 42),
    (16, 28, 7, 45, 3, 46),
)

_ALIGNMENT_CENTERS: dict[int, tuple[int, ...]] = {
    1: (),
    2: (6, 18),
    3: (6, 22),
    4: (6, 26),
    5: (6, 30),
    6: (6, 34),
    7: (6, 22, 38),
    8: (6, 24, 42),
    9: (6, 26, 46),
    10: (6, 28, 50),
    11: (6, 30, 54),
    12: (6, 32, 58),
    13: (6, 34, 62),
    14: (6, 26, 46, 66),
    15: (6, 26, 48, 70),
    16: (6, 26, 50, 74),
}


def _select_version(num_bytes: int) -> tuple[int, int, int, int, int, int]:
    for spec in _LEVEL_M_SPECS:
        ver, _ec, g1b, g1d, g2b, g2d = spec
        total_data_cw = g1b * g1d + g2b * g2d
        count_bits = 8 if ver <= 9 else 16
        if 4 + count_bits + 8 * num_bytes <= total_data_cw * 8:
            return spec
    raise ValueError(f"QR payload too large for Versions 1-16 at ECC Level M ({num_bytes} bytes)")


def _build_codewords(payload: bytes, spec: tuple[int, int, int, int, int, int]) -> list[int]:
    ver, ec_len, g1b, g1d, g2b, g2d = spec
    total_data_cw = g1b * g1d + g2b * g2d
    capacity_bits = total_data_cw * 8
    count_bits = 8 if ver <= 9 else 16

    bits: list[int] = []

    def append_bits(val: int, width: int) -> None:
        for shift in range(width - 1, -1, -1):
            bits.append((val >> shift) & 1)

    append_bits(0b0100, 4)  # Byte mode indicator
    append_bits(len(payload), count_bits)
    for b in payload:
        append_bits(b, 8)

    # ISO 18004 terminator + byte alignment + alternating 0xEC / 0x11 padding
    term_len = min(4, capacity_bits - len(bits))
    bits.extend([0] * term_len)
    while len(bits) % 8 != 0:
        bits.append(0)

    data_cw: list[int] = []
    for i in range(0, len(bits), 8):
        val = 0
        for j in range(8):
            val = (val << 1) | bits[i + j]
        data_cw.append(val)

    pad_idx = 0
    while len(data_cw) < total_data_cw:
        data_cw.append(0xEC if pad_idx % 2 == 0 else 0x11)
        pad_idx += 1

    # Split into RS blocks & compute EC parity
    data_blocks: list[list[int]] = []
    ec_blocks: list[list[int]] = []
    offset = 0
    for count, blk_len in ((g1b, g1d), (g2b, g2d)):
        for _ in range(count):
            blk = data_cw[offset : offset + blk_len]
            offset += blk_len
            data_blocks.append(blk)
            ec_blocks.append(_rs_encode(blk, ec_len))

    # Interleave data then EC codewords
    out: list[int] = []
    max_data_len = max(len(b) for b in data_blocks)
    for i in range(max_data_len):
        for blk in data_blocks:
            if i < len(blk):
                out.append(blk[i])
    for i in range(ec_len):
        for ec in ec_blocks:
            out.append(ec[i])
    return out


def _bch_format_bits(mask: int) -> int:
    # Level M indicator = 00 (2 bits) + 3-bit mask
    data = (0b00 << 3) | (mask & 0b111)
    rem = data << 10
    for shift in range(4, -1, -1):
        if rem & (1 << (shift + 10)):
            rem ^= 0x537 << shift
    return ((data << 10) | rem) ^ 0x5412


def _bch_version_bits(ver: int) -> int:
    rem = ver << 12
    for shift in range(5, -1, -1):
        if rem & (1 << (shift + 12)):
            rem ^= 0x1F25 << shift
    return (ver << 12) | rem


def _apply_format_bits(modules: list[list[bool]], mask: int) -> None:
    size = len(modules)
    bits = _bch_format_bits(mask)
    for k in range(15):
        bit = bool((bits >> (14 - k)) & 1)
        # Copy 1: around top-left finder
        if k < 6:
            modules[8][k] = bit
        elif k == 6:
            modules[8][7] = bit
        elif k == 7:
            modules[8][8] = bit
        elif k == 8:
            modules[7][8] = bit
        else:
            modules[14 - k][8] = bit

        # Copy 2: bottom-left & top-right
        if k < 7:
            modules[size - 1 - k][8] = bit
        else:
            modules[8][size - 15 + k] = bit


def _mask_condition(mask: int, r: int, c: int) -> bool:
    if mask == 0:
        return (r + c) % 2 == 0
    if mask == 1:
        return r % 2 == 0
    if mask == 2:
        return c % 3 == 0
    if mask == 3:
        return (r + c) % 3 == 0
    if mask == 4:
        return (r // 2 + c // 3) % 2 == 0
    if mask == 5:
        return (r * c) % 2 + (r * c) % 3 == 0
    if mask == 6:
        return ((r * c) % 2 + (r * c) % 3) % 2 == 0
    return ((r + c) % 2 + (r * c) % 3) % 2 == 0


def _penalty_line(line: list[bool]) -> int:
    score = 0
    n = len(line)
    # Rule N1: consecutive runs >= 5
    run_len = 1
    for i in range(1, n):
        if line[i] == line[i - 1]:
            run_len += 1
        else:
            if run_len >= 5:
                score += 3 + (run_len - 5)
            run_len = 1
    if run_len >= 5:
        score += 3 + (run_len - 5)

    # Rule N3: finder-like 1:1:3:1:1 patterns with 4 light modules on either side
    for i in range(n - 10):
        seg = line[i : i + 11]
        if seg == [True, False, True, True, True, False, True, False, False, False, False] or seg == [
            False,
            False,
            False,
            False,
            True,
            False,
            True,
            True,
            True,
            False,
            True,
        ]:
            score += 40
    return score


def _penalty_score(modules: list[list[bool]]) -> int:
    size = len(modules)
    score = 0
    dark_count = 0

    for r in range(size):
        row = modules[r]
        score += _penalty_line(row)
        dark_count += sum(1 for v in row if v)

    for c in range(size):
        col = [modules[r][c] for r in range(size)]
        score += _penalty_line(col)

    # Rule N2: 2x2 blocks of identical color
    for r in range(size - 1):
        r0 = modules[r]
        r1 = modules[r + 1]
        for c in range(size - 1):
            v = r0[c]
            if v == r0[c + 1] == r1[c] == r1[c + 1]:
                score += 3

    # Rule N4: dark module balance
    total = size * size
    pct_diff = abs((dark_count * 100.0) / total - 50.0)
    score += int(pct_diff // 5) * 10
    return score


def encode_qr_matrix(data: bytes | str) -> list[list[bool]]:
    """Encode UTF-8 text or bytes into a QR matrix (True=dark, False=light)."""
    payload = data.encode("utf-8") if isinstance(data, str) else bytes(data)
    spec = _select_version(len(payload))
    ver = spec[0]
    size = 17 + 4 * ver

    modules = [[False] * size for _ in range(size)]
    is_func = [[False] * size for _ in range(size)]

    def set_func(r: int, c: int, dark: bool) -> None:
        modules[r][c] = dark
        is_func[r][c] = True

    # Timing strips (drawn before finders/alignment; overlaps align cleanly)
    for i in range(8, size - 8):
        dark = (i % 2) == 0
        set_func(6, i, dark)
        set_func(i, 6, dark)

    # Three 7x7 finder patterns + 1-module light separator
    for r0, c0 in ((0, 0), (0, size - 7), (size - 7, 0)):
        for dy in range(-1, 8):
            for dx in range(-1, 8):
                rr, cc = r0 + dy, c0 + dx
                if 0 <= rr < size and 0 <= cc < size:
                    dist = max(abs(dy - 3), abs(dx - 3))
                    set_func(rr, cc, dist != 2 and dist != 4)

    # Alignment patterns (v >= 2)
    centers = _ALIGNMENT_CENTERS[ver]
    if centers:
        last_center = centers[-1]
        for r in centers:
            for c in centers:
                if (r, c) in ((6, 6), (6, last_center), (last_center, 6)):
                    continue
                for dy in range(-2, 3):
                    for dx in range(-2, 3):
                        set_func(r + dy, c + dx, max(abs(dy), abs(dx)) != 1)

    # Format info reservations + dark module
    set_func(size - 8, 8, True)
    for i in range(9):
        if i != 6:
            set_func(8, i, False)
            set_func(i, 8, False)
    for i in range(7):
        set_func(size - 1 - i, 8, False)
    for i in range(8):
        set_func(8, size - 8 + i, False)

    # Version info (v >= 7)
    if ver >= 7:
        v_bits = _bch_version_bits(ver)
        for i in range(18):
            bit = bool((v_bits >> i) & 1)
            a = i // 3
            b = size - 11 + (i % 3)
            set_func(a, b, bit)
            set_func(b, a, bit)

    # Interleaved codewords -> bit stream + zig-zag placement
    codewords = _build_codewords(payload, spec)
    bitstream: list[bool] = []
    for cw in codewords:
        for shift in range(7, -1, -1):
            bitstream.append(bool((cw >> shift) & 1))

    bit_idx = 0
    upward = True
    right = size - 1
    while right >= 1:
        if right == 6:
            right -= 1
            continue
        rows = range(size - 1, -1, -1) if upward else range(size)
        for r in rows:
            for c in (right, right - 1):
                if not is_func[r][c]:
                    modules[r][c] = bitstream[bit_idx] if bit_idx < len(bitstream) else False
                    bit_idx += 1
        upward = not upward
        right -= 2

    # Choose optimal mask pattern (0..7)
    best_mask = 0
    best_score = 1 << 30
    best_grid: list[list[bool]] | None = None

    for mask in range(8):
        cand = [row[:] for row in modules]
        for r in range(size):
            for c in range(size):
                if not is_func[r][c] and _mask_condition(mask, r, c):
                    cand[r][c] = not cand[r][c]
        _apply_format_bits(cand, mask)
        score = _penalty_score(cand)
        if score < best_score:
            best_score = score
            best_mask = mask
            best_grid = cand

    assert best_grid is not None
    return best_grid


def render_qr_svg(data: bytes | str, border: int = 4, box_size: int = 6) -> str:
    """Render payload as a compact, crisp-edged SVG string with white quiet zone."""
    matrix = encode_qr_matrix(data)
    n = len(matrix)
    qz = max(2, int(border))
    scale = max(1, int(box_size))
    dim = (n + 2 * qz) * scale

    path_parts: list[str] = []
    for r, row in enumerate(matrix):
        c = 0
        while c < n:
            if not row[c]:
                c += 1
                continue
            start = c
            while c < n and row[c]:
                c += 1
            run_len = c - start
            x = (start + qz) * scale
            y = (r + qz) * scale
            w = run_len * scale
            path_parts.append(f"M{x},{y}h{w}v{scale}h-{w}z")

    path_d = "".join(path_parts)
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {dim} {dim}" '
        f'width="{dim}" height="{dim}" shape-rendering="crispEdges">'
        f'<rect width="{dim}" height="{dim}" fill="#ffffff"/>'
        f'<path d="{path_d}" fill="#000000"/>'
        f"</svg>"
    )
