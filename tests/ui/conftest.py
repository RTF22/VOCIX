import gc
import time
import tkinter as tk

import pytest


@pytest.fixture(autouse=True)
def _free_previous_windows():
    """Räumt Tk-Objekte des vorigen Tests im Hauptthread ab. Sammelt sie sonst der
    Overlay-Thread eines späteren Tests ein, bricht Tcl den ganzen Testlauf ab.
    Erst hier statt nach dem Test, weil pytest dessen Fixtures so lange festhält."""
    gc.collect()


@pytest.fixture
def root():
    """Unsichtbares Hauptfenster. Tk startet unter Windows gelegentlich erst im
    zweiten Anlauf; ohne Wiederholung fielen dann zufällig Tests aus."""
    for attempt in range(5):
        try:
            r = tk.Tk()
            break
        except tk.TclError as e:
            error = e
            time.sleep(0.2)
    else:
        pytest.skip(f"Tk startet nicht: {error}")
    r.withdraw()
    yield r
    r.destroy()
