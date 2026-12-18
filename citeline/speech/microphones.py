"""Microphone discovery and level metering (PulseAudio API; works on PipeWire).

Microphones are identified by their PulseAudio source name (on PipeWire
that's the node name, e.g. "alsa_input.usb-046d_MX_Brio_...analog-stereo"),
which is stable across reboots and replugging.

The "microphone" setting is "" (the default: whatever GNOME's Sound settings
call the default input) or a source name.

The PulseAudio provider is used even on PipeWire (via pipewire-pulse)
because it's also what a Flatpak sees through --socket=pulseaudio.
"""

from dataclasses import dataclass

import gi
from gi.repository import GLib

from citeline.i18n import _

# GStreamer is only needed to talk to devices; the choosing/switching logic
# below works without it (and so does importing this module).
try:
    gi.require_version("Gst", "1.0")
    from gi.repository import Gst
except (ImportError, ValueError):
    Gst = None

SYSTEM_DEFAULT = ""  # setting value: the system's default input
DEFAULT = SYSTEM_DEFAULT


@dataclass(frozen=True)
class Microphone:
    id: str            # PulseAudio source name
    name: str          # human-readable description
    is_default: bool


def _init():
    if Gst is None:
        raise ImportError(_("GStreamer (Gst typelib) is not installed"))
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

    def list(self) -> list[Microphone]:
        """Every input (not speaker monitors), system default first."""
        if self._provider is None:
            return []
        # A one-off probe (provider not started) doesn't reliably say which
        # source is the default; a started provider does.
        if self._watch is None and self._provider.start():
            devices = self._provider.get_devices()
            self._provider.stop()
        else:
            devices = self._provider.get_devices()
        mics = [m for m in map(_to_microphone, devices) if m is not None]
        mics.sort(key=lambda m: (not m.is_default, m.name.casefold()))
        return mics

    def default(self) -> Microphone | None:
        return next((m for m in self.list() if m.is_default), None)

    def find(self, mic_id: str) -> Microphone | None:
        return next((m for m in self.list() if m.id == mic_id), None)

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


def choose(setting: str, monitor: "MicrophoneMonitor | None" = None) -> Choice:
    """Resolve the microphone setting ("" = system default) against connected devices."""
    monitor = monitor or MicrophoneMonitor()
    default = monitor.default() if monitor.available else None
    if not setting:
        return Choice(source_description(""), default)
    if not monitor.available:
        return Choice(source_description(setting), None)
    mic = monitor.find(setting)
    if mic is not None:
        return Choice(source_description(setting), mic)
    return Choice(source_description(""), default,
                  _("The chosen microphone isn't connected; using the system default."))


def resolve(mic_id: str, monitor: "MicrophoneMonitor | None" = None) -> tuple[str, str | None]:
    """(source description, notice) — for callers that only need the source."""
    choice = choose(mic_id, monitor)
    return choice.source, choice.notice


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
            self._error(_("couldn't open the microphone"))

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
