import ctypes
import errno
import importlib.util
import logging
import os
import sys
import threading
from dataclasses import replace
from functools import lru_cache
from pathlib import Path
from typing import Callable

import numpy as np

# Liest huggingface_hub beim Import. Über Xet käme nur etwa alle 65 MB eine
# Fortschrittsmeldung, auf langsamen Leitungen also minutenlang keine.
os.environ.setdefault("HF_HUB_DISABLE_XET", "1")

from faster_whisper import WhisperModel  # noqa: E402

from vocix.config import DEFAULT_MODEL_DIR, Config  # noqa: E402
from vocix.stt.base import STTEngine  # noqa: E402

logger = logging.getLogger(__name__)

# Nach Größe und damit nach Erkennungsqualität aufsteigend
_MODELS_BY_SIZE = ("tiny", "base", "small", "medium", "large-v3-turbo", "large-v3")

_PF_AVX_INSTRUCTIONS_AVAILABLE = 39  # Win32 IsProcessorFeaturePresent

_CUBLAS_DLL = "cublas64_12.dll"  # dieser Name steht fest in der ctranslate2.dll


ProgressCallback = Callable[[int, int], None]
"""(geladene Bytes, Bytes insgesamt), aus mehreren Threads aufgerufen. Meldet
zuerst (0, 0): Ein Download beginnt, seine Größe ist noch unbekannt."""

# Vorher kennt huggingface_hub erst die Größe der kleinen Begleitdateien
_MIN_PROGRESS_BYTES = 10_000_000


class ModelDirError(OSError):
    """Der Modellordner fehlt und lässt sich nicht anlegen."""


def cpu_supports_avx() -> bool:
    if sys.platform != "win32":
        return True
    return bool(ctypes.windll.kernel32.IsProcessorFeaturePresent(_PF_AVX_INSTRUCTIONS_AVAILABLE))


def load_failure_reason(error: BaseException) -> str:
    """Ursache eines Ladefehlers: "cpu", "download", "model_dir" oder "unknown"."""
    if not cpu_supports_avx():
        return "cpu"
    chain = []
    current: BaseException | None = error
    while current is not None and current not in chain:
        chain.append(current)
        current = current.__cause__ or current.__context__

    # Volle Platte zuerst: Nach einem Verbindungsabriss steht auch der in der Kette.
    if any(isinstance(e, OSError) and e.errno in (errno.ENOSPC, errno.EROFS) for e in chain):
        return "model_dir"
    # Netzwerk vor Schreibrechten: Eine Firewall meldet sich als PermissionError.
    if any(isinstance(e, (ConnectionError, TimeoutError))
           or type(e).__module__.split(".")[0] in ("httpx", "httpcore", "requests", "urllib3")
           for e in chain):
        return "download"
    if any(isinstance(e, (ModelDirError, PermissionError)) for e in chain):
        return "model_dir"
    # Nicht im Cache gefunden oder nach einem Abbruch unvollständig
    if any(type(e).__module__.startswith("huggingface_hub") or "model.bin" in str(e) for e in chain):
        return "download"
    return "unknown"


@lru_cache(maxsize=1)
def cuda_available() -> bool:
    """Prüft, ob CTranslate2 ein CUDA-Gerät sieht und damit auch rechnen kann.

    Das Gerät meldet schon der Grafiktreiber. cuBLAS gehört dagegen zum
    CUDA-Toolkit, und CTranslate2 lädt es erst beim Transkribieren: Ohne diese
    Prüfung lüde das Modell fehlerfrei, und danach scheiterte jedes Diktat.

    Bei jeder Exception wird CPU genutzt. Wird aus dem Tray-Thread und beim
    Modellladen aufgerufen. Ergebnis ist pro Prozess gecacht — der
    ctranslate2-Import passiert nur beim ersten Aufruf.
    """
    try:
        import ctranslate2
        if ctranslate2.get_cuda_device_count() == 0:
            return False
    except Exception as e:
        logger.debug("CUDA check failed: %s", e)
        return False
    if sys.platform != "win32":
        return True
    if _load_cublas():
        return True
    logger.info("NVIDIA GPU found, but %s is missing — using CPU", _CUBLAS_DLL)
    return False


def _load_cublas() -> bool:
    """Lädt cuBLAS aus dem CUDA-Toolkit oder dem Paket `nvidia-cublas-cu12`.

    Im Paketordner sucht CTranslate2 nicht. Ist die DLL aber schon im Prozess,
    bekommt es sie über den Namen.
    """
    try:
        ctypes.CDLL(_CUBLAS_DLL, winmode=0)  # dieselbe Suche wie in CTranslate2, also auch im PATH
        return True
    except OSError:
        pass
    package = importlib.util.find_spec("nvidia")
    for folder in (package and package.submodule_search_locations) or ():
        try:
            ctypes.CDLL(str(Path(folder) / "cublas" / "bin" / _CUBLAS_DLL))
            return True
        except OSError as e:
            logger.debug("cuBLAS not usable in %s: %s", folder, e)
    return False


