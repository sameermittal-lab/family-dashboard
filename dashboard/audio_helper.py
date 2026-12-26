"""Isolated Windows Core Audio helper.

pycaw/comtypes call native COM code. Running it in this short-lived child keeps
a driver or COM failure from terminating the dashboard server.
"""
import json
import sys


def _volume_interface():
    from ctypes import POINTER, cast

    from comtypes import CLSCTX_ALL
    from pycaw.pycaw import AudioUtilities, IAudioEndpointVolume

    target = AudioUtilities.GetSpeakers()
    if not hasattr(target, "Activate"):
        for attr in ("_dev", "iunknown"):
            inner = getattr(target, attr, None)
            if inner is not None and hasattr(inner, "Activate"):
                target = inner
                break
    interface = target.Activate(IAudioEndpointVolume._iid_, CLSCTX_ALL, None)
    return cast(interface, POINTER(IAudioEndpointVolume))


def main(argv):
    if sys.platform != "win32" or len(argv) < 2:
        return 2
    import comtypes

    comtypes.CoInitialize()
    try:
        volume = _volume_interface()
        action = argv[1]
        if action == "get":
            result = {"volume": int(round(volume.GetMasterVolumeLevelScalar() * 100)), "muted": bool(volume.GetMute())}
        elif action == "set" and len(argv) == 3:
            level = max(0, min(100, int(argv[2])))
            volume.SetMasterVolumeLevelScalar(level / 100, None)
            result = {"volume": level}
        elif action == "mute" and len(argv) == 3:
            target = not volume.GetMute() if argv[2] == "toggle" else argv[2] == "1"
            volume.SetMute(target, None)
            result = {"muted": bool(target)}
        else:
            return 2
        print(json.dumps(result, separators=(",", ":")))
        return 0
    except Exception as exc:  # noqa: BLE001 - native libraries raise several COM exception types
        print(type(exc).__name__, file=sys.stderr)
        return 3
    finally:
        comtypes.CoUninitialize()


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
