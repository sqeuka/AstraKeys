//! Dependency-free Standard MIDI File reader and writer for AstraKeys.

use core::slice;

const ERR_NULL: i64 = -20;
const ERR_HEADER: i64 = -21;
const ERR_TRACK: i64 = -22;
const ERR_TYPE2: i64 = -23;
const ERR_DIVISION: i64 = -24;
const ERR_CAPACITY: i64 = -25;
const ERR_WRITE_NOTE: i64 = -26;
const ERR_WRITE_TEMPO: i64 = -27;

#[repr(C)]
#[derive(Clone, Copy, Debug, Default, PartialEq)]
pub struct MidiFileEvent {
    pub time_seconds: f64,
    pub event_type: u8,
    pub channel: u8,
    pub data1: u8,
    pub data2: u8,
}

#[derive(Clone, Copy, Debug)]
enum RawKind {
    Tempo(u32),
    Channel { event_type: u8, channel: u8, data1: u8, data2: u8 },
}

#[derive(Clone, Copy, Debug)]
struct RawEvent {
    tick: u64,
    track: u16,
    order: u32,
    kind: RawKind,
}

#[derive(Debug)]
struct ParsedMidi {
    events: Vec<MidiFileEvent>,
    end_time: f64,
}

fn be_u16(bytes: &[u8], at: usize) -> Result<u16, i64> {
    let v = bytes.get(at..at + 2).ok_or(ERR_HEADER)?;
    Ok(u16::from_be_bytes([v[0], v[1]]))
}

fn be_u32(bytes: &[u8], at: usize) -> Result<u32, i64> {
    let v = bytes.get(at..at + 4).ok_or(ERR_HEADER)?;
    Ok(u32::from_be_bytes([v[0], v[1], v[2], v[3]]))
}

fn vlq(bytes: &[u8], cursor: &mut usize) -> Result<u32, i64> {
    let mut value = 0u32;
    for _ in 0..4 {
        let byte = *bytes.get(*cursor).ok_or(ERR_TRACK)?;
        *cursor += 1;
        value = (value << 7) | u32::from(byte & 0x7f);
        if byte & 0x80 == 0 {
            return Ok(value);
        }
    }
    Err(ERR_TRACK)
}

fn byte(bytes: &[u8], cursor: &mut usize) -> Result<u8, i64> {
    let value = *bytes.get(*cursor).ok_or(ERR_TRACK)?;
    *cursor += 1;
    Ok(value)
}

fn parse_track(data: &[u8], track: u16, raw: &mut Vec<RawEvent>, max_tick: &mut u64) -> Result<(), i64> {
    let mut cursor = 0usize;
    let mut tick = 0u64;
    let mut running: Option<u8> = None;
    let mut order = 0u32;

    while cursor < data.len() {
        tick = tick.checked_add(u64::from(vlq(data, &mut cursor)?)).ok_or(ERR_TRACK)?;
        *max_tick = (*max_tick).max(tick);
        let first = byte(data, &mut cursor)?;
        let (status, first_data) = if first & 0x80 == 0 {
            (running.ok_or(ERR_TRACK)?, Some(first))
        } else {
            (first, None)
        };

        match status {
            0x80..=0xef => {
                running = Some(status);
                let kind = status >> 4;
                let channel = status & 0x0f;
                let d1 = match first_data {
                    Some(value) => value.min(127),
                    None => byte(data, &mut cursor)?.min(127),
                };
                let d2 = if kind == 0x0c || kind == 0x0d {
                    0
                } else {
                    byte(data, &mut cursor)?.min(127)
                };
                let parsed = match kind {
                    0x08 => Some(RawKind::Channel { event_type: 2, channel, data1: d1, data2: d2 }),
                    0x09 => Some(RawKind::Channel { event_type: if d2 == 0 { 2 } else { 1 }, channel, data1: d1, data2: d2 }),
                    0x0b if d1 == 64 || d1 == 120 || d1 == 121 || d1 == 123 => {
                        Some(RawKind::Channel { event_type: 3, channel, data1: d1, data2: d2 })
                    }
                    _ => None,
                };
                if let Some(kind) = parsed {
                    raw.push(RawEvent { tick, track, order, kind });
                }
            }
            0xf0 | 0xf7 => {
                running = None;
                let len = vlq(data, &mut cursor)? as usize;
                cursor = cursor.checked_add(len).filter(|end| *end <= data.len()).ok_or(ERR_TRACK)?;
            }
            0xff => {
                running = None;
                let meta_type = byte(data, &mut cursor)?;
                let len = vlq(data, &mut cursor)? as usize;
                let end = cursor.checked_add(len).filter(|end| *end <= data.len()).ok_or(ERR_TRACK)?;
                let payload = &data[cursor..end];
                cursor = end;
                if meta_type == 0x51 && payload.len() == 3 {
                    let tempo = (u32::from(payload[0]) << 16) | (u32::from(payload[1]) << 8) | u32::from(payload[2]);
                    if tempo > 0 {
                        raw.push(RawEvent { tick, track, order, kind: RawKind::Tempo(tempo) });
                    }
                }
                if meta_type == 0x2f {
                    break;
                }
            }
            0xf1 | 0xf3 => {
                running = None;
                let _ = byte(data, &mut cursor)?;
            }
            0xf2 => {
                running = None;
                let _ = byte(data, &mut cursor)?;
                let _ = byte(data, &mut cursor)?;
            }
            0xf6 | 0xf8..=0xfe => running = None,
            _ => return Err(ERR_TRACK),
        }
        order = order.wrapping_add(1);
    }
    Ok(())
}