def _resolve_device(acceleration: str) -> tuple[str, str]:
    """Wählt (device, compute_type) aus dem Acceleration-Setting.

    auto → CUDA wenn verfügbar, sonst CPU
    gpu  → CUDA erzwingen (Modellladen schlägt fehl, falls nicht da)
    cpu  → CPU erzwingen
    """
    accel = (acceleration or "auto").lower()
    if accel == "cpu":
        return "cpu", "int8"
    if accel == "gpu":
        return "cuda", "float16"
    if cuda_available():
        return "cuda", "float16"
    return "cpu", "int8"


def _download(name: str, folder: str, on_progress: ProgressCallback | None) -> None:
    """Lädt ein Modell in den Cache-Ordner, aus dem WhisperModel es liest.

    Wie faster_whisper.download_model, das aber keinen Fortschritt meldet. Ein
    abgebrochener Download wird fortgesetzt."""
    import huggingface_hub
    from faster_whisper.utils import _MODELS
    from tqdm import tqdm

    lock = threading.Lock()

    class Progress(tqdm):
        def __init__(self, *args, **kwargs):
            self._counts_bytes = kwargs.get("unit") == "B"  # der andere Balken zählt Dateien
            super().__init__(*args, **{**kwargs, "disable": True})  # keine Ausgabe auf der Konsole

        def update(self, n=1):
            if not self._counts_bytes:
                return
            with lock:
                self.n += n or 0
                done, total = self.n, self.total or 0
            if on_progress is not None and total >= _MIN_PROGRESS_BYTES:
                on_progress(done, total)

    huggingface_hub.snapshot_download(
        _MODELS.get(name, name), cache_dir=folder, tqdm_class=Progress,
        allow_patterns=["config.json", "preprocessor_config.json", "model.bin", "tokenizer.json", "vocabulary.*"])


def load_stt(config: Config, *, local_only: bool = False,
             on_progress: ProgressCallback | None = None) -> tuple["WhisperSTT", bool]:
    """Lädt WhisperSTT und fällt bei Fehler auf dem GPU-Pfad einmalig auf CPU zurück.

    Die Entscheidung fällt am effektiv aufgelösten Device, nicht am
    acceleration-String — so deckt ein Fallback sowohl ``"gpu"`` (erzwungen)
    als auch ``"auto"`` (CUDA gesehen, aber float16-untauglich) ab. Beim
    Fallback wird ``config.whisper_acceleration`` auf ``"cpu"`` festgeschrieben,
    damit App-Zustand und State-Persistenz konsistent bleiben.

    Returns ``(stt, fell_back_to_cpu)``. Die ursprüngliche Exception wird
    weitergereicht, wenn der CPU-Pfad scheitert oder das Modell gar nicht erst
    auf die Platte kam — daran ändert ein anderes Gerät nichts. Die Ursache
    nennt `load_failure_reason`.
    """
    device, _ = _resolve_device(config.whisper_acceleration)
    try:
        return WhisperSTT(config, local_only=local_only, on_progress=on_progress), False
    except Exception as e:
        if device == "cpu" or load_failure_reason(e) in ("download", "model_dir"):
            raise
        logger.warning(
            "STT load on device=%s failed — falling back to CPU/int8",
            device, exc_info=True,
        )
        config.whisper_acceleration = "cpu"
        return WhisperSTT(config, local_only=local_only, on_progress=on_progress), True


def load_any_local_stt(config: Config) -> "WhisperSTT | None":
    """Lädt ersatzweise ein Modell, das schon auf der Platte liegt.

    Bevorzugt das nächstkleinere unter dem gewünschten, sonst das nächstgrößere.
    Sucht auch im Standardordner, falls der eingestellte nicht erreichbar ist.
    Bei Erfolg steht das geladene Modell in `config`, sonst kommt None zurück.
    """
    wanted = config.whisper_model
    position = _MODELS_BY_SIZE.index(wanted) if wanted in _MODELS_BY_SIZE else len(_MODELS_BY_SIZE)
    names = (wanted, *reversed(_MODELS_BY_SIZE[:position]), *_MODELS_BY_SIZE[position + 1:])
    for folder in dict.fromkeys((config.whisper_model_dir, str(DEFAULT_MODEL_DIR))):
        for name in names:
            candidate = replace(config, whisper_model=name, whisper_model_dir=folder)
            try:
                stt, _ = load_stt(candidate, local_only=True)
            except Exception as e:
                logger.debug("No usable local model '%s' in %s: %s", name, folder, e)
                continue
            config.whisper_model = name
            config.whisper_model_dir = folder
            config.whisper_acceleration = candidate.whisper_acceleration
            stt._config = config
            return stt
    return None


