package site.astrakeys.mobile

import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

class MidiParserTest {
    @Test
    fun parsesOneNoteAndConvertsTicksToMilliseconds() {
        val midi = midiFile(
            track(
                0, 0x90, 60, 100,
                0x83, 0x60, 0x80, 60, 0,
                0, 0xFF, 0x2F, 0
            )
        )
        val notes = MidiParser.parse(midi)
        assertEquals(1, notes.size)
        assertEquals(60, notes.single().pitch)
        assertEquals(100, notes.single().velocity)
        assertEquals(500L, notes.single().durationMs)
    }

    @Test
    fun appliesTempoChanges() {
        val midi = midiFile(
            track(
                0, 0xFF, 0x51, 3, 0x07, 0xA1, 0x20, // 500000 us/beat
                0, 0x90, 60, 100,
                0x83, 0x60, 0xFF, 0x51, 3, 0x03, 0xD0, 0x90, // 250000 us/beat
                0x83, 0x60, 0x80, 60, 0,
                0, 0xFF, 0x2F, 0
            )
        )
        val notes = MidiParser.parse(midi)
        assertEquals(750L, notes.single().durationMs)
    }

    @Test
    fun noteOnVelocityZeroIsNoteOff() {
        val midi = midiFile(
            track(
                0, 0x90, 60, 100,
                0x83, 0x60, 0x90, 60, 0,
                0, 0xFF, 0x2F, 0
            )
        )
        val notes = MidiParser.parse(midi)
        assertEquals(1, notes.size)
        assertEquals(500L, notes.single().durationMs)
    }

    @Test
    fun supportsRunningStatusForRepeatedNoteOnAndNoteOffEvents() {
        val midi = midiFile(
            track(
                0, 0x90, 60, 100,
                0x83, 0x60, 61, 80, // running status: note-on
                0x83, 0x60, 0x80, 60, 0,
                0x83, 0x60, 61, 0, // running status: note-off
                0, 0xFF, 0x2F, 0
            )
        )

        val notes = MidiParser.parse(midi)

        assertEquals(2, notes.size)
        assertEquals(60, notes[0].pitch)
        assertEquals(0L, notes[0].startMs)
        assertEquals(1_000L, notes[0].durationMs)
        assertEquals(100, notes[0].velocity)
        assertEquals(61, notes[1].pitch)
        assertEquals(500L, notes[1].startMs)
        assertEquals(1_000L, notes[1].durationMs)
        assertEquals(80, notes[1].velocity)
    }

    @Test
    fun pairsOverlappingSamePitchNotesInPressOrder() {
        val midi = midiFile(
            track(
                0, 0x90, 60, 100,
                0x78, 0x90, 60, 80,
                0x78, 0x80, 60, 0,
                0x78, 0x80, 60, 0,
                0, 0xFF, 0x2F, 0
            )
        )

        val notes = MidiParser.parse(midi)

        assertEquals(2, notes.size)
        assertEquals(0L, notes[0].startMs)
        assertEquals(250L, notes[0].durationMs)
        assertEquals(100, notes[0].velocity)
        assertEquals(125L, notes[1].startMs)
        assertEquals(250L, notes[1].durationMs)
        assertEquals(80, notes[1].velocity)
    }

    @Test
    fun sustainPedalStateIsIndependentForEachMidiChannel() {
        val midi = midiFile(
            track(
                0, 0x90, 60, 100,
                0, 0xB0, 64, 127,
                0x83, 0x60, 0x80, 60, 0,
                0, 0x91, 64, 90,
                0x83, 0x60, 0x81, 64, 0,
                0, 0xB1, 64, 0,
                0x83, 0x60, 0xB0, 64, 0,
                0, 0xFF, 0x2F, 0
            )
        )

        val notes = MidiParser.parse(midi)

        assertEquals(2, notes.size)
        assertEquals(60, notes[0].pitch)
        assertEquals(0L, notes[0].startMs)
        assertEquals(1_500L, notes[0].durationMs)
        assertEquals(64, notes[1].pitch)
        assertEquals(500L, notes[1].startMs)
        assertEquals(500L, notes[1].durationMs)
    }

    @Test
    fun allNotesOffClosesActiveNotesAtItsEventTime() {
        val midi = midiFile(
            track(
                0, 0x90, 60, 100,
                0x83, 0x60, 0xB0, 123, 0,
                0, 0xFF, 0x2F, 0
            )
        )

        val notes = MidiParser.parse(midi)

        assertEquals(1, notes.size)
        assertEquals(60, notes.single().pitch)
        assertEquals(500L, notes.single().durationMs)
    }

