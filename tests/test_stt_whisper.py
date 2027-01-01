"""Tests für WhisperSTT — verifiziert task-kwarg für Translate-Modus."""
from __future__ import annotations

import sys
import types
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import numpy as np
import pytest


@pytest.fixture
def whisper_stub(monkeypatch):
    """Ersetzt faster_whisper durch ein Stub-Modul, das WhisperModel als MagicMock liefert."""
    captured = {}

    class _FakeModel:
        def __init__(self, *args, **kwargs):
            captured["init_args"] = args
            captured["init_kwargs"] = kwargs
            self.transcribe = MagicMock()
            self.transcribe.return_value = (
                iter([SimpleNamespace(text="hello world")]),
                SimpleNamespace(language="de", language_probability=0.95),
            )
            captured["model"] = self

    fake_module = types.ModuleType("faster_whisper")
    fake_module.WhisperModel = _FakeModel
    monkeypatch.setitem(sys.modules, "faster_whisper", fake_module)

    # whisper_stt ggf. schon importiert → neu laden, damit die gepatchte
    # WhisperModel-Klasse greift.
    sys.modules.pop("vocix.stt.whisper_stt", None)
    return captured


def _make_config(translate: bool, tmp_path) -> "Config":
    from vocix.config import Config
    cfg = Config()
    cfg.whisper_model_dir = str(tmp_path)
    cfg.translate_to_english = translate
    return cfg


def test_transcribe_without_translate_omits_task_kwarg(whisper_stub, tmp_path):
    from vocix.stt.whisper_stt import WhisperSTT

    cfg = _make_config(translate=False, tmp_path=tmp_path)
    stt = WhisperSTT(cfg)
    stt.transcribe(np.zeros(16000, dtype=np.float32))

    kwargs = whisper_stub["model"].transcribe.call_args.kwargs
    assert "task" not in kwargs
    assert kwargs["language"] == cfg.whisper_language


def test_transcribe_with_translate_sets_task_translate(whisper_stub, tmp_path):
    from vocix.stt.whisper_stt import WhisperSTT

    cfg = _make_config(translate=True, tmp_path=tmp_path)
    stt = WhisperSTT(cfg)
    stt.transcribe(np.zeros(16000, dtype=np.float32))

    kwargs = whisper_stub["model"].transcribe.call_args.kwargs
    assert kwargs.get("task") == "translate"
    assert kwargs["language"] == cfg.whisper_language


def test_resolve_device_cpu_forced(monkeypatch):
    sys.modules.pop("vocix.stt.whisper_stt", None)
    from vocix.stt.whisper_stt import _resolve_device

    device, compute = _resolve_device("cpu")
    assert device == "cpu"
    assert compute == "int8"


def test_resolve_device_gpu_forced(monkeypatch):
    sys.modules.pop("vocix.stt.whisper_stt", None)
    from vocix.stt.whisper_stt import _resolve_device

    device, compute = _resolve_device("gpu")
    assert device == "cuda"
    assert compute == "float16"


def test_resolve_device_auto_falls_back_to_cpu_without_cuda(monkeypatch):
    sys.modules.pop("vocix.stt.whisper_stt", None)
    import vocix.stt.whisper_stt as mod

    monkeypatch.setattr(mod, "cuda_available", lambda: False)
    device, compute = mod._resolve_device("auto")
    assert device == "cpu"
    assert compute == "int8"


def test_resolve_device_auto_picks_cuda_when_available(monkeypatch):
    sys.modules.pop("vocix.stt.whisper_stt", None)
    import vocix.stt.whisper_stt as mod

    monkeypatch.setattr(mod, "cuda_available", lambda: True)
    device, compute = mod._resolve_device("auto")
    assert device == "cuda"
    assert compute == "float16"


def test_whisper_init_passes_device_and_compute_type(whisper_stub, tmp_path, monkeypatch):
    import vocix.stt.whisper_stt as mod
    monkeypatch.setattr(mod, "cuda_available", lambda: False)

    cfg = _make_config(translate=False, tmp_path=tmp_path)
    cfg.whisper_acceleration = "cpu"
    mod.WhisperSTT(cfg)

    init_kwargs = whisper_stub["init_kwargs"]
    assert init_kwargs["device"] == "cpu"
    assert init_kwargs["compute_type"] == "int8"