fn parse_bytes(bytes: &[u8]) -> Result<ParsedMidi, i64> {
    if bytes.len() < 14 || bytes.get(0..4) != Some(b"MThd") {
        return Err(ERR_HEADER);
    }
    let header_len = be_u32(bytes, 4)? as usize;
    if header_len < 6 {
        return Err(ERR_HEADER);
    }
    let header_end = 8usize.checked_add(header_len).filter(|end| *end <= bytes.len()).ok_or(ERR_HEADER)?;
    let format = be_u16(bytes, 8)?;
    let track_count = be_u16(bytes, 10)?;
    let division = be_u16(bytes, 12)?;
    if format == 2 {
        return Err(ERR_TYPE2);
    }
    if format > 1 || track_count == 0 || (format == 0 && track_count != 1) {
        return Err(ERR_HEADER);
    }

    let (ppqn, ticks_per_second) = if division & 0x8000 == 0 {
        let value = division & 0x7fff;
        if value == 0 { return Err(ERR_DIVISION); }
        (Some(f64::from(value)), 0.0)
    } else {
        let fps_code = ((division >> 8) as u8) as i8;
        let ticks_per_frame = (division & 0xff) as u8;
        if ticks_per_frame == 0 { return Err(ERR_DIVISION); }
        let fps = match fps_code {
            -24 => 24.0,
            -25 => 25.0,
            -29 => 30_000.0 / 1_001.0,
            -30 => 30.0,
            _ => return Err(ERR_DIVISION),
        };
        (None, fps * f64::from(ticks_per_frame))
    };

    let mut offset = header_end;
    let mut raw = Vec::new();
    let mut max_tick = 0u64;
    let mut tracks = 0u16;
    while tracks < track_count {
        if offset + 8 > bytes.len() { return Err(ERR_TRACK); }
        let id = &bytes[offset..offset + 4];
        let len = be_u32(bytes, offset + 4)? as usize;
        offset += 8;
        let end = offset.checked_add(len).filter(|end| *end <= bytes.len()).ok_or(ERR_TRACK)?;
        if id == b"MTrk" {
            parse_track(&bytes[offset..end], tracks, &mut raw, &mut max_tick)?;
            tracks += 1;
        }
        offset = end;
    }

    raw.sort_by(|a, b| a.tick.cmp(&b.tick).then(a.track.cmp(&b.track)).then(a.order.cmp(&b.order)));
    let mut events = Vec::with_capacity(raw.len());
    let mut previous_tick = 0u64;
    let mut time = 0.0f64;
    let mut tempo = 500_000.0f64;
    for event in raw {
        let delta = event.tick.saturating_sub(previous_tick) as f64;
        if let Some(ppqn) = ppqn {
            time += delta * tempo / (ppqn * 1_000_000.0);
        } else {
            time += delta / ticks_per_second;
        }
        previous_tick = event.tick;
        match event.kind {
            RawKind::Tempo(value) => {
                if ppqn.is_some() { tempo = f64::from(value); }
            }
            RawKind::Channel { event_type, channel, data1, data2 } => {
                events.push(MidiFileEvent { time_seconds: time, event_type, channel, data1, data2 });
            }
        }
    }
    let tail = max_tick.saturating_sub(previous_tick) as f64;
    if let Some(ppqn) = ppqn {
        time += tail * tempo / (ppqn * 1_000_000.0);
    } else {
        time += tail / ticks_per_second;
    }
    Ok(ParsedMidi { events, end_time: time })
}