    @Test
    fun allNotesOffStillHonorsTheSustainPedal() {
        val midi = midiFile(
            track(
                0, 0xB0, 64, 127,
                0, 0x90, 60, 100,
                0x83, 0x60, 0xB0, 123, 0,
                0x83, 0x60, 0xB0, 64, 0,
                0, 0xFF, 0x2F, 0
            )
        )

        val notes = MidiParser.parse(midi)

        assertEquals(1, notes.size)
        assertEquals(1_000L, notes.single().durationMs)
    }

    @Test
    fun allSoundOffImmediatelyClosesSustainHeldNotes() {
        val midi = midiFile(
            track(
                0, 0xB0, 64, 127,
                0, 0x90, 60, 100,
                0x83, 0x60, 0x80, 60, 0,
                0x83, 0x60, 0xB0, 120, 0,
                0, 0xFF, 0x2F, 0
            )
        )

        val notes = MidiParser.parse(midi)

        assertEquals(1, notes.size)
        assertEquals(1_000L, notes.single().durationMs)
    }

    @Test
    fun resetAllControllersReleasesSustainHeldNotes() {
        val midi = midiFile(
            track(
                0, 0xB0, 64, 127,
                0, 0x90, 60, 100,
                0x83, 0x60, 0x80, 60, 0,
                0x83, 0x60, 0xB0, 121, 0,
                0, 0xFF, 0x2F, 0
            )
        )

        val notes = MidiParser.parse(midi)

        assertEquals(1, notes.size)
        assertEquals(1_000L, notes.single().durationMs)
    }


    @Test
    fun readsMidiInputStreamsWithinTheConfiguredLimit() {
        val bytes = byteArrayOf(1, 2, 3, 4)
        val decoded = MidiParser.readLimited(bytes.inputStream(), maxBytes = 4)
        assertTrue(bytes.contentEquals(decoded))
    }

    @Test
    fun retriesAStreamThatTemporarilyReturnsZeroBytes() {
        val source = byteArrayOf(1, 2, 3)
        val stream = object : java.io.ByteArrayInputStream(source) {
            private var returnZero = true

            override fun read(buffer: ByteArray, offset: Int, length: Int): Int {
                if (returnZero) {
                    returnZero = false
                    return 0
                }
                return super.read(buffer, offset, length)
            }
        }

        assertTrue(source.contentEquals(MidiParser.readLimited(stream, maxBytes = 3)))
    }


    @Test(expected = IllegalArgumentException::class)
    fun rejectsMidiInputStreamsThatExceedTheirLimit() {
        MidiParser.readLimited(byteArrayOf(1, 2, 3, 4, 5).inputStream(), maxBytes = 4)
    }

    @Test(expected = IllegalArgumentException::class)
    fun rejectsAnUnexpectedEndOfMidiData() {
        MidiParser.parse(byteArrayOf())
    }

    @Test(expected = IllegalArgumentException::class)
    fun rejectsADataByteWithoutAnInitialRunningStatus() {
        MidiParser.parse(midiFile(track(0, 60, 100, 0, 0xFF, 0x2F, 0)))
    }

    @Test(expected = IllegalArgumentException::class)
    fun rejectsAnUnterminatedVariableLengthDelta() {
        MidiParser.parse(midiFile(track(0x81)))
    }

    @Test(expected = IllegalArgumentException::class)
    fun rejectsMetaEventsThatRunPastTheTrackBoundary() {
        MidiParser.parse(midiFile(track(0, 0xFF, 0x01, 10, 0x41)))
    }

    private fun midiFile(vararg tracks: ByteArray): ByteArray {
        val out = ByteArrayOutputStreamCompat()
        out.ascii("MThd")
        out.int32(6)
        out.int16(1)
        out.int16(tracks.size)
        out.int16(480)
        tracks.forEach {
            out.ascii("MTrk")
            out.int32(it.size)
            out.bytes(it)
        }
        return out.toByteArray()
    }

    private fun track(vararg bytes: Int): ByteArray = ByteArray(bytes.size) { bytes[it].toByte() }

    private class ByteArrayOutputStreamCompat {
        private val out = java.io.ByteArrayOutputStream()
        fun ascii(value: String) = out.write(value.toByteArray(Charsets.US_ASCII))
        fun int16(value: Int) { out.write(value shr 8); out.write(value) }
        fun int32(value: Int) {
            out.write(value shr 24); out.write(value shr 16); out.write(value shr 8); out.write(value)
        }
        fun bytes(value: ByteArray) = out.write(value)
        fun toByteArray(): ByteArray = out.toByteArray()
    }
}
