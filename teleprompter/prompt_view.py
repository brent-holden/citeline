"""PromptView: custom GTK4 widget that renders the scrolling script."""

import gi

gi.require_version("Gdk", "4.0")
gi.require_version("Graphene", "1.0")
gi.require_version("Gtk", "4.0")
gi.require_version("Pango", "1.0")

from gi.repository import Gdk, GObject, Graphene, Gtk, Pango  # noqa: E402

# Fraction of the viewport height kept blank above/below the reading line.
PAD_FRACTION = 0.25

# Fraction of the viewport width kept blank on each side of the text.
MARGIN_FRACTION = 0.05

# The prompter is always dark, independent of the desktop theme.
BACKGROUND = Gdk.RGBA()
BACKGROUND.parse("#0b0b0f")

# Voice follow: spoken words take the highlight colour at this opacity; the
# most recent one is drawn at full strength and underlined. (Colour/underline
# only — never weight — so highlighting doesn't re-wrap the text.)
SPOKEN_ALPHA = 0.6


def _point(x: float, y: float) -> Graphene.Point:
    # Graphene.Point(x=..., y=...) silently ignores its keyword arguments
    # and yields (0, 0); init() is the reliable way to set the fields.
    p = Graphene.Point()
    p.init(float(x), float(y))
    return p


