import time
import tkinter as tk

import pytest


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
