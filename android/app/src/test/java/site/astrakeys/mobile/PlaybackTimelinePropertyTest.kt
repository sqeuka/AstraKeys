package site.astrakeys.mobile

import kotlin.math.roundToLong
import kotlin.random.Random
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class PlaybackTimelinePropertyTest {
    @Test
    fun preservesIncludedNoteIntervalsAcrossDeterministicRandomTimelines() {
        val random = Random(0xA57A)
        val speeds = listOf(0.25f, 0.5f, 1f, 1.5f, 2f, 4f)

        repeat(40) { iteration ->
            val events = (0 until 24).map {
                NoteEvent(
                    startMs = random.nextLong(0L, 4_001L),
                    durationMs = random.nextLong(1L, 4_501L),
                    pitch = random.nextInt(0, 128),
                    velocity = random.nextInt(1, 128)
                )
            }
            val speed = speeds[random.nextInt(speeds.size)]
            val maxGestureDuration = random.nextLong(150L, 1_501L)
            val maxStrokes = random.nextInt(1, 13)

            val plan = PlaybackTimeline.build(
                events = events,
                speed = speed,
                maxGestureDurationMs = maxGestureDuration,
                maxStrokes = maxStrokes
            )

            assertTrue(
                "iteration $iteration has an invalid segment",
                plan.segments.all { segment ->
                    segment.endMs > segment.startMs &&
                        segment.endMs - segment.startMs <= maxGestureDuration
                }
            )
            assertTrue(
                "iteration $iteration exceeded the Android stroke limit",
                plan.segments.all { it.strokes.size <= maxStrokes }
            )

            val piecesByNote = plan.segments
                .flatMap { segment ->
                    segment.strokes.map { stroke -> segment to stroke }
                }
                .groupBy { (_, stroke) -> stroke.noteId }

            assertEquals(
                "every generated note must be included or explicitly reported as omitted",
                events.size,
                piecesByNote.size + plan.omittedNotes
            )

            piecesByNote.forEach { (noteId, pieces) ->
                val source = events[noteId]
                val safeSpeed = speed.coerceIn(0.1f, 5f).toDouble()
                val expectedStart = (source.startMs / safeSpeed)
                    .roundToLong()
                    .coerceAtLeast(0L)
                val expectedDuration = (source.durationMs.toDouble() / safeSpeed)
                    .roundToLong()
                    .coerceAtLeast(1L)

                val ordered = pieces.sortedBy { (segment, stroke) ->
                    segment.startMs + stroke.startOffsetMs
                }
                assertFalse(
                    "note $noteId must have at least one piece",
                    ordered.isEmpty()
                )
                assertFalse("note $noteId must start as a fresh stroke", ordered.first().second.isContinuation)
                assertFalse("note $noteId must finish in its final segment", ordered.last().second.willContinue)

                var expectedPieceStart = expectedStart
                ordered.forEachIndexed { index, (segment, stroke) ->
                    val absoluteStart = segment.startMs + stroke.startOffsetMs
                    assertEquals(
                        "note $noteId has a gap or overlap at piece $index",
                        expectedPieceStart,
                        absoluteStart
                    )
                    assertEquals(
                        "note $noteId continuation flag is inconsistent at piece $index",
                        index > 0,
                        stroke.isContinuation
                    )
                    assertTrue("note $noteId has a zero-length piece", stroke.durationMs > 0)
                    assertTrue(
                        "note $noteId starts outside its gesture",
                        stroke.startOffsetMs >= 0L &&
                            stroke.startOffsetMs + stroke.durationMs <= segment.endMs - segment.startMs
                    )
                    expectedPieceStart += stroke.durationMs
                }

                assertEquals(
                    "note $noteId duration changed while splitting gestures",
                    expectedStart + expectedDuration,
                    expectedPieceStart
                )
            }
        }
    }
}
