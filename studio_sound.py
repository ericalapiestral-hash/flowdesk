"""Offline Korean narration and an original, low-volume music bed."""
import math
import os
import random
import sys
import wave
from array import array
from functools import lru_cache
from pathlib import Path


@lru_cache(maxsize=1)
def narration_engine(directory):
    import sherpa_onnx

    root = Path(directory)
    model = sherpa_onnx.OfflineTtsSupertonicModelConfig(
        duration_predictor=str(root / "duration_predictor.int8.onnx"),
        text_encoder=str(root / "text_encoder.int8.onnx"),
        vector_estimator=str(root / "vector_estimator.int8.onnx"),
        vocoder=str(root / "vocoder.int8.onnx"),
        tts_json=str(root / "tts.json"),
        unicode_indexer=str(root / "unicode_indexer.bin"),
        voice_style=str(root / "voice.bin"),
    )
    config = sherpa_onnx.OfflineTtsConfig(
        model=sherpa_onnx.OfflineTtsModelConfig(supertonic=model, provider="cpu", num_threads=2),
        max_num_sentences=1,
    )
    if not config.validate():
        raise RuntimeError("한국어 음성 모델 파일을 확인하세요.")
    generation = sherpa_onnx.GenerationConfig()
    generation.sid = 0
    generation.speed = 1.05
    generation.num_steps = 8
    generation.extra = {"lang": "ko"}
    return sherpa_onnx.OfflineTts(config), generation


def spoken_samples(samples, rate):
    # Keep a short margin on both sides of the spoken phrase and discard model padding.
    threshold = 0.008
    start = next((i for i, sample in enumerate(samples) if abs(sample) > threshold), None)
    if start is None:
        raise RuntimeError("장면의 한국어 음성이 비어 있습니다.")
    end = next(i for i in range(len(samples) - 1, start - 1, -1) if abs(samples[i]) > threshold)
    return samples[max(0, start - rate // 10):end + rate // 7]


def voice_clips(scenes):
    directory = os.getenv("FLOWDESK_NARRATION_MODEL")
    if not directory:
        return None
    try:
        engine, generation = narration_engine(directory)
        clips = []
        rate = None
        for scene in scenes:
            audio = engine.generate(scene["text"], generation)
            samples = audio.samples
            if len(samples) < 1 or audio.sample_rate < 8000 or (rate and audio.sample_rate != rate):
                raise RuntimeError("장면의 한국어 음성을 만들지 못했습니다.")
            rate = audio.sample_rate
            samples = spoken_samples(samples, rate)
            peak = max(abs(sample) for sample in samples)
            if not math.isfinite(peak):
                raise RuntimeError("장면의 한국어 음성이 비어 있습니다.")
            gain = min(1.35, 0.83 / peak)
            clips.append(array("h", (int(sample * gain * 32767) for sample in samples)))
        return rate, clips
    except (ImportError, OSError, ValueError) as exc:
        raise RuntimeError("한국어 내레이션을 생성하지 못했습니다. 음성 모델을 확인하세요.") from exc


def pcm_bytes(samples):
    if sys.byteorder != "little":
        samples = array("h", samples)
        samples.byteswap()
    return samples.tobytes()


def voice_track(path, voiced, frames, fps):
    rate, clips = voiced
    with wave.open(str(path), "wb") as wav:
        wav.setparams((1, 2, rate, 0, "NONE", "not compressed"))
        end = 0
        elapsed = 0
        for clip, count in zip(clips, frames):
            elapsed += count
            next_end = round(elapsed * rate / fps)
            samples = next_end - end
            wav.writeframesraw(pcm_bytes(clip[:samples]))
            if len(clip) < samples:
                wav.writeframesraw(b"\x00\x00" * (samples - len(clip)))
            end = next_end


def music_bed(path, frames, fps, category):
    rate = 24000
    duration = sum(frames) / fps
    length = round(duration * rate)
    beat = {"meme": 0.448, "game": 0.502, "trend": 0.550}.get(category, 0.523)
    notes = (220.00, 261.63, 329.63, 392.00, 196.00, 246.94, 293.66, 349.23)
    noise = random.Random(413)
    sin, exp, tau = math.sin, math.exp, math.tau
    bed = array("h")
    for index in range(length):
        t = index / rate
        position = t / beat
        count = int(position)
        phase = t - count * beat
        sub = beat / 2
        offset = t % sub
        note = notes[int(position * 2) % len(notes)]
        bell = (sin(tau * note * offset) + 0.19 * sin(tau * note * 2 * offset))
        bell *= exp(-9.2 * offset) * min(1.0, offset * 170) * 0.067
        bass = sin(tau * (notes[(count // 4) % 2 * 4] / 2) * phase)
        bass *= exp(-5 * phase) * min(1.0, phase * 120) * 0.087
        drum = sin(tau * (60 * phase + 0.43 * (1 - exp(-34 * phase))))
        drum *= exp(-20 * phase) * min(1.0, phase * 230) * 0.105 if count % 2 == 0 else 0
        tick = noise.uniform(-1, 1) * exp(-80 * offset) * 0.038
        fade = min(1.0, t * 15, max(0.0, (duration - t) * 4))
        bed.append(int((bell + bass + drum + tick) * fade * 32767))
    with wave.open(str(path), "wb") as wav:
        wav.setparams((1, 2, rate, 0, "NONE", "not compressed"))
        wav.writeframes(pcm_bytes(bed))
