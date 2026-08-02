"""Lamp control, abstracted so one acquisition path serves bench and simulator.

The photon-transfer method needs a dark frame at *every* exposure in the sweep,
because the quantity fitted is lit-minus-dark on both axes. On a bench without
a shutter that means running the sweep twice -- once lit, once with the lamp
covered -- rather than interleaving, since asking an operator to cover and
uncover a lamp fifty times is how runs get abandoned halfway.

Implementations:

* :class:`PromptLamp` -- asks the operator once per pass. The default.
* :class:`NullLamp` -- for a bench where the lamp is left on and only dark
  frames from a capped lens are available; degrades the run honestly.
* :class:`CallableLamp` -- wraps any switching function, for a lamp on a relay
  or a bench supply with remote control.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any, Protocol


class Lamp(Protocol):
    """Something that can be switched between lit and dark."""

    def on(self) -> None: ...

    def off(self) -> None: ...

    @property
    def can_switch(self) -> bool: ...


class PromptLamp:
    """Asks the operator to cover and uncover the source."""

    def __init__(self, prompt: Callable[[str], Any] | None = None) -> None:
        self._prompt = prompt or (lambda message: input(f"{message} [Enter] "))

    @property
    def can_switch(self) -> bool:
        return True

    def on(self) -> None:
        self._prompt("Uncover the source (lamp ON), then press Enter")

    def off(self) -> None:
        self._prompt("Cover the source completely (lamp OFF), then press Enter")


class NullLamp:
    """A lamp that cannot be switched. Blocks needing darks will say so."""

    @property
    def can_switch(self) -> bool:
        return False

    def on(self) -> None:
        return None

    def off(self) -> None:
        return None


class CallableLamp:
    """Wraps user-supplied switching functions."""

    def __init__(self, turn_on: Callable[[], Any], turn_off: Callable[[], Any]) -> None:
        self._on = turn_on
        self._off = turn_off

    @property
    def can_switch(self) -> bool:
        return True

    def on(self) -> None:
        self._on()

    def off(self) -> None:
        self._off()


class SyntheticLamp:
    """Switches the illumination of a :class:`~camchar.core.synthetic.SyntheticCamera`."""

    def __init__(self, camera: Any, rate_e_per_s: float) -> None:
        self._camera = camera
        self._rate = rate_e_per_s

    @property
    def can_switch(self) -> bool:
        return True

    def on(self) -> None:
        self._camera.illumination_e_per_s = self._rate

    def off(self) -> None:
        self._camera.illumination_e_per_s = 0.0