@pytest.fixture
def device_aware_whisper_stub(monkeypatch):
    """WhisperModel-Stub, der auf device='cuda' fehlschlägt und auf 'cpu' lädt.

    Bildet eine Maschine nach, die ein CUDA-Device sieht, dieses aber kein
    effizientes float16 unterstützt (der reale Fehlerfall aus dem Bugreport).
    Sammelt alle Init-kwargs in der Reihenfolge der Versuche.
    """
    captured = {"inits": []}

    class _DeviceAwareModel:
        def __init__(self, *args, **kwargs):
            captured["inits"].append(kwargs)
            if kwargs.get("device") == "cuda":
                raise ValueError(
                    "Requested float16 compute type, but the target device "
                    "or backend do not support efficient float16 computation."
                )
            self.transcribe = MagicMock()
            self.transcribe.return_value = (
                iter([SimpleNamespace(text="ok")]),
                SimpleNamespace(language="de", language_probability=0.9),
            )

    fake_module = types.ModuleType("faster_whisper")
    fake_module.WhisperModel = _DeviceAwareModel
    monkeypatch.setitem(sys.modules, "faster_whisper", fake_module)
    sys.modules.pop("vocix.stt.whisper_stt", None)
    return captured


def test_load_stt_falls_back_to_cpu_when_auto_gpu_fails(device_aware_whisper_stub, tmp_path, monkeypatch):
    import vocix.stt.whisper_stt as mod
    monkeypatch.setattr(mod, "cuda_available", lambda: True)
    monkeypatch.setattr(mod, "_download", lambda *_: None)

    cfg = _make_config(translate=False, tmp_path=tmp_path)
    cfg.whisper_acceleration = "auto"

    stt, fell_back = mod.load_stt(cfg)

    assert fell_back is True
    assert stt is not None
    # acceleration wird auf cpu festgeschrieben, damit App + State konsistent sind
    assert cfg.whisper_acceleration == "cpu"
    # zwei Versuche: zuerst cuda/float16 (scheitert), dann cpu/int8 (gelingt)
    inits = device_aware_whisper_stub["inits"]
    assert inits[0]["device"] == "cuda"
    assert inits[-1]["device"] == "cpu"
    assert inits[-1]["compute_type"] == "int8"


def test_load_stt_falls_back_to_cpu_when_gpu_forced_fails(device_aware_whisper_stub, tmp_path, monkeypatch):
    import vocix.stt.whisper_stt as mod
    monkeypatch.setattr(mod, "cuda_available", lambda: True)
    monkeypatch.setattr(mod, "_download", lambda *_: None)

    cfg = _make_config(translate=False, tmp_path=tmp_path)
    cfg.whisper_acceleration = "gpu"

    stt, fell_back = mod.load_stt(cfg)

    assert fell_back is True
    assert cfg.whisper_acceleration == "cpu"


def test_load_stt_no_fallback_when_cpu_succeeds(device_aware_whisper_stub, tmp_path, monkeypatch):
    import vocix.stt.whisper_stt as mod
    monkeypatch.setattr(mod, "cuda_available", lambda: False)

    cfg = _make_config(translate=False, tmp_path=tmp_path)
    cfg.whisper_acceleration = "cpu"

    stt, fell_back = mod.load_stt(cfg)

    assert fell_back is False
    assert cfg.whisper_acceleration == "cpu"
    assert len(device_aware_whisper_stub["inits"]) == 1


def test_load_stt_reraises_when_cpu_path_also_fails(tmp_path, monkeypatch):
    """Scheitert schon der CPU-Pfad, ist es der echte pre-AVX-Fall → Exception."""
    import importlib
    import sys as _sys

    class _AlwaysFailModel:
        def __init__(self, *args, **kwargs):
            raise RuntimeError("This CPU lacks AVX support")

    fake_module = types.ModuleType("faster_whisper")
    fake_module.WhisperModel = _AlwaysFailModel
    monkeypatch.setitem(_sys.modules, "faster_whisper", fake_module)
    _sys.modules.pop("vocix.stt.whisper_stt", None)
    import vocix.stt.whisper_stt as mod
    monkeypatch.setattr(mod, "cuda_available", lambda: False)
    monkeypatch.setattr(mod, "_download", lambda *_: None)

    cfg = _make_config(translate=False, tmp_path=tmp_path)
    cfg.whisper_acceleration = "cpu"

    with pytest.raises(RuntimeError, match="AVX"):
        mod.load_stt(cfg)


@pytest.mark.skipif(sys.platform != "win32", reason="cuBLAS-DLL gibt es nur unter Windows")
@pytest.mark.parametrize("has_cublas", [True, False])
def test_cuda_is_only_available_with_cublas(monkeypatch, has_cublas):
    """Der Grafiktreiber allein genügt nicht: Das Modell lädt, aber jedes Diktat scheitert."""
    import ctypes

    import ctranslate2
    sys.modules.pop("vocix.stt.whisper_stt", None)
    import vocix.stt.whisper_stt as mod

    def load_library(name, *_a, **_kw):
        if "cublas" in name and not has_cublas:
            raise FileNotFoundError(f"Could not find module '{name}'")
        return MagicMock()

    monkeypatch.setattr(ctranslate2, "get_cuda_device_count", lambda: 1)
    monkeypatch.setattr(ctypes, "CDLL", load_library)

    assert mod.cuda_available() is has_cublas


