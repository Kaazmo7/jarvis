import { describe, expect, it, vi } from "vitest";
import { SpeakQueue } from "./speakQueue";

// Test harness: playback is manual — chunks "end" only when the test calls
// endCurrent(), so ordering and gate timing are fully controlled.
function makeQueue() {
  const sendPlaybackDone = vi.fn();
  const played: Blob[] = [];
  const stops: ReturnType<typeof vi.fn>[] = [];
  let onEnded: (() => void) | null = null;

  const queue = new SpeakQueue(sendPlaybackDone, (blob, ended) => {
    played.push(blob);
    onEnded = ended;
    const stop = vi.fn(() => {
      // page.tsx's stop wiring pauses the audio and runs the same cleanup a
      // natural end would — which fires onEnded.
      onEnded = null;
      ended();
    });
    stops.push(stop);
    return stop;
  });

  return {
    queue,
    sendPlaybackDone,
    played,
    stops,
    endCurrent: () => {
      const ended = onEnded;
      onEnded = null;
      ended?.();
    },
  };
}

function chunk(name: string): Blob {
  return new Blob([name], { type: "audio/wav" });
}

describe("chunk queueing order", () => {
  it("plays chunks one at a time, in push order", async () => {
    const { queue, played, endCurrent } = makeQueue();
    const [a, b, c] = [chunk("a"), chunk("b"), chunk("c")];

    queue.push(a);
    queue.push(b);
    queue.push(c);
    expect(played).toEqual([a]); // b and c wait for a to finish

    endCurrent();
    expect(played).toEqual([a, b]);
    endCurrent();
    expect(played).toEqual([a, b, c]);
  });

  it("a chunk pushed while another plays waits its turn", () => {
    const { queue, played, endCurrent } = makeQueue();
    const [a, b] = [chunk("a"), chunk("b")];

    queue.push(a);
    queue.push(b);
    expect(played).toEqual([a]);
    endCurrent();
    expect(played).toEqual([a, b]);
  });
});

describe("playback_done timing", () => {
  it("fires once, only after the queue drains AND speak_done was seen", () => {
    const { queue, sendPlaybackDone, endCurrent } = makeQueue();
    queue.push(chunk("a"));
    queue.push(chunk("b"));
    queue.markDone(); // speak_done arrives while still playing

    expect(sendPlaybackDone).not.toHaveBeenCalled();
    endCurrent(); // a done, b starts
    expect(sendPlaybackDone).not.toHaveBeenCalled();
    endCurrent(); // b done — queue drained
    expect(sendPlaybackDone).toHaveBeenCalledTimes(1);
  });

  it("fires immediately when speak_done arrives after the queue already drained", () => {
    const { queue, sendPlaybackDone, endCurrent } = makeQueue();
    queue.push(chunk("a"));
    endCurrent();
    expect(sendPlaybackDone).not.toHaveBeenCalled(); // no speak_done yet

    queue.markDone();
    expect(sendPlaybackDone).toHaveBeenCalledTimes(1);
  });

  it("never double-fires for one reply, and the next reply gets its own", () => {
    const { queue, sendPlaybackDone, endCurrent } = makeQueue();
    queue.push(chunk("a"));
    queue.markDone();
    endCurrent();
    expect(sendPlaybackDone).toHaveBeenCalledTimes(1);

    // next reply
    queue.push(chunk("b"));
    queue.markDone();
    endCurrent();
    expect(sendPlaybackDone).toHaveBeenCalledTimes(2);
  });
});

describe("stop_playback (barge-in)", () => {
  it("stops the current chunk, discards the queue, and suppresses playback_done", () => {
    const { queue, sendPlaybackDone, played, stops, endCurrent } = makeQueue();
    const [a, b, c] = [chunk("a"), chunk("b"), chunk("c")];
    queue.push(a);
    queue.push(b);
    queue.push(c);
    queue.markDone(); // speak_done already seen — must still be suppressed

    queue.stopPlayback();
    expect(stops[0]).toHaveBeenCalledTimes(1); // current audio killed
    expect(played).toEqual([a]); // b and c never played
    expect(sendPlaybackDone).not.toHaveBeenCalled();

    // queue is reusable for the follow-up reply after the barge-in
    queue.push(b);
    queue.markDone();
    expect(played).toEqual([a, b]);
    endCurrent();
    expect(sendPlaybackDone).toHaveBeenCalledTimes(1);
  });

  it("is a no-op when nothing is playing", () => {
    const { queue, sendPlaybackDone, stops } = makeQueue();
    queue.stopPlayback();
    expect(stops).toHaveLength(0);
    expect(sendPlaybackDone).not.toHaveBeenCalled();
  });
});

describe("reconnect reset", () => {
  it("clears a stale speak_done so no spurious playback_done reaches the next connection", () => {
    const { queue, sendPlaybackDone, endCurrent } = makeQueue();
    queue.push(chunk("a"));
    queue.push(chunk("b"));
    queue.markDone();

    queue.reset(); // socket dropped mid-reply
    endCurrent(); // the in-flight chunk finishes naturally
    expect(sendPlaybackDone).not.toHaveBeenCalled(); // b was discarded, flag cleared
  });

  it("starts clean for the new connection", () => {
    const { queue, sendPlaybackDone, played, endCurrent } = makeQueue();
    queue.push(chunk("a"));
    queue.reset();
    endCurrent();

    const b = chunk("b");
    queue.push(b);
    queue.markDone();
    expect(played[played.length - 1]).toBe(b);
    endCurrent();
    expect(sendPlaybackDone).toHaveBeenCalledTimes(1);
  });
});