class PromptView(Gtk.Widget):
    """Draws the script text offset by the scroll position.

    Emits "jump-requested" (fraction: float) when the user clicks the view;
    the fraction corresponds to the script line under the cursor.
    """

    __gsignals__ = {
        "jump-requested": (GObject.SignalFlags.RUN_FIRST, None, (float,)),
    }

    def __init__(
        self,
        script,
        controller,
        font_family: str = "Sans",
        font_size: int = 48,
        line_spacing: float = 1.4,
        flip_horizontal: bool = False,
        flip_vertical: bool = False,
    ) -> None:
        super().__init__()
        self.script = script
        self.controller = controller
        self.flip_horizontal = bool(flip_horizontal)
        self.flip_vertical = bool(flip_vertical)
        self.text_color = Gdk.RGBA()
        self.text_color.parse("#ffffff")
        self.highlight_color = Gdk.RGBA()
        self.highlight_color.parse("#ffc94d")
        self._spoken_end = 0          # byte offset: text before this has been said
        self._current = None          # (start, end) bytes of the latest spoken word

        self._font_family = font_family
        self._font_size = int(font_size)
        self._line_spacing = float(line_spacing)

        self._layout: Pango.Layout | None = None
        self._layout_width = -1
        self._layout_height = 0.0

        click = Gtk.GestureClick()
        click.connect("released", self._on_click_released)
        self.add_controller(click)

    # --- configuration -----------------------------------------------------

    def apply_typography(
        self, font_family: str, font_size: int, line_spacing: float
    ) -> None:
        """Change font/spacing; forces a re-layout on the next draw/measure."""
        self._font_family = font_family
        self._font_size = int(font_size)
        self._line_spacing = float(line_spacing)
        self._layout = None
        self._layout_width = -1
        self.queue_draw()

    def apply_flip(self, flip_horizontal: bool, flip_vertical: bool) -> None:
        self.flip_horizontal = bool(flip_horizontal)
        self.flip_vertical = bool(flip_vertical)
        self.queue_draw()

    def set_text_color(self, color: Gdk.RGBA) -> None:
        self.text_color = color
        self.queue_draw()

    def set_highlight_color(self, color: Gdk.RGBA) -> None:
        self.highlight_color = color
        self._apply_attributes()

    def set_spoken(self, spoken_end: int, current: tuple[int, int] | None = None) -> None:
        """Highlight script bytes [0, spoken_end); current = latest word's range."""
        spoken_end = max(0, int(spoken_end))
        if (spoken_end, current) == (self._spoken_end, self._current):
            return
        self._spoken_end = spoken_end
        self._current = current
        self._apply_attributes()

    @property
    def spoken_end(self) -> int:
        return self._spoken_end

    def _apply_attributes(self) -> None:
        if self._layout is not None:
            self._layout.set_attributes(self._attributes())
        self.queue_draw()

    def _attributes(self) -> Pango.AttrList | None:
        if self._spoken_end <= 0:
            return None
        attrs = Pango.AttrList()
        c = self.highlight_color

        def span(attr, start, end):
            attr.start_index, attr.end_index = start, end
            attrs.insert(attr)

        rgb = [int(round(v * 65535)) for v in (c.red, c.green, c.blue)]
        span(Pango.attr_foreground_new(*rgb), 0, self._spoken_end)
        if self._current is not None:
            start, end = self._current
            span(Pango.attr_foreground_alpha_new(int(SPOKEN_ALPHA * 65535)), 0, start)
            span(Pango.attr_underline_new(Pango.Underline.SINGLE), start, end)
        else:
            span(Pango.attr_foreground_alpha_new(int(SPOKEN_ALPHA * 65535)), 0, self._spoken_end)
        return attrs

    # --- layout --------------------------------------------------------------

    def _font_description(self) -> Pango.FontDescription:
        desc = Pango.FontDescription.new()
        desc.set_family(self._font_family)
        desc.set_size(self._font_size * Pango.SCALE)
        return desc

    def _layout_for(self, width_px: int):
        """Return a cached Pango.Layout wrapped at width_px, syncing the controller."""
        width_px = max(1, int(width_px))
        if self._layout is not None and self._layout_width == width_px:
            return self._layout
        layout = self.create_pango_layout(self.script.text)
        layout.set_font_description(self._font_description())
        layout.set_width(width_px * Pango.SCALE)
        layout.set_line_spacing(self._line_spacing)
        layout.set_attributes(self._attributes())
        self._layout = layout
        self._layout_width = width_px
        self._layout_height = layout.get_pixel_size().height
        self.controller.set_total_height(float(self._layout_height))
        return layout

    # --- geometry --------------------------------------------------------------

    def fraction_from_y(self, y: float) -> float:
        """Map a widget-local y coordinate to a fraction of the script.

        The line under the cursor (accounting for the current scroll offset
        and the top padding) becomes the jump target. Clamped to 0..1.
        """
        total = self._layout_height
        if total <= 0:
            return 0.0
        height = float(self.get_height() or 1)
        if self.flip_vertical:
            y = height - y
        text_y = y - PAD_FRACTION * height + self.controller.position_px
        fraction = text_y / total
        return max(0.0, min(1.0, fraction))

    def line_top_px(self, byte_index: int) -> float | None:
        """Top y (text coordinates) of the line holding byte_index, once laid out."""
        if self._layout is None:
            return None
        byte_index = max(0, min(byte_index, len(self.script.text.encode())))
        rect = self._layout.index_to_pos(byte_index)
        return rect.y / Pango.SCALE

    def byte_at_fraction(self, fraction: float) -> int:
        """Byte offset at the start of the line at fraction of the script height."""
        layout = self._layout
        if layout is None:
            return 0
        y = int(max(0.0, min(1.0, fraction)) * self._layout_height * Pango.SCALE)
        _inside, index, _trailing = layout.xy_to_index(0, y)
        return index

    def text_width_for(self, width: float) -> int:
        """Wrap width for the text inside a viewport of the given width."""
        return max(1, int(width - 2 * self._margin(width)))

    @staticmethod
    def _margin(width: float) -> float:
        return MARGIN_FRACTION * width

    # --- GTK virtual methods ----------------------------------------------------

    def do_measure(self, orientation, for_size: int):
        # A viewport: any size works, so ask for a modest one and leave the
        # (expensive, scroll-affecting) layout to render time.
        natural = 480 if orientation == Gtk.Orientation.HORIZONTAL else 320
        return (1, natural, -1, -1)

    def do_snapshot(self, snapshot) -> None:
        self.render(snapshot, self.get_width() or 1, self.get_height() or 1)

    def render(self, snapshot, width: float, height: float) -> None:
        """Draw the prompter into snapshot for a width x height viewport."""
        layout = self._layout_for(self.text_width_for(width))

        viewport = Graphene.Rect()
        viewport.init(0, 0, width, height)
        # Clip to the viewport: text scrolled past the top must not paint
        # over the header bar (GTK doesn't clip a widget's drawing for it).
        snapshot.push_clip(viewport)
        snapshot.append_color(BACKGROUND, viewport)

        # Mirror transforms for beam-splitter rigs: the whole render —
        # scroll motion included — is mirrored, so order the transforms to
        # wrap the widget and apply the scroll translate inside them.
        if self.flip_horizontal or self.flip_vertical:
            snapshot.translate(_point(
                width if self.flip_horizontal else 0,
                height if self.flip_vertical else 0,
            ))
            snapshot.scale(
                -1 if self.flip_horizontal else 1,
                -1 if self.flip_vertical else 1,
            )

        padding = PAD_FRACTION * height
        snapshot.translate(_point(self._margin(width), padding - self.controller.position_px))
        snapshot.append_layout(layout, self.text_color)
        snapshot.pop()  # the viewport clip

    # --- input --------------------------------------------------------------------

    def _on_click_released(self, gesture, n_press, x, y) -> None:
        self.emit("jump-requested", self.fraction_from_y(y))