class WhisperSTT(STTEngine):
    """Speech-to-Text mit faster-whisper (CTranslate2)."""

    def __init__(self, config: Config, *, local_only: bool = False,
                 on_progress: ProgressCallback | None = None):
        self._config = config
        model_dir = Path(config.whisper_model_dir)
        try:
            model_dir.mkdir(parents=True, exist_ok=True)
        except OSError as e:
            raise ModelDirError(f"Model directory not usable: {e}") from e

        device, compute_type = _resolve_device(config.whisper_acceleration)
        if device == "cuda" and not cuda_available():
            raise RuntimeError("No usable NVIDIA GPU: device or cuBLAS missing")
        self._model_name = config.whisper_model
        self._model_dir = str(model_dir)
        self._load(device, compute_type, local_only=local_only, on_progress=on_progress)

    def _load(self, device: str, compute_type: str, *, local_only: bool,
              on_progress: ProgressCallback | None = None) -> None:
        logger.info(
            "Loading Whisper model '%s' (device=%s, compute=%s, dir=%s)...",
            self._model_name, device, compute_type, self._model_dir,
        )
        # CTranslate2 wirft hier bei pre-AVX-CPUs (RuntimeError/OSError) sowie
        # bei einer GPU ohne float16. Caller entscheidet, ob das fatal ist
        # (Startup → Ausweichmodell oder Dialog) oder nur ein Toast (Laufzeit-Wechsel).
        #
        # Erst offline laden — spart bei jedem Start einen HEAD-Request gegen
        # HuggingFace. Nur ein fehlendes oder unvollständiges Modell wird
        # heruntergeladen. Letzteres meldet sich als RuntimeError von
        # CTranslate2 („Unable to open file …“).
        options = {
            "device": device, "compute_type": compute_type, "download_root": self._model_dir,
            "local_files_only": True,
        }
        model = None
        try:
            model = WhisperModel(self._model_name, **options)
            logger.info("Whisper model loaded offline from cache")
        except Exception as e:
            if local_only:
                raise
            logger.info("Model not in cache (%s) — downloading from HuggingFace", e)
        # Außerhalb des except-Blocks, sonst hinge der Fehler von oben als
        # Ursache an einem neuen und load_failure_reason läge falsch.
        if model is None:
            if not cpu_supports_avx():
                # Erst nach dem Download zu scheitern wäre ärgerlich
                raise RuntimeError("CPU without AVX")
            if on_progress is not None:
                on_progress(0, 0)
            _download(self._model_name, self._model_dir, on_progress)
            model = WhisperModel(self._model_name, **options)
        if device == "cuda":
            # CUDA-Bibliotheken lädt CTranslate2 erst beim Rechnen. Ein Fehler soll
            # hier auffallen, nicht beim ersten Diktat. Wärmt die GPU zugleich vor.
            segments, _ = model.transcribe(np.zeros(16000, dtype=np.float32), language="en", beam_size=1)
            list(segments)
        self._model = model
        self._device = device
        self._compute_type = compute_type
        logger.info("Whisper model loaded (device=%s)", device)

    @property
    def device(self) -> str:
        return self._device

    def transcribe(self, audio: np.ndarray) -> str:
        """Scheitert die GPU, etwa an vollem Grafikspeicher, wird dasselbe Diktat
        auf der CPU wiederholt. Dabei bleibt es bis zum nächsten Laden."""
        try:
            return self._transcribe(audio)
        except RuntimeError:
            if self._device == "cpu":
                raise
            logger.warning("Transcription on %s failed — repeating on CPU", self._device, exc_info=True)
        self._load("cpu", "int8", local_only=True)
        return self._transcribe(audio)

    def _transcribe(self, audio: np.ndarray) -> str:
        kwargs = {
            "language": self._config.whisper_language,
            "beam_size": 5,
            "vad_filter": True,
        }
        if self._config.translate_to_english:
            kwargs["task"] = "translate"
        segments, info = self._model.transcribe(audio, **kwargs)
        text = " ".join(segment.text.strip() for segment in segments)
        task = kwargs.get("task", "transcribe")
        logger.info("Transcription (task=%s, source=%s, %.0f%% confidence): %d chars",
                     task, info.language, info.language_probability * 100, len(text))
        # Diktierte Inhalte gehören nicht ins normale Log, es wird in Issues weitergegeben
        logger.debug("Transcription: %s", text)
        return text
