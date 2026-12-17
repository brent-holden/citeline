"""Microphone discovery and level metering (PulseAudio API; works on PipeWire).

Microphones are identified by their PulseAudio source name (on PipeWire
that's the node name, e.g. "alsa_input.usb-046d_MX_Brio_...analog-stereo"),
which is stable across reboots and replugging.

The "microphone" setting is AUTO ("", the default: pick a real mic and switch
to whichever one actually hears you), SYSTEM_DEFAULT, or a source name.

The PulseAudio provider is used even on PipeWire (via pipewire-pulse)
because it's also what a Flatpak sees through --socket=pulseaudio.
"""

import re
from dataclasses import dataclass, field

import gi
from gi.repository import GLib

# GStreamer is only needed to talk to devices; the choosing/switching logic
# below works without it (and so does importing this module).
try:
    gi.require_version("Gst", "1.0")
    from gi.repository import Gst
except (ImportError, ValueError):
    Gst = None

AUTO = ""                   # setting: choose automatically (default)
SYSTEM_DEFAULT = "@default"  # setting: whatever GNOME's Sound settings call the default
DEFAULT = AUTO               # backwards-compatible name

# Inputs that carry digital audio from other equipment, not a microphone:
# S/PDIF (IEC958) and HDMI/DisplayPort capture. They deliver silence otherwise.
_DIGITAL = re.compile(r"iec958|spdif|hdmi|displayport", re.IGNORECASE)


@dataclass(frozen=True)
class Microphone:
    id: str            # PulseAudio source name
    name: str          # human-readable description
    is_default: bool

    @property
    def is_digital_input(self) -> bool:
        return bool(_DIGITAL.search(self.id) or _DIGITAL.search(self.name))


def _init():
    if Gst is None:
        raise ImportError("GStreamer (Gst typelib) is not installed")
    if not Gst.is_initialized():
        Gst.init(None)


def _field(structure, name, fallback=None):
    if structure is not None and structure.has_field(name):
        return structure.get_value(name)
    return fallback


def _to_microphone(device) -> Microphone | None:
    if device.get_device_class() != "Audio/Source":
        return None
    props = device.get_properties()
    if _field(props, "device.class") == "monitor":
        return None  # "Monitor of <speakers>": loopback of an output, not a mic
    element = device.create_element(None)
    if element is None or element.find_property("device") is None:
        return None
    source = element.get_property("device")
    if not source:
        return None
    return Microphone(source, device.get_display_name(), bool(_field(props, "is-default", False)))


def source_description(mic_id: str) -> str:
    """GStreamer source for a microphone id ("" = system default)."""
    if not mic_id:
        return "pulsesrc"
    escaped = mic_id.replace("\\", "\\\\").replace('"', '\\"')
    return f'pulsesrc device="{escaped}"'


class MicrophoneMonitor:
    """Lists microphones and reports hot-plug changes on the main loop.

    on_changed() is called (on the main loop) when devices come or go,
    once start() has been called.
    """

    def __init__(self, on_changed=None) -> None:
        _init()
        self.on_changed = on_changed
        self._provider = Gst.DeviceProviderFactory.get_by_name("pulsedeviceprovider")
        self._watch = None

    @property
    def available(self) -> bool:
        return self._provider is not None

    def list(self, include_digital: bool = False) -> list[Microphone]:
        """Inputs, default first; digital (S/PDIF, HDMI) inputs only if asked."""
        if self._provider is None:
            return []
        # A one-off probe (provider not started) doesn't reliably say which
        # source is the default; a started provider does.
        if self._watch is None and self._provider.start():
            devices = self._provider.get_devices()
            self._provider.stop()
        else:
            devices = self._provider.get_devices()
        mics = [m for m in map(_to_microphone, devices)
                if m is not None and (include_digital or not m.is_digital_input)]
        mics.sort(key=lambda m: (not m.is_default, m.name.casefold()))
        return mics

    def default(self) -> Microphone | None:
        return next((m for m in self.list(include_digital=True) if m.is_default), None)

    def find(self, mic_id: str) -> Microphone | None:
        return next((m for m in self.list(include_digital=True) if m.id == mic_id), None)

    def start(self) -> None:
        if self._provider is None or self._watch is not None:
            return
        if not self._provider.start():
            return
        bus = self._provider.get_bus()
        self._watch = bus.add_watch(GLib.PRIORITY_DEFAULT, self._on_message)

    def stop(self) -> None:
        if self._watch is not None:
            GLib.source_remove(self._watch)
            self._watch = None
            self._provider.stop()

    def _on_message(self, _bus, message) -> bool:
        if message.type in (Gst.MessageType.DEVICE_ADDED, Gst.MessageType.DEVICE_REMOVED,
                            Gst.MessageType.DEVICE_CHANGED):
            if self.on_changed:
                self.on_changed()
        return GLib.SOURCE_CONTINUE


@dataclass
class Choice:
    """Which microphone to listen on, and what to tell the user about it."""
    source: str                          # GStreamer source description
    mic: Microphone | None = None        # None: unknown (no device list available)
    notice: str | None = None
    auto: bool = False                   # may switch to a mic that hears better
    candidates: list = field(default_factory=list)  # real mics, for auto-switching


