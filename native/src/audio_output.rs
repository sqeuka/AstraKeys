//! Cross-platform real-time audio preview using CPAL and the existing Rust synth.
//!
//! The CPAL callback uses a bounded lock-free command queue and preallocated
//! voice/sample buffers. It does not allocate, lock a mutex, or wait on the
//! playback thread while rendering a device buffer.

use std::hint::spin_loop;
use std::sync::{
    atomic::{AtomicBool, AtomicU64, Ordering},
    Arc,
};
use std::thread;
use std::time::Duration;

use astrakeys_playback::{astrakeys_synthesize_audio_block, AudioVoice};
use cpal::traits::{DeviceTrait, HostTrait, StreamTrait};
use cpal::{SampleFormat, SizedSample, Stream, StreamConfig};
use crossbeam_queue::ArrayQueue;

use crate::notation::{key_to_midi, TimedAction};
use crate::playback::ScheduledPlaybackEvent;

const MAX_VOICES: usize = 128;
const MAX_AUDIO_FRAMES: usize = 8192;
const COMMAND_QUEUE_CAPACITY: usize = 2048;
const NO_RELEASE_FRAME: u64 = u64::MAX;
const DEFAULT_VOLUME: f32 = 0.72;

const LOW_CTRL_KEYS: &str = "1234567890qwert";
const HIGH_CTRL_KEYS: &str = "yuiopasdfghj";

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct AudioOutputError(pub String);

impl std::fmt::Display for AudioOutputError {
    fn fmt(&self, formatter: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        formatter.write_str(&self.0)
    }
}

impl std::error::Error for AudioOutputError {}

#[derive(Debug, Clone, Copy)]
enum AudioCommand {
    Press {
        note_id: u64,
        frequency_hz: f64,
    },
    Release {
        note_id: u64,
    },
    ReleaseAll,
}

trait OutputSample: Sized + Copy {
    fn silence() -> Self;
    fn from_f32(value: f32) -> Self;
}

impl OutputSample for f32 {
    fn silence() -> Self {
        0.0
    }

    fn from_f32(value: f32) -> Self {
        value
    }
}

impl OutputSample for i16 {
    fn silence() -> Self {
        0
    }

    fn from_f32(value: f32) -> Self {
        (value.clamp(-1.0, 1.0) * f32::from(i16::MAX)) as i16
    }
}

impl OutputSample for u16 {
    fn silence() -> Self {
        u16::MAX / 2
    }

    fn from_f32(value: f32) -> Self {
        (((value.clamp(-1.0, 1.0) * 0.5) + 0.5) * f32::from(u16::MAX)) as u16
    }
}

struct AudioCallbackState {
    commands: Arc<ArrayQueue<AudioCommand>>,
    frame_clock: Arc<AtomicU64>,
    callback_error: Arc<AtomicBool>,
    sample_rate: f64,
    voices: Vec<AudioVoice>,
    finished_mask: Vec<u8>,
    stereo_buffer: Vec<f32>,
}

impl AudioCallbackState {
    fn new(
        commands: Arc<ArrayQueue<AudioCommand>>,
        frame_clock: Arc<AtomicU64>,
        callback_error: Arc<AtomicBool>,
        sample_rate: f64,
    ) -> Self {
        Self {
            commands,
            frame_clock,
            callback_error,
            sample_rate,
            voices: Vec::with_capacity(MAX_VOICES),
            finished_mask: vec![0; MAX_VOICES],
            stereo_buffer: vec![0.0; MAX_AUDIO_FRAMES * 2],
        }
    }

