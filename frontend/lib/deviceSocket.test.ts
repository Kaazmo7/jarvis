import { describe, expect, it, vi } from "vitest";
import { startDeviceSocket, type DeviceSocketHandlers, type SocketLike } from "./deviceSocket";

class FakeSocket implements SocketLike {
  sent: (string | ArrayBufferLike)[] = [];
  closed = false;
  readyState = 0; // CONNECTING
  onopen: (() => void) | null = null;
  onmessage: ((e: { data: string }) => void) | null = null;
  onclose: (() => void) | null = null;

  send(data: string | ArrayBufferLike) { this.sent.push(data); }
  close() { this.closed = true; }

  open() { this.readyState = 1; this.onopen?.(); }
  message(msg: unknown) { this.onmessage?.({ data: typeof msg === "string" ? msg : JSON.stringify(msg) }); }
  drop() { this.readyState = 3; this.onclose?.(); }
}

function harness(overrides: Partial<DeviceSocketHandlers> = {}) {
  const sockets: FakeSocket[] = [];
  const timers: { fn: () => void; ms: number; id: number; cancelled: boolean }[] = [];
  const handlers: DeviceSocketHandlers = {
    onEvent: vi.fn(), onState: vi.fn(), onDisplay: vi.fn(), onSpeak: vi.fn(),
    onSpeakDone: vi.fn(), onStopPlayback: vi.fn(), onApproval: vi.fn(),
    onError: vi.fn(), onOpen: vi.fn(), onClose: vi.fn(),
    ...overrides,
  };
  const device = startDeviceSocket({
    url: "ws://test/device",
    capabilities: ["mic", "speaker", "display"],
    handlers,
    reconnectMs: 3000,
    makeSocket: () => { const s = new FakeSocket(); sockets.push(s); return s; },
    schedule: (fn, ms) => { const id = timers.length; timers.push({ fn, ms, id, cancelled: false }); return id; },
    cancel: (id) => { timers[id].cancelled = true; },
  });
  return { device, sockets, timers, handlers };
}

describe("startDeviceSocket", () => {
  it("declares capabilities in a hello before anything else on open", () => {
    const { sockets, handlers } = harness();
    sockets[0].open();
    expect(sockets[0].sent[0]).toBe(JSON.stringify({ type: "hello", capabilities: ["mic", "speaker", "display"] }));
    expect(handlers.onOpen).toHaveBeenCalledTimes(1);
  });

  it("routes typed events, protocol messages, and decodes speak audio", () => {
    const { sockets, handlers } = harness();
    sockets[0].open();
    sockets[0].message({ type: "reminder", id: 1, message: "hi", fire_at: "now" });
    expect(handlers.onEvent).toHaveBeenCalledWith(expect.objectContaining({ type: "reminder", id: 1 }));
    sockets[0].message({ type: "state", value: "awake" });
    expect(handlers.onState).toHaveBeenCalledWith("awake");
    sockets[0].message({ type: "speak", audio_b64: btoa("RIFFdata") });
    const blob = (handlers.onSpeak as ReturnType<typeof vi.fn>).mock.calls[0][0] as Blob;
    expect(blob.type).toBe("audio/wav");
    expect(blob.size).toBe(8);
    sockets[0].message({ type: "speak_done" });
    expect(handlers.onSpeakDone).toHaveBeenCalledTimes(1);
    sockets[0].message({ type: "approval", id: "a1", description: "send email" });
    expect(handlers.onApproval).toHaveBeenCalledWith("a1", "send email");
  });

  it("skips malformed messages without dying", () => {
    const { sockets, handlers } = harness();
    sockets[0].open();
    sockets[0].message("{not json");
    sockets[0].message({ type: "display", role: "jarvis", text: "still works" });
    expect(handlers.onDisplay).toHaveBeenCalledTimes(1);
  });

  it("fires onClose then schedules a reconnect after a drop", () => {
    const { sockets, timers, handlers } = harness();
    sockets[0].open();
    sockets[0].drop();
    expect(handlers.onClose).toHaveBeenCalledTimes(1);
    expect(timers).toHaveLength(1);
    expect(timers[0].ms).toBe(3000);
    timers[0].fn();
    expect(sockets).toHaveLength(2);
    sockets[1].open();
    expect(handlers.onOpen).toHaveBeenCalledTimes(2);
  });

  it("send delivers only while open, and reports it", () => {
    const { device, sockets } = harness();
    expect(device.send("early")).toBe(false); // still CONNECTING
    expect(device.isOpen()).toBe(false);
    sockets[0].open();
    expect(device.send(JSON.stringify({ type: "playback_done" }))).toBe(true);
    expect(sockets[0].sent).toHaveLength(2); // hello + playback_done
    sockets[0].drop();
    expect(device.send("late")).toBe(false);
  });

  it("stop closes the socket and never reconnects", () => {
    const { device, sockets, timers } = harness();
    sockets[0].open();
    device.stop();
    expect(sockets[0].closed).toBe(true);
    sockets[0].drop(); // the close event the real socket fires after close()
    expect(timers).toHaveLength(0);
    expect(sockets).toHaveLength(1);
  });

  it("stop cancels a pending reconnect timer", () => {
    const { device, sockets, timers } = harness();
    sockets[0].open();
    sockets[0].drop();
    expect(timers[0].cancelled).toBe(false);
    device.stop();
    expect(timers[0].cancelled).toBe(true);
  });
});