#[no_mangle]
pub unsafe extern "C" fn astrakeys_parse_midi_file(
    input: *const u8,
    input_len: usize,
    output: *mut MidiFileEvent,
    output_capacity: usize,
    end_time_seconds: *mut f64,
) -> i64 {
    if input.is_null() { return ERR_NULL; }
    let bytes = unsafe { slice::from_raw_parts(input, input_len) };
    let parsed = match parse_bytes(bytes) { Ok(value) => value, Err(code) => return code };
    if !end_time_seconds.is_null() {
        unsafe { *end_time_seconds = parsed.end_time; }
    }
    if output.is_null() && output_capacity == 0 {
        return parsed.events.len() as i64;
    }
    if output.is_null() { return ERR_NULL; }
    if output_capacity < parsed.events.len() { return ERR_CAPACITY; }
    let destination = unsafe { slice::from_raw_parts_mut(output, parsed.events.len()) };
    destination.copy_from_slice(&parsed.events);
    parsed.events.len() as i64
}

#[repr(C)]
#[derive(Clone, Copy, Debug, Default)]
pub struct MidiWriteNote {
    pub pitch: u8,
    pub velocity: u8,
    pub start_beats: f64,
    pub duration_beats: f64,
}

fn push_vlq(out: &mut Vec<u8>, value: u32) {
    let mut buffer = [0u8; 4];
    let mut index = 3usize;
    buffer[index] = (value & 0x7f) as u8;
    let mut rest = value >> 7;
    while rest > 0 && index > 0 {
        index -= 1;
        buffer[index] = ((rest & 0x7f) as u8) | 0x80;
        rest >>= 7;
    }
    out.extend_from_slice(&buffer[index..]);
}

fn build_midi_bytes(notes: &[MidiWriteNote], bpm: f64) -> Result<Vec<u8>, i64> {
    if !bpm.is_finite() || !(20.0..=400.0).contains(&bpm) {
        return Err(ERR_WRITE_TEMPO);
    }
    let tempo = (60_000_000.0 / bpm).round() as u32;
    let mut events: Vec<(u64, u8, u8, u8)> = Vec::with_capacity(notes.len() * 2);
    for note in notes {
        if !note.start_beats.is_finite() || !note.duration_beats.is_finite()
            || note.start_beats < 0.0 || note.duration_beats < 0.0
            || note.pitch > 127 || note.velocity > 127 {
            return Err(ERR_WRITE_NOTE);
        }
        let start = (note.start_beats * 480.0).round() as u64;
        let end = ((note.start_beats + note.duration_beats) * 480.0).round() as u64;
        let end = end.max(start + 1);
        events.push((start, 1, note.pitch, note.velocity));
        events.push((end, 0, note.pitch, 0));
    }
    events.sort_by_key(|event| (event.0, event.1, event.2));

    let mut track = Vec::new();
    track.extend_from_slice(&[0x00, 0xff, 0x51, 0x03]);
    track.push(((tempo >> 16) & 0xff) as u8);
    track.push(((tempo >> 8) & 0xff) as u8);
    track.push((tempo & 0xff) as u8);
    let mut previous = 0u64;
    for (tick, action, pitch, velocity) in events {
        let delta = tick.saturating_sub(previous);
        if delta > 0x0fff_ffff { return Err(ERR_WRITE_NOTE); }
        push_vlq(&mut track, delta as u32);
        if action == 0 {
            track.extend_from_slice(&[0x80, pitch, 0]);
        } else {
            track.extend_from_slice(&[0x90, pitch, velocity]);
        }
        previous = tick;
    }
    track.extend_from_slice(&[0x00, 0xff, 0x2f, 0x00]);

    let mut output = Vec::with_capacity(track.len() + 22);
    output.extend_from_slice(b"MThd");
    output.extend_from_slice(&6u32.to_be_bytes());
    output.extend_from_slice(&0u16.to_be_bytes());
    output.extend_from_slice(&1u16.to_be_bytes());
    output.extend_from_slice(&480u16.to_be_bytes());
    output.extend_from_slice(b"MTrk");
    output.extend_from_slice(&(track.len() as u32).to_be_bytes());
    output.extend_from_slice(&track);
    Ok(output)
}

#[no_mangle]
pub unsafe extern "C" fn astrakeys_write_midi_file(
    input: *const MidiWriteNote,
    input_len: usize,
    bpm: f64,
    output: *mut u8,
    output_capacity: usize,
) -> i64 {
    if input_len > 0 && input.is_null() { return ERR_NULL; }
    let notes = if input_len == 0 { &[] } else { unsafe { slice::from_raw_parts(input, input_len) } };
    let bytes = match build_midi_bytes(notes, bpm) { Ok(value) => value, Err(code) => return code };
    if output.is_null() && output_capacity == 0 { return bytes.len() as i64; }
    if output.is_null() { return ERR_NULL; }
    if output_capacity < bytes.len() { return ERR_CAPACITY; }
    let destination = unsafe { slice::from_raw_parts_mut(output, bytes.len()) };
    destination.copy_from_slice(&bytes);
    bytes.len() as i64
}

#[cfg(test)]
mod tests {
    use super::*;