    fn render<T: OutputSample>(&mut self, data: &mut [T], channels: usize) {
        data.fill(T::silence());
        if channels == 0 {
            self.callback_error.store(true, Ordering::Release);
            return;
        }

        let frames = data.len() / channels;
        if frames == 0 {
            return;
        }
        if frames > MAX_AUDIO_FRAMES {
            // Keep the frame clock monotonic even for an unexpectedly large
            // device callback. This block is silent rather than allocating.
            self.callback_error.store(true, Ordering::Release);
            self.frame_clock
                .fetch_add(frames as u64, Ordering::Release);
            return;
        }

        let current_frame = self.frame_clock.load(Ordering::Acquire);
        while let Some(command) = self.commands.pop() {
            match command {
                AudioCommand::Press {
                    note_id,
                    frequency_hz,
                } => {
                    // Retriggering the same physical note starts a fresh voice
                    // and gives the earlier voice its release envelope.
                    for voice in self
                        .voices
                        .iter_mut()
                        .filter(|voice| voice.note_id == note_id && voice.release_frame == NO_RELEASE_FRAME)
                    {
                        voice.release_frame = current_frame;
                    }

                    if self.voices.len() >= MAX_VOICES {
                        if let Some(index) = self
                            .voices
                            .iter()
                            .position(|voice| voice.release_frame != NO_RELEASE_FRAME)
                        {
                            self.voices.swap_remove(index);
                        } else {
                            self.callback_error.store(true, Ordering::Release);
                            continue;
                        }
                    }

                    self.voices.push(AudioVoice {
                        note_id,
                        frequency_hz,
                        start_frame: current_frame,
                        release_frame: NO_RELEASE_FRAME,
                        velocity: 0.82,
                    });
                }
                AudioCommand::Release { note_id } => {
                    if let Some(voice) = self.voices.iter_mut().rfind(|voice| {
                        voice.note_id == note_id && voice.release_frame == NO_RELEASE_FRAME
                    }) {
                        voice.release_frame = current_frame;
                    }
                }
                AudioCommand::ReleaseAll => {
                    for voice in &mut self.voices {
                        if voice.release_frame == NO_RELEASE_FRAME {
                            voice.release_frame = current_frame;
                        }
                    }
                }
            }
        }

        let sample_count = frames * 2;
        let output = &mut self.stereo_buffer[..sample_count];
        output.fill(0.0);

        if !self.voices.is_empty() {
            let voice_count = self.voices.len();
            let rendered = unsafe {
                astrakeys_synthesize_audio_block(
                    self.voices.as_ptr(),
                    voice_count,
                    current_frame,
                    frames,
                    self.sample_rate,
                    DEFAULT_VOLUME,
                    output.as_mut_ptr(),
                    output.len(),
                    self.finished_mask.as_mut_ptr(),
                    self.finished_mask.len(),
                )
            };

            if rendered < 0 {
                self.callback_error.store(true, Ordering::Release);
                output.fill(0.0);
            } else {
                let mut index = 0usize;
                self.voices.retain(|_| {
                    let keep = self.finished_mask[index] == 0;
                    index += 1;
                    keep
                });
            }
        }

        for frame in 0..frames {
            let left = self.stereo_buffer[frame * 2];
            let right = self.stereo_buffer[frame * 2 + 1];
            let offset = frame * channels;

            if channels == 1 {
                data[offset] = T::from_f32((left + right) * 0.5);
            } else {
                data[offset] = T::from_f32(left);
                data[offset + 1] = T::from_f32(right);
                for channel in 2..channels {
                    data[offset + channel] = T::silence();
                }
            }
        }

        self.frame_clock
            .fetch_add(frames as u64, Ordering::Release);
    }
}

fn build_audio_stream<T>(
    device: &cpal::Device,
    config: StreamConfig,
    mut callback_state: AudioCallbackState,
    callback_error: Arc<AtomicBool>,
) -> Result<Stream, AudioOutputError>
where
    T: SizedSample + OutputSample + Send + 'static,
{
    let channels = usize::from(config.channels);
    device
        .build_output_stream::<T, _, _>(
            config,
            move |data: &mut [T], _| callback_state.render(data, channels),
            move |_error| callback_error.store(true, Ordering::Release),
            None,
        )
        .map_err(|error| AudioOutputError(format!("Could not open the audio output stream: {error}")))
}

pub struct NativeAudioOutput {
    commands: Arc<ArrayQueue<AudioCommand>>,
    frame_clock: Arc<AtomicU64>,
    callback_error: Arc<AtomicBool>,
    sample_rate: u32,
    _stream: Stream,
}

