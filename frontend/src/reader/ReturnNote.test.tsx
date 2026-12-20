import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, expect, test, vi } from "vitest";
import { api } from "../api";
import type { Reminder } from "../companion/reminder";
import { axeAA } from "../test-a11y";
import { RecapAudio } from "./RecapAudio";
import { ReturnSheet } from "./ReturnNote";

afterEach(() => {
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});
const place = { position_epoch: 2, bookmark: 4 };
const props = { bookId: "book", place, title: "A journey", moment: "quick" as const,
  close: vi.fn(), person: vi.fn(), history: vi.fn(), sequel: false };
const receipt: Reminder = {
  boundary: "here", language: "en", partial: true, as_of_chapter: 3, quick: "A letter.",
  chapters: [{ atom: 3, chapter: 2, text: "She sends a letter home.", unremembered: true }],
  people: [{ name: "Alice Green", entity_id: 7, text: "The captain." }],
  recent: { chapter: 3, scene: { atom: 4, quote: "The fog.", prefix: "", name: "The fog.", files: [],
    before: "Silence. ", after: " The sea.", href: "", full_page: false } },
};
const tap = (name: string | RegExp) => fireEvent.click(screen.getByRole("button", { name }));

test("one receipt, one specific person and a read-only round trip", async () => {
  const read = vi.spyOn(api, "reminder").mockResolvedValue(receipt);
  render(<ReturnSheet {...props} />);
  await screen.findByText("A letter.");
  expect(await axeAA(screen.getByRole("dialog"))).toHaveNoViolations();
  tap(/Open scene/);
  tap("Read around this passage");
  expect(screen.getByText("The fog.").parentElement?.textContent).toBe("Silence. The fog. The sea.");
  tap(/Back to quick/);
  tap("Alice Green");
  expect(props.person).toHaveBeenCalledWith(7, 3);
  tap("Full recap");
  expect(screen.getByText("She sends a letter home.")).toBeTruthy();
  expect(screen.getByText(/Cast incomplete/)).toBeTruthy();
  tap("Who’s who");
  expect(screen.getByText("The captain.")).toBeTruthy();
  tap("Continue reading");
  expect(props.close).toHaveBeenCalledOnce();
  expect(read).toHaveBeenCalledExactlyOnceWith("book", place, expect.any(AbortSignal));
});

test("a late response cannot bring back the old chapter after changing pass", async () => {
  let finish!: (result: Reminder) => void;
  const read = vi.spyOn(api, "reminder")
    .mockImplementationOnce(() => new Promise(resolve => { finish = resolve; }))
    .mockRejectedValueOnce(new Error("offline"));
  const view = render(<ReturnSheet key="old" {...props} />);
  await waitFor(() => expect(read).toHaveBeenCalledOnce());
  view.rerender(<ReturnSheet key="new" {...props} place={{ ...place, position_epoch: 3 }} />);
  expect(read.mock.calls[0][2].aborted).toBe(true);
  await act(async () => finish(receipt));
  await screen.findByText("Try again");
  expect(screen.queryByText("A letter.")).toBeNull();
  tap("Continue reading");
});

function voice(localService: boolean) {
  class Utterance { constructor(public text: string) {} }
  const engine = { speak: vi.fn(), cancel: vi.fn(), pause: vi.fn(), resume: vi.fn(),
    getVoices: () => [{ localService, lang: "en-US", default: true }] };
  vi.stubGlobal("SpeechSynthesisUtterance", Utterance);
  vi.stubGlobal("speechSynthesis", engine);
  return engine;
}

test("never sends a personal recap to a network voice", () => {
  const engine = voice(false);
  render(<RecapAudio text="Personal" lang="en" />);
  tap("Listen");
  expect(engine.speak).not.toHaveBeenCalled();
  expect(screen.getByRole("status").textContent).toContain("local voice");
});

test("switching sections, hiding or leaving the reader withdraws its speech", () => {
  const engine = voice(true);
  const view = render(<RecapAudio text="First" lang="en" />);
  expect(engine.speak).not.toHaveBeenCalled();
  tap("Listen");
  const first = engine.speak.mock.calls[0][0];
  act(() => first.onstart());
  tap("Pause");
  tap("Resume");
  expect(engine.pause).toHaveBeenCalledOnce();
  expect(engine.resume).toHaveBeenCalledOnce();
  tap("Restart");
  act(() => first.onend());
  expect(screen.getByText("Stop")).toBeTruthy();
  engine.cancel.mockClear();
  view.rerender(<RecapAudio text="Next" lang="en" />);
  expect(engine.cancel).toHaveBeenCalledOnce();
  tap("Listen");
  engine.cancel.mockClear();
  fireEvent(window, new Event("pagehide"));
  expect(engine.cancel).toHaveBeenCalledOnce();
  tap("Listen");
  engine.cancel.mockClear();
  view.unmount();
  expect(engine.cancel).toHaveBeenCalledOnce();
});

test("cold local voices start once and never after cancellation", () => {
  const engine = voice(true);
  const voices = engine.getVoices();
  const events = new EventTarget();
  let ready = false;
  Object.assign(engine, { getVoices: () => ready ? voices : [],
    addEventListener: events.addEventListener.bind(events), removeEventListener: events.removeEventListener.bind(events) });
  render(<RecapAudio text="From the book" lang="en" />);
  tap("Listen");
  tap("Stop");
  act(() => { ready = true; events.dispatchEvent(new Event("voiceschanged")); });
  expect(engine.speak).not.toHaveBeenCalled();
  ready = false;
  tap("Listen");
  act(() => { ready = true; events.dispatchEvent(new Event("voiceschanged")); events.dispatchEvent(new Event("voiceschanged")); });
  expect(engine.speak).toHaveBeenCalledTimes(1);
});
