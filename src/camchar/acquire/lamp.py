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
from pathlib import Path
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
        if getattr(self, "_state", None) == "on":
            return
        self._state = "on"
        self._prompt("Uncover the source (lamp ON), then press Enter")

    def off(self) -> None:
        if getattr(self, "_state", None) == "off":
            return
        self._state = "off"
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


class FileLamp:
    """Hand the cover/uncover step off through the filesystem.

    Written for the case where whoever is driving the run cannot reach the
    operator's keyboard -- an agent orchestrating the acquisition, a remote
    session, a scripted bench. The lamp writes what it needs into a request
    file and blocks until an acknowledgement file agrees, so the run pauses
    exactly where a prompt would have, without owning a terminal.

    It never proceeds on a timeout. Continuing without confirmation would
    acquire "dark" frames under a lit source, which is the one failure this
    whole block exists to avoid, and it would look entirely plausible.
    """

    def __init__(
        self,
        request_path: Path | str,
        ack_path: Path | str,
        timeout_s: float = 1800.0,
        poll_s: float = 1.0,
    ) -> None:
        self.request_path = Path(request_path)
        self.ack_path = Path(ack_path)
        self.timeout_s = timeout_s
        self.poll_s = poll_s
        self.request_path.parent.mkdir(parents=True, exist_ok=True)

    @property
    def can_switch(self) -> bool:
        return True

    def on(self) -> None:
        self._request("on")

    def off(self) -> None:
        self._request("off")

    def _already(self, state: str) -> bool:
        """Skip a request for the state the lamp is already in.

        Every request is a physical intervention: someone walks to the bench and
        moves a cover. Repeat requests for an unchanged state are pure handling,
        and handling is what knocks a carefully aimed field out of alignment.
        """
        if getattr(self, "_state", None) == state:
            return True
        self._state = state
        return False

    def _request(self, state: str) -> None:
        import time

        if self._already(state):
            return

        # Every request carries a fresh serial number, and the acknowledgement
        # must quote it back. Without this, an acknowledgement written for an
        # earlier request silently satisfies a later one -- which is exactly how
        # a whole photon-transfer sweep once ran with the source still covered,
        # producing 24 rungs of zero signal that looked like a valid dataset.
        self._serial = getattr(self, "_serial", 0) + 1
        token = f"{state} {self._serial}"
        self.request_path.write_text(token, encoding="utf-8")
        deadline = time.monotonic() + self.timeout_s
        while time.monotonic() < deadline:
            try:
                if self.ack_path.read_text(encoding="utf-8").strip() == token:
                    return
            except OSError:
                pass
            time.sleep(self.poll_s)
        raise TimeoutError(
            f"no confirmation of request {token!r} after "
            f"{self.timeout_s:.0f}s; refusing to continue, because acquiring "
            "dark frames under a lit source produces plausible and wrong results"
        )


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