impl NativeAudioOutput {
    pub fn connect() -> Result<Self, AudioOutputError> {
        let host = cpal::default_host();
        let device = host
            .default_output_device()
            .ok_or_else(|| AudioOutputError("No default audio output device is available.".to_owned()))?;
        let supported = device
            .default_output_config()
            .map_err(|error| AudioOutputError(format!("Could not inspect the default audio device: {error}")))?;
        let config: StreamConfig = supported.clone().into();
        let sample_format = supported.sample_format();
        let sample_rate = config.sample_rate;
        if sample_rate == 0 || config.channels == 0 {
            return Err(AudioOutputError("The default audio device returned an invalid format.".to_owned()));
        }

        let commands = Arc::new(ArrayQueue::new(COMMAND_QUEUE_CAPACITY));
        let frame_clock = Arc::new(AtomicU64::new(0));
        let callback_error = Arc::new(AtomicBool::new(false));
        let callback_state = AudioCallbackState::new(
            commands.clone(),
            frame_clock.clone(),
            callback_error.clone(),
            f64::from(sample_rate),
        );

        let stream = match sample_format {
            SampleFormat::F32 => {
                build_audio_stream::<f32>(&device, config, callback_state, callback_error.clone())?
            }
            SampleFormat::I16 => {
                build_audio_stream::<i16>(&device, config, callback_state, callback_error.clone())?
            }
            SampleFormat::U16 => {
                build_audio_stream::<u16>(&device, config, callback_state, callback_error.clone())?
            }
            other => {
                return Err(AudioOutputError(format!(
                    "The default audio device uses an unsupported sample format: {other:?}."
                )));
            }
        };
        stream
            .play()
            .map_err(|error| AudioOutputError(format!("Could not start the audio output stream: {error}")))?;

        Ok(Self {
            commands,
            frame_clock,
            callback_error,
            sample_rate,
            _stream: stream,
        })
    }

    pub fn sample_rate(&self) -> u32 {
        self.sample_rate
    }

    pub fn current_frame(&self) -> u64 {
        self.frame_clock.load(Ordering::Acquire)
    }

    pub fn press_key(&self, key: char, ctrl: bool) -> Result<(), AudioOutputError> {
        let pitch = midi_pitch_for_key(key, ctrl)
            .ok_or_else(|| AudioOutputError(format!("No audio pitch mapping exists for {key:?}.")))?;
        let semitones = f64::from(pitch) - 69.0;
        let frequency_hz = 440.0 * 2.0_f64.powf(semitones / 12.0);
        self.commands
            .push(AudioCommand::Press {
                note_id: u64::from(pitch),
                frequency_hz,
            })
            .map_err(|_| AudioOutputError("Audio command queue is full.".to_owned()))
    }

    pub fn release_key(&self, key: char, ctrl: bool) -> Result<(), AudioOutputError> {
        let pitch = midi_pitch_for_key(key, ctrl)
            .ok_or_else(|| AudioOutputError(format!("No audio pitch mapping exists for {key:?}.")))?;
        self.commands
            .push(AudioCommand::Release {
                note_id: u64::from(pitch),
            })
            .map_err(|_| AudioOutputError("Audio command queue is full.".to_owned()))
    }

    /// Enqueue an emergency note-off for every active voice, even when the
    /// queue is full. Older pending commands are discarded to make room.
    pub fn release_all(&self) {
        let mut command = AudioCommand::ReleaseAll;
        loop {
            match self.commands.push(command) {
                Ok(()) => return,
                Err(returned) => {
                    command = returned;
                    let _ = self.commands.pop();
                }
            }
        }
    }

