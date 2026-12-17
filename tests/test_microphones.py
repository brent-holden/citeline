"""Microphone discovery, selection and level metering (no real devices needed)."""

import pytest

import gi

try:
    gi.require_version("Gst", "1.0")
    from gi.repository import Gst
except (ImportError, ValueError):
    pytest.skip("GStreamer typelib not installed", allow_module_level=True)

from teleprompter.speech import microphones  # noqa: E402
from teleprompter.speech.microphones import (  # noqa: E402
    LevelMeter, Microphone, MicrophoneMonitor, _to_microphone, resolve, source_description,
)
from tests.loop import pump_until  # noqa: E402

Gst.init(None)


def need_elements(*names):
    missing = [n for n in names if Gst.ElementFactory.find(n) is None]
    if missing:
        pytest.skip(f"GStreamer elements missing: {missing}")


class FakeElement:
    def __init__(self, device):
        self.device = device

    def find_property(self, name):
        return name == "device" or None

    def get_property(self, name):
        return self.device


class FakeDevice:
    def __init__(self, name, source, klass="Audio/Source", props="props"):
        self.name, self.source, self.klass = name, source, klass
        self.props = Gst.Structure.from_string(props)[0]

    def get_device_class(self):
        return self.klass

    def get_properties(self):
        return self.props

    def create_element(self, _name):
        return FakeElement(self.source)

    def get_display_name(self):
        return self.name


class FakeMonitor:
    available = True

    def __init__(self, mics):
        self.mics = mics

    def find(self, mic_id):
        return next((m for m in self.mics if m.id == mic_id), None)


def test_source_description():
    assert source_description("") == "pulsesrc"
    assert source_description("alsa_input.usb-x") == 'pulsesrc device="alsa_input.usb-x"'
    assert source_description('we"ird') == 'pulsesrc device="we\\"ird"'


def test_real_inputs_are_kept_monitors_and_outputs_dropped():
    brio = FakeDevice("MX Brio", "alsa_input.usb-brio", props="props, device.class=sound, is-default=true")
    monitor = FakeDevice("Monitor of Speaker", "alsa_output.speaker.monitor",
                         props="props, device.class=monitor")
    speaker = FakeDevice("Speaker", "alsa_output.speaker", klass="Audio/Sink")
    assert _to_microphone(brio) == Microphone("alsa_input.usb-brio", "MX Brio", True)
    assert _to_microphone(monitor) is None
    assert _to_microphone(speaker) is None


def test_resolve_falls_back_when_the_mic_is_unplugged():
    mon = FakeMonitor([Microphone("alsa_input.usb-brio", "MX Brio", False)])
    assert resolve("", mon) == ("pulsesrc", None)
    assert resolve("alsa_input.usb-brio", mon) == ('pulsesrc device="alsa_input.usb-brio"', None)
    source, warning = resolve("alsa_input.gone", mon)
    assert source == "pulsesrc" and "isn't connected" in warning


def test_monitor_lists_without_crashing():
    # Real provider: on a desktop this lists your mics; in CI (no sound server) it's empty.
    mics = MicrophoneMonitor().list()
    assert all(isinstance(m, Microphone) and m.id for m in mics)
    assert sum(m.is_default for m in mics) <= 1


def test_mics_sorted_default_first(monkeypatch):
    devices = [
        FakeDevice("Zed mic", "z", props="props, device.class=sound"),
        FakeDevice("Dock", "d", props="props, device.class=sound, is-default=true"),
        FakeDevice("Alpha mic", "a", props="props, device.class=sound"),
    ]

    class Provider:
        def start(self):
            return True

        def stop(self):
            pass

        def get_devices(self):
            return devices

    mon = MicrophoneMonitor()
    mon._provider = Provider()
    assert [m.name for m in mon.list()] == ["Dock", "Alpha mic", "Zed mic"]
    assert mon.default().id == "d"


@pytest.mark.parametrize("wave, expect_loud", [("sine", True), ("silence", False)])
def test_level_meter(wave, expect_loud):
    need_elements("audiotestsrc", "audioconvert", "level", "fakesink")
    levels = []
    meter = LevelMeter("", levels.append, source=f"audiotestsrc wave={wave} volume=0.8 is-live=true")
    meter.start()
    assert pump_until(lambda: len(levels) >= 3, timeout_ms=5000)
    meter.stop()
    assert not meter.running
    assert (max(levels) > 0.8) == expect_loud


def test_level_meter_reports_errors():
    errors = []
    meter = LevelMeter("", lambda v: None, errors.append, source="nosuchelement")
    meter.start()
    assert errors and not meter.running
