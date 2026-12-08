package site.astrakeys.mobile

import kotlin.math.max
import kotlin.math.roundToLong

internal data class TimedTouchNote(
    val id: Int,
    val pitch: Int,
    val startMs: Long,
    val endMs: Long
)

internal data class TouchStrokeSlice(
    val noteId: Int,
    val pitch: Int,
    val startOffsetMs: Long,
    val durationMs: Long,
    val isContinuation: Boolean,
    val willContinue: Boolean
)

internal data class TouchGestureSlice(
    val startMs: Long,
    val endMs: Long,
    val strokes: List<TouchStrokeSlice>
)

internal data class PlaybackPlan(
    val segments: List<TouchGestureSlice>,
    val omittedNotes: Int
)

/**
 * Splits a song into AccessibilityService gestures without rounding note
 * onsets to a fixed grid. Notes crossing a segment boundary are represented
 * as continued strokes, so their touch remains down between gestures.
 */
internal const val MAX_PLAYBACK_DURATION_MS = 24L * 60L * 60L * 1000L

internal object PlaybackTimeline {
    fun noteStrokeCapacity(platformStrokeLimit: Int, pedalEnabled: Boolean): Int =
        (platformStrokeLimit - if (pedalEnabled) 1 else 0).coerceAtLeast(1)

    fun build(
        events: List<NoteEvent>,
        speed: Float,
        maxGestureDurationMs: Long = 55_000L,
        maxStrokes: Int = 20
    ): PlaybackPlan {
        require(maxGestureDurationMs > 0) { "Gesture duration must be positive." }
        require(maxStrokes > 0) { "Stroke limit must be positive." }

        val safeSpeed = (if (speed.isFinite()) speed else 1f).coerceIn(0.1f, 5f).toDouble()
        var notesBeyondPlaybackWindow = 0
        val notes = events.mapIndexedNotNull { index, event ->
            val sourceStart = event.startMs.coerceAtLeast(0L)
            val sourceDuration = event.durationMs.coerceAtLeast(1L)
            val start = (sourceStart / safeSpeed).roundToLong().coerceAtLeast(0L)
            if (start >= MAX_PLAYBACK_DURATION_MS) {
                notesBeyondPlaybackWindow += 1
                return@mapIndexedNotNull null
            }

            val scaledDuration = (sourceDuration.toDouble() / safeSpeed).roundToLong().coerceAtLeast(1L)
            val duration = scaledDuration.coerceAtMost(MAX_PLAYBACK_DURATION_MS - start)
            val end = start + duration
            TimedTouchNote(
                id = index,
                pitch = event.pitch.coerceIn(0, 127),
                startMs = start,
                endMs = end
            )
        }.sortedWith(compareBy<TimedTouchNote> { it.startMs }.thenBy { it.pitch }.thenBy { it.id })

        if (notes.isEmpty()) {
            return PlaybackPlan(emptyList(), notesBeyondPlaybackWindow)
        }

        val songEnd = notes.maxOf { it.endMs }
        val activeNotes = mutableListOf<TimedTouchNote>()
        val result = mutableListOf<TouchGestureSlice>()
        var droppedCount = notesBeyondPlaybackWindow
        var nextStartIndex = 0
        var cursor = 0L

        // Notes are already sorted by start time. Advance one cursor through
        // their onset groups and retain only notes crossing the current segment
        // boundary, rather than filtering/grouping the entire song each time.
        while (cursor < songEnd) {
            activeNotes.removeAll { it.endMs <= cursor }
            val active = activeNotes.toList()
            val hardEnd = cursor + minOf(songEnd - cursor, maxGestureDurationMs)
            val capacity = (maxStrokes - active.size).coerceAtLeast(0)
            val accepted = mutableListOf<TimedTouchNote>()
            var segmentEnd = hardEnd
            var available = capacity

            while (
                nextStartIndex < notes.size &&
                notes[nextStartIndex].startMs < hardEnd
            ) {
                val groupStart = notes[nextStartIndex].startMs
                var groupEnd = nextStartIndex + 1
                while (
                    groupEnd < notes.size &&
                    notes[groupEnd].startMs == groupStart
                ) {
                    groupEnd += 1
                }
                val group = notes.subList(nextStartIndex, groupEnd)

                if (group.size <= available) {
                    accepted.addAll(group)
                    available -= group.size
                    nextStartIndex = groupEnd
                } else if (groupStart > cursor) {
                    // Defer this complete onset group to the next gesture.
                    // Earlier accepted notes may continue into that segment.
                    segmentEnd = groupStart
                    break
                } else {
                    // A simultaneous chord larger than Android's stroke
                    // capacity cannot be sent as one touch gesture. Keep the
                    // notes that fit and report the rest instead of shifting
                    // their timing or silently truncating them.
                    val fittingCount = available.coerceIn(0, group.size)
                    for (index in 0 until fittingCount) {
                        accepted.add(group[index])
                    }
                    droppedCount += group.size - fittingCount
                    available = 0
                    nextStartIndex = groupEnd
                }
            }

            if (segmentEnd <= cursor) {
                // Defensive forward-progress guard for malformed/extreme MIDI.
                segmentEnd = cursor + minOf(songEnd - cursor, maxGestureDurationMs)
            }

            val strokes = (active + accepted).mapNotNull { note ->
                val effectiveStart = max(note.startMs, cursor)
                val effectiveEnd = minOf(note.endMs, segmentEnd)
                if (effectiveEnd <= effectiveStart) return@mapNotNull null
                TouchStrokeSlice(
                    noteId = note.id,
                    pitch = note.pitch,
                    startOffsetMs = effectiveStart - cursor,
                    durationMs = (effectiveEnd - effectiveStart).coerceAtLeast(1L),
                    isContinuation = note.startMs < cursor,
                    willContinue = note.endMs > segmentEnd
                )
            }

            if (strokes.isNotEmpty()) {
                result += TouchGestureSlice(cursor, segmentEnd, strokes)
            }

            // Only voices crossing this boundary need to be revisited.
            activeNotes.clear()
            activeNotes.addAll(active.filter { it.endMs > segmentEnd })
            activeNotes.addAll(accepted.filter { it.endMs > segmentEnd })
            cursor = segmentEnd
        }

        return PlaybackPlan(result, droppedCount)
    }
}
