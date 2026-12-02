from contextlib import ExitStack
from ctypes import byref, c_int64, c_uint32, c_uint64, c_void_p, c_wchar_p, memmove, windll

from wallpaper_media import CLOCK_HZ, HRESULT, OBJECT_OUT, UINT32_OUT, check, guid, method


MAJOR_TYPE = guid("48eba18e-f8c9-4687-bf11-0a74c9f96a8f")
SUBTYPE = guid("f7e34c9a-42e8-4714-b74b-cb29d72c35e5")
VIDEO = guid("73646976-0000-0010-8000-00aa00389b71")
H264 = guid("34363248-0000-0010-8000-00aa00389b71")
RGB32 = guid("00000016-0000-0010-8000-00aa00389b71")
BITRATE = guid("20332624-fb0d-4d9e-bd0d-cbf6786c102e")
INTERLACE = guid("e2724bb8-e676-4806-b4b2-a8d6efb44ccd")
FRAME_SIZE = guid("1652c33d-d6b2-4012-b834-72030849a37d")
FRAME_RATE = guid("c459a2e8-3d2c-4e44-b132-fee5156c7bb0")
PIXEL_ASPECT_RATIO = guid("c6376a1e-8d0a-4027-be45-6d9a0ad39bb6")
DEFAULT_STRIDE = guid("644b4e48-1e02-4516-b0eb-c01ca9d49ac6")
DISABLE_THROTTLING = guid("08b845d8-2b74-4afe-9d53-be16d2d5ae4f")


def media_type(cleanup, subtype, width, height, fps):
    result = c_void_p()
    check(windll.mfplat.MFCreateMediaType(byref(result)), "MFCreateMediaType")
    cleanup.callback(method(result, 2, "Release", c_uint32))
    set_guid = method(result, 24, "SetGUID", HRESULT, c_void_p, c_void_p)
    set_uint64 = method(result, 22, "SetUINT64", HRESULT, c_void_p, c_uint64)
    set_uint32 = method(result, 21, "SetUINT32", HRESULT, c_void_p, c_uint32)
    set_guid(MAJOR_TYPE, VIDEO)
    set_guid(SUBTYPE, subtype)
    set_uint32(INTERLACE, 2)
    set_uint64(FRAME_SIZE, (width << 32) | height)
    set_uint64(FRAME_RATE, (fps << 32) | 1)
    set_uint64(PIXEL_ASPECT_RATIO, (1 << 32) | 1)
    if subtype is H264:
        set_uint32(BITRATE, 8_000_000)
    else:
        set_uint32(DEFAULT_STRIDE, -width * 4)
    return result


def write_sample(send_sample, stream, timestamp, duration, rows):
    # Media Foundation expects bottom-up storage for RGB32 video.
    data = b"".join(reversed(rows))
    with ExitStack() as release_sample:
        buffer = c_void_p()
        check(windll.mfplat.MFCreateMemoryBuffer(len(data), byref(buffer)), "MFCreateMemoryBuffer")
        release_sample.callback(method(buffer, 2, "Release", c_uint32))
        address = c_void_p()
        method(buffer, 3, "Lock", HRESULT, OBJECT_OUT, UINT32_OUT, UINT32_OUT)(byref(address), None, None)
        try:
            memmove(address, data, len(data))
        finally:
            method(buffer, 4, "Unlock", HRESULT)()
        method(buffer, 6, "SetCurrentLength", HRESULT, c_uint32)(len(data))

        sample = c_void_p()
        check(windll.mfplat.MFCreateSample(byref(sample)), "MFCreateSample")
        release_sample.callback(method(sample, 2, "Release", c_uint32))
        method(sample, 42, "AddBuffer", HRESULT, c_void_p)(buffer)
        method(sample, 36, "SetSampleTime", HRESULT, c_int64)(timestamp)
        method(sample, 38, "SetSampleDuration", HRESULT, c_int64)(duration)
        send_sample(stream, sample)


def write_mp4(frames, target, *, width, height, fps):
    temporary = target.with_suffix(".partial.mp4")
    with temporary.open("xb"):
        pass
    try:
        with ExitStack() as cleanup:
            check(windll.ole32.CoInitializeEx(None, 0), "CoInitializeEx")
            cleanup.callback(windll.ole32.CoUninitialize)
            check(windll.mfplat.MFStartup(0x00020070, 0), "MFStartup")
            cleanup.callback(windll.mfplat.MFShutdown)

            attributes = c_void_p()
            check(windll.mfplat.MFCreateAttributes(byref(attributes), 1), "MFCreateAttributes")
            cleanup.callback(method(attributes, 2, "Release", c_uint32))
            method(attributes, 21, "SetUINT32", HRESULT, c_void_p, c_uint32)(DISABLE_THROTTLING, 1)

            writer = c_void_p()
            check(windll.mfreadwrite.MFCreateSinkWriterFromURL(
                c_wchar_p(str(temporary.resolve())), None, attributes, byref(writer),
            ), "MFCreateSinkWriterFromURL")
            cleanup.callback(method(writer, 2, "Release", c_uint32))
            output = media_type(cleanup, H264, width, height, fps)
            source = media_type(cleanup, RGB32, width, height, fps)
            stream = c_uint32()
            method(writer, 3, "AddStream", HRESULT, c_void_p, UINT32_OUT)(output, byref(stream))
            method(writer, 4, "SetInputMediaType", HRESULT, c_uint32, c_void_p, c_void_p)(stream, source, None)
            method(writer, 5, "BeginWriting", HRESULT)()
            send_sample = method(writer, 6, "WriteSample", HRESULT, c_uint32, c_void_p)

            count, end_time = 0, 0
            for count, (timestamp, duration, rows) in enumerate(frames, 1):
                write_sample(send_sample, stream, timestamp, duration, rows)
                end_time = timestamp + duration
                if count % 100 == 0:
                    print(f"{count} frames", flush=True)
            if not count:
                raise ValueError("No frames for the video")
            method(writer, 11, "Finalize", HRESULT)()
        temporary.replace(target)
    except BaseException:
        temporary.unlink(missing_ok=True)
        raise
    print(f"{target.name}: {width}×{height}, {count} frames, {end_time / CLOCK_HZ:.3f} s", flush=True)
