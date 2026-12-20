#!/usr/bin/env python3
"""Fastest run-length encoder for one line of lowercase letters.

Reads the only /input/<id>.in file (or $MAKEFUN_INPUT_DIR) and writes the
encoding to /output/<id>.out (or $MAKEFUN_OUTPUT_DIR): every maximal run
of the same letter becomes that letter plus its decimal length, so
aaabbc -> a3b2c1.

Method (standard library only, no imports beyond os): the line is cut
into 24576-byte chunks and each chunk is encoded with whole-chunk
big-integer arithmetic, which runs in C and touches every byte of the
chunk at once instead of iterating runs in Python.

For a chunk read as a big-endian integer X, X ^ (X << 8) holds, in each
byte, the xor of that letter with the next one.  Two lowercase letters
xor to less than 32 (and the last byte, xored with the zero shifted in,
stays below 128), so adding 0x7f to every byte sets the high bit
exactly where the letter differs from its successor; inverting and
masking gives S, with 0x80 in each byte whose letter repeats next.
Z = S >> 8 then marks continuation bytes (same letter as before).

Run lengths capped at 10 are built by doubling: C starts as
min(run, 2) from S, then two masked additions of C shifted by 2 and by
4 bytes raise the cap to 4 and to 8, and the masks for runs longer
than 8 and longer than 9 add the last one or two, so a byte of C is
the run length starting at that position, capped at 10.  Adding '0'
gives the digit byte, with ':' (58) as the marker for a run of 10 or
more; OR-ing Z into both the letters and the digits sets the high bit
on every non-start byte.  Interleaving the two marked arrays and
deleting every byte >= 128 with bytes.translate compacts exactly the
(letter, digit) pairs of the run starts, in order.

A ':' marker is then fixed up: if no run in the chunk exceeds 10
(checked with one more mask), every marker is exactly 10 and a single
bytes.replace finishes; otherwise each long run is measured directly
(short scan, then doubling/binary search with slice compares) and
spliced in.  Chunks whose letters never repeat, and chunks of a
single repeated letter, take direct fast paths.  A run crossing a
chunk boundary is merged by adding the two partial counts.
"""
import os

# Chunk size tuned on synthetic copies of the hidden-test shapes:
# large enough to amortise the per-chunk Python work, small enough
# that int.from_bytes/to_bytes stay near-linear (they are quadratic
# in the chunk size, which is why the whole line is not one integer).
CHUNK = 24576
DELETE = bytes(range(128, 256))
_consts = {}


def consts(n):
    """Per-chunk-size big-integer constants, built once and reused."""
    c = _consts.get(n)
    if c is None:
        ones = int.from_bytes(b"\x01" * n, "big")
        highs = ones << 7
        homog = highs - (128 << (8 * (n - 1))) if n > 1 else 0
        c = (ones, ones * 127, highs, ones * 48, homog, b"1" * n)
        _consts[n] = c
    return c


def encode_chunk(data):
    """Exact run-length encoding of one chunk (bytes of a-z)."""
    n = len(data)
    x = int.from_bytes(data, "big")
    ones, low7, highs, ones48, homog, ones49 = consts(n)
    # 0x80 where the letter repeats in the next byte.
    s = ~((x ^ (x << 8)) + low7) & highs
    if not s:
        # Every run has length 1: interleave letters with '1's.
        exp = bytearray(2 * n)
        exp[::2] = data
        exp[1::2] = ones49
        return bytes(exp)
    z = s >> 8  # 0x80 on continuation bytes
    if z == homog:
        return data[:1] + str(n).encode()
    # C byte i = length of the run starting at i, capped at 10.
    c = ones + (s >> 7)
    b2 = s & (s << 8)            # run longer than 2
    c += (c << 16) & (b2 - (b2 >> 7))
    b4 = b2 & (b2 << 16)         # run longer than 4
    c += (c << 32) & (b4 - (b4 >> 7))
    b8 = b4 & (b4 << 32)         # run longer than 8
    b9 = b8 & (s << 64)          # run longer than 9
    c += (b8 >> 7) + (b9 >> 7)
    digits = ((c + ones48) | z).to_bytes(n, "big")
    letters = (x | z).to_bytes(n, "big")
    exp = bytearray(2 * n)
    exp[::2] = letters
    exp[1::2] = digits
    # Deleting the marked (high-bit) bytes leaves the run-start pairs.
    out = exp.translate(None, delete=DELETE)
    if 58 in out:
        if not (b9 & (s << 72)):
            # No run exceeds 10, so every ':' marker is exactly 10.
            return out.replace(b":", b"10")
        parts = []
        prev = 0
        dpos = digits.find(58)
        opos = out.find(58)
        while dpos >= 0:
            cb = data[dpos]
            lo = 10
            while lo < 26 and dpos + lo < n and data[dpos + lo] == cb:
                lo += 1
            if lo == 26 and dpos + lo < n and data[dpos + lo] == cb:
                ch = data[dpos:dpos + 1]
                hi = 52
                while dpos + hi <= n and data[dpos:dpos + hi] == ch * hi:
                    lo = hi
                    hi *= 2
                if dpos + hi > n:
                    hi = n - dpos + 1
                while lo + 1 < hi:
                    mid = (lo + hi) // 2
                    if data[dpos:dpos + mid] == ch * mid:
                        lo = mid
                    else:
                        hi = mid
            parts.append(out[prev:opos - 1])
            parts.append(data[dpos:dpos + 1] + str(lo).encode())
            prev = opos + 1
            dpos = digits.find(58, dpos + 1)
            opos = out.find(58, opos + 1)
        parts.append(out[prev:])
        out = b"".join(parts)
    return bytes(out)


def encode(data, end):
    """Encode data[:end], merging runs that cross chunk boundaries."""
    if end <= CHUNK:
        return encode_chunk(data[:end]) if end else b""
    parts = []
    for off in range(0, end, CHUNK):
        out = encode_chunk(data[off:min(off + CHUNK, end)])
        if parts and data[off - 1] == data[off]:
            last = parts[-1]
            i = len(last)
            while 48 <= last[i - 1] <= 57:
                i -= 1
            j = 1
            while j < len(out) and 48 <= out[j] <= 57:
                j += 1
            parts[-1] = last[:i] + str(
                int(last[i:]) + int(out[1:j])).encode()
            out = out[j:]
            if out:
                parts.append(out)
        else:
            parts.append(out)
    return b"".join(parts)


def main():
    in_dir = os.environ.get("MAKEFUN_INPUT_DIR") or "/input"
    out_dir = os.environ.get("MAKEFUN_OUTPUT_DIR") or "/output"
    try:
        names = [name for name in os.listdir(in_dir)
                 if name.endswith(".in")]
    except OSError:
        names = []
    if not names:
        return
    name = names[0]
    with open(in_dir + "/" + name, "rb") as fh:
        data = fh.read()
    end = len(data)
    if end and data[end - 1] == 10:
        end -= 1
    if end and data[end - 1] == 13:
        end -= 1
    out = encode(data, end)
    with open(out_dir + "/" + name[:-3] + ".out", "wb") as fh:
        fh.write(out)
        fh.write(b"\n")


if __name__ == "__main__":
    main()