    pub fn wait_until_frame<C>(
        &self,
        target_frame: u64,
        should_cancel: &C,
    ) -> Result<bool, AudioOutputError>
    where
        C: Fn() -> bool,
    {
        loop {
            if should_cancel() {
                return Ok(false);
            }
            if self.callback_error.load(Ordering::Acquire) {
                return Err(AudioOutputError(
                    "The audio device reported an output or rendering error.".to_owned(),
                ));
            }

            let current = self.current_frame();
            if current >= target_frame {
                return Ok(true);
            }

            let remaining_frames = target_frame - current;
            let remaining_seconds = remaining_frames as f64 / f64::from(self.sample_rate);
            if remaining_seconds > 0.0005 {
                thread::sleep(Duration::from_secs_f64(remaining_seconds.min(0.004)));
            } else {
                spin_loop();
            }
        }
    }
}

fn midi_pitch_for_key(key: char, ctrl: bool) -> Option<u8> {
    const LOW_CTRL_KEYS: &str = "1234567890qwert";
    const HIGH_CTRL_KEYS: &str = "yuiopasdfghj";

    if ctrl {
        if let Some(index) = LOW_CTRL_KEYS.chars().position(|candidate| candidate == key) {
            return Some(21 + index as u8);
        }
        if let Some(index) = HIGH_CTRL_KEYS.chars().position(|candidate| candidate == key) {
            return Some(97 + index as u8);
        }
        return None;
    }

    key_to_midi(key).and_then(|pitch| u8::try_from(pitch).ok())
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum AudioPlaybackResult {
    Completed,
    Cancelled,
}

/// Play a no-pedal schedule through the built-in synth on the default output
/// device. Audio time comes from the device frame clock, not a coarse wall timer.
pub fn run_audio_schedule<C>(
    schedule: &[ScheduledPlaybackEvent],
    output: &NativeAudioOutput,
    should_cancel: C,
) -> Result<AudioPlaybackResult, AudioOutputError>
where
    C: Fn() -> bool,
{
    let origin_frame = output.current_frame();

    for event in schedule {
        if !event.deadline_seconds.is_finite() || event.deadline_seconds < 0.0 {
            output.release_all();
            return Err(AudioOutputError("Playback event has an invalid audio deadline.".to_owned()));
        }

        let offset_frames = (event.deadline_seconds * f64::from(output.sample_rate())).round();
        if !offset_frames.is_finite() || offset_frames > u64::MAX as f64 {
            output.release_all();
            return Err(AudioOutputError("Playback event exceeds the supported audio timeline.".to_owned()));
        }
        let deadline = origin_frame.saturating_add(offset_frames as u64);
        match output.wait_until_frame(deadline, &should_cancel) {
            Ok(true) => {}
            Ok(false) => {
                output.release_all();
                let fade_deadline = output.current_frame().saturating_add(
                    (f64::from(output.sample_rate()) * 0.32) as u64,
                );
                let _ = output.wait_until_frame(fade_deadline, &|| false);
                return Ok(AudioPlaybackResult::Cancelled);
            }
            Err(error) => {
                output.release_all();
                return Err(error);
            }
        }

        for key in event.key.chars() {
            let result = match event.action {
                TimedAction::Press => output.press_key(key, event.ctrl),
                TimedAction::Release => output.release_key(key, event.ctrl),
            };
            if let Err(error) = result {
                output.release_all();
                return Err(error);
            }
        }
    }

    output.release_all();
    let fade_deadline = output.current_frame().saturating_add(
        (f64::from(output.sample_rate()) * 0.32) as u64,
    );
    let _ = output.wait_until_frame(fade_deadline, &|| false);
    Ok(AudioPlaybackResult::Completed)
}

#[cfg(test)]
mod tests {
    use super::midi_pitch_for_key;

    #[test]
    fn maps_standard_and_extended_ctrl_keys_to_original_pitches() {
        assert_eq!(midi_pitch_for_key('q', false), Some(53));
        assert_eq!(midi_pitch_for_key('Q', false), Some(54));
        assert_eq!(midi_pitch_for_key('1', true), Some(21));
        assert_eq!(midi_pitch_for_key('y', true), Some(97));
        assert_eq!(midi_pitch_for_key('q', true), Some(31));
        assert_eq!(midi_pitch_for_key('?', true), None);
    }
}
