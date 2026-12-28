"""Pure block synthesizer for AstraKeys' built-in audio preview."""


def synthesize_audio_block(voices, current_frame, frames, sample_rate, volume, np):
    """Render a stereo float32 block and return voices whose release tail ended.

    The NumPy module is injected so this helper remains importable on systems
    where the optional audio dependency is not installed.
    """
    if np is None:
        return None, []
    if frames <= 0:
        return np.zeros((0, 2), dtype=np.float32), []

    samples = np.arange(frames, dtype=np.float32)
    mix = np.zeros(frames, dtype=np.float32)
    remove_notes = []
    attack, decay, sustain = 0.004, 0.08, 0.65

    for note, voice in voices.items():
        age_frames = current_frame + samples - voice["start_frame"]
        age = np.maximum(0.0, age_frames) / sample_rate
        envelope = np.full(frames, sustain, dtype=np.float32)

        attack_mask = age < attack
        if np.any(attack_mask):
            envelope[attack_mask] = age[attack_mask] / attack

        decay_mask = (age >= attack) & (age < attack + decay)
        if np.any(decay_mask):
            envelope[decay_mask] = 1.0 - (1.0 - sustain) * (
                (age[decay_mask] - attack) / decay
            )

        release_frame = voice.get("release_frame")
        if release_frame is not None:
            release_age = (current_frame + samples - release_frame) / sample_rate
            release_mask = release_age >= 0.0
            if np.any(release_mask):
                release_ratio = np.clip(1.0 - release_age / 0.3, 0.0, 1.0)
                envelope *= np.where(
                    release_mask, release_ratio * release_ratio, 1.0
                )
            if release_age[-1] > 0.3:
                remove_notes.append(note)

        phase = 2.0 * np.pi * voice["freq"] * age_frames / sample_rate
        wave = (
            np.sin(phase)
            + 0.35 * np.sin(2.0 * phase)
            + 0.18 * np.sin(3.0 * phase)
            + 0.08 * np.sin(4.0 * phase)
        )
        mix += wave * (0.22 * voice["velocity"] * envelope)

    mix *= max(0.0, min(1.0, float(volume)))
    mix = np.tanh(mix * 0.8) * 0.9
    stereo = np.empty((frames, 2), dtype=np.float32)
    stereo[:, 0] = mix
    stereo[:, 1] = mix
    return stereo, remove_notes



def synthesize_audio_block_into(
    voices, current_frame, frames, sample_rate, volume, output_buffer
):
    """Render interleaved stereo float32 samples into a plain writable buffer.

    This allocation-free reference path is used when the optional Rust library
    is unavailable. It deliberately uses only the Python standard library, so
    the audio feature no longer requires NumPy at runtime.
    """
    import math

    frame_count = int(frames)
    frame_origin = int(current_frame)
    rate = float(sample_rate)
    if frame_count < 0 or frame_origin < 0:
        raise ValueError("frame positions cannot be negative")
    if not math.isfinite(rate) or rate <= 0.0:
        raise ValueError("sample_rate must be finite and positive")

    samples = memoryview(output_buffer)
    if samples.readonly or not samples.contiguous:
        raise TypeError("output_buffer must be a writable contiguous buffer")
    floats = samples.cast("f")
    if len(floats) != frame_count * 2:
        raise ValueError("output_buffer must contain exactly frames * 2 float32 samples")

    level = float(volume)
    if not math.isfinite(level):
        raise ValueError("volume must be finite")
    safe_volume = max(0.0, min(1.0, level))
    voices_to_remove = []
    voice_data = []

    for note, voice in voices.items():
        frequency = float(voice["freq"])
        velocity = float(voice["velocity"])
        start_frame = int(voice["start_frame"])
        release_frame = voice.get("release_frame")
        release_frame = None if release_frame is None else int(release_frame)
        if not math.isfinite(frequency) or frequency < 0.0:
            raise ValueError("voice frequency must be finite and non-negative")
        if not math.isfinite(velocity):
            raise ValueError("voice velocity must be finite")
        voice_data.append((frequency, velocity, start_frame, release_frame))
        if (
            frame_count
            and release_frame is not None
            and (frame_origin + frame_count - 1 - release_frame) / rate > 0.3
        ):
            voices_to_remove.append(note)

    for frame_offset in range(frame_count):
        absolute_frame = frame_origin + frame_offset
        mix = 0.0
        for frequency, velocity, start_frame, release_frame in voice_data:
            age_frames = absolute_frame - start_frame
            age_seconds = max(0, age_frames) / rate

            if age_seconds < 0.004:
                envelope = age_seconds / 0.004
            elif age_seconds < 0.084:
                envelope = 1.0 - 0.35 * ((age_seconds - 0.004) / 0.08)
            else:
                envelope = 0.65

            if release_frame is not None:
                release_age = (absolute_frame - release_frame) / rate
                if release_age >= 0.0:
                    release_ratio = max(0.0, min(1.0, 1.0 - release_age / 0.3))
                    envelope *= release_ratio * release_ratio

            phase = (2.0 * math.pi * frequency * age_frames) / rate
            wave = (
                math.sin(phase)
                + 0.35 * math.sin(2.0 * phase)
                + 0.18 * math.sin(3.0 * phase)
                + 0.08 * math.sin(4.0 * phase)
            )
            mix += wave * (0.22 * velocity * envelope)

        sample = math.tanh(mix * safe_volume * 0.8) * 0.9
        floats[frame_offset * 2] = sample
        floats[frame_offset * 2 + 1] = sample

    return voices_to_remove