def best_guess(mics: list[Microphone]) -> Microphone | None:
    """The real mic most likely to be the one you speak into."""
    real = [m for m in mics if not m.is_digital_input]
    if not real:
        return None
    for m in real:
        if m.is_default:
            return m
    usb = [m for m in real if "usb" in m.id.lower()]  # webcams, headsets, USB mics
    return (usb or real)[0]


def choose(setting: str, monitor: "MicrophoneMonitor | None" = None) -> Choice:
    """Resolve the microphone setting against the connected devices."""
    monitor = monitor or MicrophoneMonitor()
    mics = monitor.list() if monitor.available else []
    # Even a deliberate choice is rescued if it turns out silent while another
    # mic hears you (auto=True whenever we know the alternatives).
    if setting == SYSTEM_DEFAULT:
        return Choice(source_description(""), monitor.default() if monitor.available else None,
                      auto=bool(mics), candidates=mics)
    if setting and setting != AUTO:
        mic = monitor.find(setting) if monitor.available else None
        if mic is not None or not monitor.available:
            return Choice(source_description(setting), mic, auto=bool(mics), candidates=mics)
        notice = "The chosen microphone isn't connected, so I picked one automatically."
    else:
        notice = None
    mic = best_guess(mics)
    if mic is None:
        return Choice(source_description(""), None, notice, auto=False)
    return Choice(source_description(mic.id), mic, notice, auto=True, candidates=mics)


def resolve(mic_id: str, monitor: "MicrophoneMonitor | None" = None) -> tuple[str, str | None]:
    """(source description, notice) — kept for callers that only need the source."""
    choice = choose(mic_id, monitor)
    return choice.source, choice.notice


class AutoSwitch:
    """Decides when another microphone is clearly the one hearing you.

    Feed it input levels (0..1, as LevelMeter reports them) per mic id; ask
    pick(active) for a better mic. A switch needs the active mic to be near
    silent over the window while another mic carries speech-level sound.
    """

    WINDOW_US = 2_500_000
    SILENT = 0.12   # ~ -53 dBFS: nothing but noise floor
    VOICE = 0.40    # ~ -36 dBFS: someone talking near the mic

    def __init__(self) -> None:
        self._levels: dict[str, list[tuple[int, float]]] = {}

    def update(self, mic_id: str, level: float, now_us: int) -> None:
        samples = self._levels.setdefault(mic_id, [])
        samples.append((now_us, level))
        cutoff = now_us - self.WINDOW_US
        while samples and samples[0][0] < cutoff:
            samples.pop(0)

    def loudest(self, mic_id: str) -> float:
        return max((lv for _, lv in self._levels.get(mic_id, [])), default=0.0)

    def heard_for(self, mic_id: str, now_us: int) -> bool:
        """True once we have a full window of readings for this mic."""
        samples = self._levels.get(mic_id, [])
        return bool(samples) and now_us - samples[0][0] >= self.WINDOW_US * 0.8

    def pick(self, active: str, now_us: int) -> str | None:
        if not self.heard_for(active, now_us) or self.loudest(active) >= self.SILENT:
            return None
        best, best_level = None, self.VOICE
        for mic_id in self._levels:
            if mic_id != active and self.loudest(mic_id) >= best_level:
                best, best_level = mic_id, self.loudest(mic_id)
        return best

    def forget(self, mic_id: str | None = None) -> None:
        if mic_id is None:
            self._levels.clear()
        else:
            self._levels.pop(mic_id, None)


class LevelMeter:
    """Live input level for a microphone, for the Settings "Test" button.

    on_level(fraction 0..1) is called on the main loop ~20 times a second.
    `source` overrides the GStreamer source (tests use audiotestsrc).
    """

    def __init__(self, mic_id: str, on_level, on_error=None, source: str | None = None) -> None:
        _init()
        self.on_level = on_level
        self.on_error = on_error
        self._source = source or source_description(mic_id)
        self._pipeline = None

    @property
    def running(self) -> bool:
        return self._pipeline is not None

    def start(self) -> None:
        if self._pipeline is not None:
            return
        try:
            self._pipeline = Gst.parse_launch(
                f"{self._source} ! audioconvert ! "
                "level interval=50000000 post-messages=true ! fakesink sync=false")
        except GLib.Error as exc:
            self._error(exc.message)
            return
        bus = self._pipeline.get_bus()
        bus.add_signal_watch()
        bus.connect("message::element", self._on_element)
        bus.connect("message::error", lambda _b, m: self._error(m.parse_error()[0].message))
        if self._pipeline.set_state(Gst.State.PLAYING) == Gst.StateChangeReturn.FAILURE:
            self._error("couldn't open the microphone")

    def stop(self) -> None:
        if self._pipeline is not None:
            self._pipeline.set_state(Gst.State.NULL)
            self._pipeline.get_bus().remove_signal_watch()
            self._pipeline = None

    def _error(self, message: str) -> None:
        self.stop()
        if self.on_error:
            self.on_error(message)

    def _on_element(self, _bus, message) -> None:
        s = message.get_structure()
        if s is None or s.get_name() != "level":
            return
        peaks = s.get_value("peak")  # dBFS per channel
        if not peaks:
            return
        db = max(peaks)
        # -60 dB (silence) .. 0 dB (full scale) -> 0..1
        self.on_level(max(0.0, min(1.0, (db + 60.0) / 60.0)))
