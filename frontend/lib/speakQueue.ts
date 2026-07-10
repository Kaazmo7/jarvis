// Milestone K/Q — the speak-queue state machine for the /device protocol,
// extracted from page.tsx (Milestone Q) so its invariants are unit-testable:
// the server streams a reply as several "speak" chunks closed by "speak_done";
// the device plays them in order and sends exactly one "playback_done" after
// the queue drains AND speak_done has been seen — that message releases the
// server's half-duplex echo gate, so its timing is protocol-critical.
// "stop_playback" (barge-in) discards everything and must NOT produce a
// playback_done. No DOM, no React — playback and the socket are injected.

/** Stops the in-flight chunk. Must cause the play callback's onEnded to fire
 *  (the page.tsx wiring runs the same cleanup a natural end would). */
export type Stop = () => void;

export class SpeakQueue {
  private queue: Blob[] = [];
  private speakDone = false;
  private playing = false;
  private stopCurrent: Stop | null = null;

  constructor(
    /** Sends {"type": "playback_done"} over the device socket. */
    private sendPlaybackDone: () => void,
    /** Starts playing one chunk; must call onEnded exactly once (natural end,
     *  playback failure, or stop) — the pump is driven by it. */
    private play: (blob: Blob, onEnded: () => void) => Stop,
  ) {}

  /** A "speak" chunk arrived. */
  push(blob: Blob): void {
    this.queue.push(blob);
    this.pump();
  }

  /** "speak_done" arrived — no more chunks are coming for this reply. Once the
   *  queue drains, playback_done goes out; if it already drained, confirm now. */
  markDone(): void {
    this.speakDone = true;
    this.pump();
  }

  /** "stop_playback" arrived (barge-in): kill current audio and everything
   *  queued. No playback_done for an interrupted reply. */
  stopPlayback(): void {
    this.queue = [];
    this.speakDone = false;
    const stop = this.stopCurrent;
    this.stopCurrent = null;
    stop?.();
  }

  /** The socket dropped. Discard the stale reply's queued chunks and the
   *  speak_done flag so a spurious playback_done can never reach the next
   *  connection (the server idled this reply on disconnect); the chunk already
   *  playing is real reply audio and finishes naturally. */
  reset(): void {
    this.queue = [];
    this.speakDone = false;
  }

  private pump(): void {
    if (this.playing) return;
    const blob = this.queue.shift();
    if (!blob) {
      if (this.speakDone) {
        this.speakDone = false;
        this.sendPlaybackDone();
      }
      return;
    }
    this.playing = true;
    this.stopCurrent = this.play(blob, () => {
      this.playing = false;
      this.stopCurrent = null;
      this.pump();
    });
  }
}