@pytest.mark.skipif(sys.platform != "win32", reason="cuBLAS-DLL gibt es nur unter Windows")
def test_cublas_from_the_pip_package_is_used(monkeypatch, tmp_path):
    """`nvidia-cublas-cu12` legt die DLL in site-packages ab, wo CTranslate2 nicht
    sucht. Einmal geladen, findet CTranslate2 sie über den Namen."""
    import ctypes

    import ctranslate2
    sys.modules.pop("vocix.stt.whisper_stt", None)
    import vocix.stt.whisper_stt as mod

    dll = tmp_path / "nvidia" / "cublas" / "bin" / "cublas64_12.dll"
    dll.parent.mkdir(parents=True)
    dll.touch()
    monkeypatch.syspath_prepend(str(tmp_path))
    loaded = []

    def load_library(name, *_a, **_kw):
        if not Path(name).is_file():
            raise FileNotFoundError(f"Could not find module '{name}'")
        loaded.append(Path(name))

    monkeypatch.setattr(ctranslate2, "get_cuda_device_count", lambda: 1)
    monkeypatch.setattr(ctypes, "CDLL", load_library)

    assert mod.cuda_available() is True
    assert loaded == [dll]


@pytest.fixture
def gpu_fails_while_transcribing(monkeypatch):
    """Das Modell lädt auf der GPU, erst das Rechnen scheitert, und zwar ab der
    Transkription Nummer `works` + 1.

    Wie bei faster-whisper kommt der Fehler beim Durchlaufen der Segmente.
    """
    state = SimpleNamespace(devices=[], works=0)

    class _Model:
        def __init__(self, *_args, device, **_kwargs):
            self.device = device
            state.devices.append(device)

        def transcribe(self, _audio, **_kwargs):
            return self._segments(), SimpleNamespace(language="de", language_probability=0.9)

        def _segments(self):
            if self.device == "cuda":
                state.works -= 1
                if state.works < 0:
                    raise RuntimeError("CUDA failed with error out of memory")
            yield SimpleNamespace(text="Guten Morgen")

    fake_module = types.ModuleType("faster_whisper")
    fake_module.WhisperModel = _Model
    monkeypatch.setitem(sys.modules, "faster_whisper", fake_module)
    sys.modules.pop("vocix.stt.whisper_stt", None)
    return state


def test_forced_gpu_without_cuda_falls_back_while_loading(gpu_fails_while_transcribing, tmp_path, monkeypatch):
    import vocix.stt.whisper_stt as mod
    monkeypatch.setattr(mod, "cuda_available", lambda: False)
    cfg = _make_config(translate=False, tmp_path=tmp_path)
    cfg.whisper_acceleration = "gpu"

    stt, fell_back = mod.load_stt(cfg)

    assert (stt.device, fell_back) == ("cpu", True)


def test_gpu_that_cannot_compute_is_noticed_while_loading(gpu_fails_while_transcribing, tmp_path, monkeypatch):
    """Nicht erst beim ersten Diktat."""
    import vocix.stt.whisper_stt as mod
    monkeypatch.setattr(mod, "cuda_available", lambda: True)
    stt, fell_back = mod.load_stt(_make_config(translate=False, tmp_path=tmp_path))
    assert (stt.device, fell_back) == ("cpu", True)


def test_dictation_is_repeated_on_cpu_when_gpu_fails(gpu_fails_while_transcribing, tmp_path, monkeypatch):
    import vocix.stt.whisper_stt as mod
    gpu_fails_while_transcribing.works = 1  # die Probe beim Laden
    monkeypatch.setattr(mod, "cuda_available", lambda: True)
    stt = mod.WhisperSTT(_make_config(translate=False, tmp_path=tmp_path))

    assert stt.transcribe(np.zeros(16000, dtype=np.float32)) == "Guten Morgen"
    assert stt.device == "cpu"
    stt.transcribe(np.zeros(16000, dtype=np.float32))
    assert gpu_fails_while_transcribing.devices == ["cuda", "cpu"]  # kein neuer Versuch je Diktat


def test_error_on_cpu_is_not_repeated(whisper_stub, tmp_path):
    from vocix.stt.whisper_stt import WhisperSTT
    cfg = _make_config(translate=False, tmp_path=tmp_path)
    cfg.whisper_acceleration = "cpu"
    stt = WhisperSTT(cfg)
    model = whisper_stub["model"]
    model.transcribe.side_effect = RuntimeError("kaputt")

    with pytest.raises(RuntimeError, match="kaputt"):
        stt.transcribe(np.zeros(16000, dtype=np.float32))
    model.transcribe.assert_called_once()
