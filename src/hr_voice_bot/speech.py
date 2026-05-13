from __future__ import annotations

import os
import shutil
from pathlib import Path


class WhisperTranscriber:
    def __init__(self, model_name: str = "small", language: str = "ur") -> None:
        self.model_name = model_name
        self.language = language
        self._model = None

    def _load_model(self):
        if self._model is None:
            try:
                import whisper
            except ImportError as exc:
                raise RuntimeError("Install openai-whisper to enable local speech recognition.") from exc
            self._model = whisper.load_model(self.model_name)
        return self._model

    def _ensure_ffmpeg(self) -> None:
        try:
            import imageio_ffmpeg
        except ImportError:
            return
        ffmpeg_path = Path(imageio_ffmpeg.get_ffmpeg_exe())
        if ffmpeg_path.exists():
            local_bin = Path(__file__).resolve().parents[2] / "data" / "tools"
            local_bin.mkdir(parents=True, exist_ok=True)
            local_ffmpeg = local_bin / "ffmpeg.exe"
            if not local_ffmpeg.exists():
                shutil.copy2(ffmpeg_path, local_ffmpeg)
            os.environ["PATH"] = str(local_bin) + os.pathsep + os.environ.get("PATH", "")

    def transcribe(self, audio_path: Path) -> str:
        if not audio_path.exists():
            raise FileNotFoundError(audio_path)
        if audio_path.suffix.lower() == ".bin":
            raise RuntimeError(
                "WhatsApp media was captured as encrypted/binary data, not playable audio. "
                "Please use the Download fallback or official WhatsApp API for reliable voice processing."
            )
        self._ensure_ffmpeg()
        model = self._load_model()
        result = model.transcribe(
            str(audio_path),
            language=self.language,
            fp16=False,
            initial_prompt=(
                "HR registrations, salary updates, supervisor updates, and reports. "
                "Examples: Sara ki salary 5000 hai. Bilal ka supervisor Usman hai. "
                "Names like Bilal, Ali, Sara, Ahmed, Ilyas, Usama. "
                "Fields include Data Science, Computer Science, Web Development, Graphic Design, Cyber Security. "
                "Queries may ask kitne students hain. Preserve numbers exactly."
            ),
        )
        return str(result.get("text", "")).strip()