    fn track_chunk(body: &[u8]) -> Vec<u8> {
        let mut chunk = b"MTrk".to_vec();
        chunk.extend_from_slice(&(body.len() as u32).to_be_bytes());
        chunk.extend_from_slice(body);
        chunk
    }

    fn file(format: u16, division: u16, tracks: &[Vec<u8>]) -> Vec<u8> {
        let mut bytes = b"MThd".to_vec();
        bytes.extend_from_slice(&6u32.to_be_bytes());
        bytes.extend_from_slice(&format.to_be_bytes());
        bytes.extend_from_slice(&(tracks.len() as u16).to_be_bytes());
        bytes.extend_from_slice(&division.to_be_bytes());
        for track in tracks { bytes.extend_from_slice(&track_chunk(track)); }
        bytes
    }

    #[test]
    fn parses_note_events_and_end_of_track_time() {
        let body = [0x00, 0x90, 60, 100, 0x60, 0x80, 60, 0, 0x00, 0xff, 0x2f, 0x00];
        let parsed = parse_bytes(&file(0, 480, &[body.to_vec()])).unwrap();
        assert_eq!(parsed.events.len(), 2);
        assert_eq!(parsed.events[0].event_type, 1);
        assert_eq!(parsed.events[1].event_type, 2);
        assert!((parsed.events[1].time_seconds - 0.1).abs() < 1e-9);
        assert!((parsed.end_time - 0.1).abs() < 1e-9);
    }

    #[test]
    fn handles_running_status_and_velocity_zero_note_off() {
        let body = [0x00, 0x90, 60, 100, 0x00, 64, 100, 0x60, 60, 0, 0x00, 64, 0, 0x00, 0xff, 0x2f, 0x00];
        let parsed = parse_bytes(&file(0, 480, &[body.to_vec()])).unwrap();
        assert_eq!(parsed.events.len(), 4);
        assert_eq!(parsed.events[2].event_type, 2);
        assert_eq!(parsed.events[3].event_type, 2);
    }

    #[test]
    fn merges_tracks_and_applies_tempo_map() {
        let tempo = [0x00, 0xff, 0x51, 0x03, 0x07, 0xa1, 0x20, 0x83, 0x60, 0xff, 0x51, 0x03, 0x0f, 0x42, 0x40, 0x00, 0xff, 0x2f, 0x00];
        let notes = [0x00, 0x90, 60, 100, 0x87, 0x40, 0x80, 60, 0, 0x00, 0xff, 0x2f, 0x00];
        let parsed = parse_bytes(&file(1, 480, &[tempo.to_vec(), notes.to_vec()])).unwrap();
        assert!((parsed.events[1].time_seconds - 1.5).abs() < 1e-9);
    }

    #[test]
    fn emits_sustain_and_all_notes_controller_events() {
        let body = [0x00, 0xb0, 64, 127, 0x00, 0x90, 60, 100, 0x60, 0x80, 60, 0, 0x60, 0xb0, 64, 0, 0x00, 0xff, 0x2f, 0x00];
        let parsed = parse_bytes(&file(0, 480, &[body.to_vec()])).unwrap();
        assert_eq!(parsed.events.iter().filter(|e| e.event_type == 3).count(), 2);
    }

    #[test]
    fn clips_invalid_data_bytes_like_legacy_recovery() {
        let body = [0x00, 0x90, 60, 0xff, 0x60, 0x80, 60, 0, 0x00, 0xff, 0x2f, 0x00];
        let parsed = parse_bytes(&file(0, 480, &[body.to_vec()])).unwrap();
        assert_eq!(parsed.events[0].data2, 127);
    }

    #[test]
    fn supports_smpte_timing_and_rejects_type_two() {
        let body = [0x00, 0x90, 60, 100, 0x60, 0x80, 60, 0, 0x00, 0xff, 0x2f, 0x00];
        let smpte = parse_bytes(&file(0, 0xe828, &[body.to_vec()])).unwrap();
        assert!((smpte.events[1].time_seconds - 0.1).abs() < 1e-9);
        assert_eq!(parse_bytes(&file(2, 480, &[body.to_vec()])).unwrap_err(), ERR_TYPE2);
    }

    #[test]
    fn native_writer_round_trips_note_events() {
        let notes = [MidiWriteNote { pitch: 60, velocity: 100, start_beats: 0.0, duration_beats: 1.0 }];
        let bytes = build_midi_bytes(&notes, 120.0).unwrap();
        let parsed = parse_bytes(&bytes).unwrap();
        assert_eq!(parsed.events.len(), 2);
        assert_eq!(parsed.events[0].event_type, 1);
        assert_eq!(parsed.events[1].event_type, 2);
        assert!((parsed.events[1].time_seconds - 0.5).abs() < 1e-9);
    }
}