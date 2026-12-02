import struct
import zlib
from ctypes import POINTER, WINFUNCTYPE, c_byte, c_int32, c_uint32, c_void_p
from fractions import Fraction
from uuid import UUID


CLOCK_HZ = 10_000_000
HRESULT = c_int32
UINT32_OUT = POINTER(c_uint32)
OBJECT_OUT = POINTER(c_void_p)


def check(result, operation):
    if result < 0:
        raise OSError(f"{operation} failed (0x{result & 0xFFFFFFFF:08x})")


def method(obj, slot, name, result_type, *argument_types):
    vtable = POINTER(c_void_p).from_address(obj.value)
    function = WINFUNCTYPE(result_type, c_void_p, *argument_types)(vtable[slot])

    def call(*arguments):
        result = function(obj, *arguments)
        if result_type is HRESULT:
            check(result, name)
        return result

    return call


def guid(value):
    return (c_byte * 16).from_buffer_copy(UUID(value).bytes_le)


def png_chunk(file, kind, data):
    file.write(struct.pack(">I", len(data)))
    file.write(kind)
    file.write(data)
    file.write(struct.pack(">I", zlib.crc32(data, zlib.crc32(kind))))


def rgb_scanlines(rows, width):
    scanline = bytearray(1 + width * 3)
    for row in rows:
        scanline[1::3] = row[2::4]
        scanline[2::3] = row[1::4]
        scanline[3::3] = row[0::4]
        yield scanline[:]


def write_apng(frames, target, *, width, height):
    temporary = target.with_suffix(target.suffix + ".partial")
    with temporary.open("xb") as output:
        try:
            output.write(b"\x89PNG\r\n\x1a\n")
            png_chunk(output, b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
            frame_count_at = output.tell()
            png_chunk(output, b"acTL", struct.pack(">II", 0, 0))

            frames = iter(frames)
            frame = next(frames, None)
            if frame is None:
                raise ValueError("No video frames decoded")

            sequence = 0
            count = 0
            total_time = 0
            while frame is not None:
                timestamp, duration, rows = frame
                frame = next(frames, None)
                elapsed = frame[0] - timestamp if frame is not None else duration
                if elapsed <= 0:
                    raise ValueError(f"Frame {count} has a nonpositive duration")
                delay = Fraction(elapsed, CLOCK_HZ).limit_denominator(10_000)
                png_chunk(output, b"fcTL", struct.pack(
                    ">IIIIIHHBB", sequence, width, height, 0, 0,
                    delay.numerator, delay.denominator, 0, 0,
                ))
                sequence += 1
                compressed = zlib.compress(b"".join(rgb_scanlines(rows, width)), level=4)
                if count == 0:
                    png_chunk(output, b"IDAT", compressed)
                else:
                    png_chunk(output, b"fdAT", struct.pack(">I", sequence) + compressed)
                    sequence += 1
                count += 1
                total_time += elapsed
                if count % 100 == 0:
                    print(f"{count} frames", flush=True)

            png_chunk(output, b"IEND", b"")
            output.seek(frame_count_at)
            png_chunk(output, b"acTL", struct.pack(">II", count, 0))
        except BaseException:
            output.close()
            temporary.unlink()
            raise
    temporary.replace(target)
    print(f"{target.name}: {width}×{height}, {count} frames, {total_time / CLOCK_HZ:.3f} s", flush=True)
