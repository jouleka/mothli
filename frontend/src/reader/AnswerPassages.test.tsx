import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, expect, test, vi } from "vitest";
import { api, ApiError, type CharacterScene } from "../api";
import { mergeWithServer, storedExchanges } from "../companion/bookChat";
import { checkedSavedReply, replyOutOfBounds } from "../companion/checks";
import type { AnswerPassage, BookTurn } from "../companion/wire";
import { AnswerPassages } from "./AnswerPassages";

const ref: AnswerPassage = {
  id: "a".repeat(32), book_id: "one", book_title: "First volume", atom: 2, chapter_label: "Chapter 2",
  claim: "She kept the key.", kind: "direct",
};
const second = { ...ref, book_id: "two", book_title: "Another book", id: "b".repeat(32),
  kind: "interpretation" as const, claim: "Perhaps he was afraid." };
const scene: CharacterScene = {
  atom: 2, href: "two.xhtml", files: [], full_page: false,
  name: "She put the key away.", prefix: "Day. ", quote: "Day. She put the key away. Then",
  before: "Long before that day. ", after: " Then she went home.",
};
const turn: BookTurn = { role: "assistant", content: ref.claim, passages: [ref], atom: 3 };
const button = (name: string) => screen.getByRole("button", { name });
const click = (name: string) => fireEvent.click(button(name));
afterEach(() => vi.restoreAllMocks());

test("a claim only opens at a fresh source, Escape returns focus and the full scene is rechecked", async () => {
  const fetch = vi.spyOn(api, "answerPassage").mockResolvedValue({ scene });
  const open = vi.fn();
  const locate = vi.fn(async () => ({ scene, label: "Ignored", cfi: "range" }));
  const lookup = { scope: "place", open, locate, find: vi.fn(), onRevoked: vi.fn() };
  render(<AnswerPassages passages={[ref]} body={ref.claim} bookId="one" lookup={lookup} />);
  expect(fetch).not.toHaveBeenCalled();
  click("Show passage");
  await screen.findByText(scene.name);
  expect(screen.queryByText(/Long before/)).toBeNull();
  expect(button("Hide passage").getAttribute("aria-expanded")).toBe("true");
  click("Open scene");
  await waitFor(() => expect(open).toHaveBeenCalledWith({ scene, cfi: "range", label: "Chapter 2", fromAnswer: true }));
  expect(fetch).toHaveBeenCalledTimes(2);
  expect(fetch).toHaveBeenLastCalledWith("one", ref.id, false, expect.anything());
  fireEvent.keyDown(button("Open scene"), { key: "Escape" });
  expect(document.activeElement).toBe(button("Show passage"));
  expect(screen.queryByText(scene.name)).toBeNull();
  fetch.mockRejectedValueOnce(new ApiError("missing", 404));
  click("Show passage");
  await screen.findByText(/isn’t available/);
  expect(lookup.onRevoked).toHaveBeenCalledOnce();
  expect(screen.queryByText("Chapter 2")).toBeNull();
  click("Retry");
  await screen.findByText(scene.name);
  act(() => { window.dispatchEvent(new Event("offline")); });
  expect(screen.queryByText(scene.name)).toBeNull();
});

test("switching volumes drops late text, shows the actual claim and hides metadata until resolved", async () => {
  let finish!: (value: {scene: CharacterScene}) => void;
  const fetch = vi.spyOn(api, "answerPassage").mockImplementationOnce(() => new Promise(r => { finish = r; }))
    .mockResolvedValueOnce({ scene: { ...scene, name: "He shivered.", quote: "Day. He shivered." } });
  render(<AnswerPassages passages={[ref, second]} body={ref.claim + " " + second.claim} />);
  click("2 moments");
  screen.getByText("Moment 1 of 2");
  expect(screen.queryByText(/First volume/)).toBeNull();
  click("Next moment");
  screen.getByText("Moment 2 of 2");
  await screen.findByText("He shivered.");
  expect(fetch.mock.calls[0][3].aborted).toBe(true);
  expect(fetch).toHaveBeenLastCalledWith("two", second.id, true, expect.anything());
  await act(async () => finish({scene}));
  expect(screen.queryByText(scene.name)).toBeNull();
  screen.getByText("Another book · Chapter 2");
  screen.getByText(/My reading/);
  screen.getByText(/Perhaps he was afraid/);
  fetch.mockResolvedValueOnce({ scene });
  click("Previous moment");
  expect(screen.queryByText("He shivered.")).toBeNull();
  await screen.findByText(scene.name);
  expect(fetch).toHaveBeenLastCalledWith("one", ref.id, true, expect.anything());
});

test("scope replacement cancels pending work; a missing claim, foreign volume or wrong location cannot open", async () => {
  const fetch = vi.spyOn(api, "answerPassage").mockImplementationOnce(() => new Promise(() => {}))
    .mockResolvedValueOnce({scene: {...scene, atom: 3}});
  const view = (scope: string, body = ref.claim, bookId = "one") =>
    <AnswerPassages passages={[ref]} body={body} bookId={bookId} lookup={{ scope, open: vi.fn(), find: vi.fn() }} />;
  const {rerender} = render(view("1"));
  click("Show passage");
  rerender(view("2"));
  expect(fetch.mock.calls[0][3].aborted).toBe(true);
  click("Show passage");
  await screen.findByText(/couldn’t check/);
  expect(screen.queryByText(scene.name)).toBeNull();
  rerender(view("3", "Hi"));
  expect(screen.queryByRole("button")).toBeNull();
  rerender(view("4", ref.claim, "two"));
  expect(screen.queryByRole("button")).toBeNull();
});

test("replay replaces revoked anchors even for matching prose or a just arrived reply", () => {
  const ids = {uuid: () => "exchange"};
  const known = storedExchanges([turn], 3, ids);
  const old = storedExchanges([{ ...turn, passages: undefined }], 3, ids);
  expect(known[0].answer.passages).toEqual([ref]);
  expect(mergeWithServer(old, known, 20)[0].answer.passages).toBeUndefined();
  expect(mergeWithServer([], [{ ...known[0], arrived: 19 }], 20)).toEqual([]);
  expect(replyOutOfBounds(known[0].answer, 3, null, "two")).toBe(true);
  expect(replyOutOfBounds({...known[0].answer, as_of_chapter: 1}, 1, null, "one")).toBe(true);
  const saved = { body: turn.content, passageIds: [ref.id] };
  expect(checkedSavedReply(saved, [turn], "one")?.passages).toEqual([ref]);
  expect(checkedSavedReply(saved, [turn], "two")).toBeNull();
  expect(checkedSavedReply(saved, [turn], "two", (id) => id === "one")?.passages).toEqual([ref]);    // of a volume before it
  expect(checkedSavedReply(saved, [], "one")).toBeNull();
  expect(checkedSavedReply({...saved, body: "different"}, [turn], "one")).toBeNull();
  expect(checkedSavedReply({...saved, passageIds:[ref.id, second.id]}, [turn], "one")).toBeNull();
});

test("on a cover with no text anchor a saved passage can still open and must be rechecked", async () => {
  const fetch = vi.spyOn(api, "answerPassage").mockResolvedValueOnce({scene})
    .mockRejectedValueOnce(new ApiError("missing", 404));
  render(<AnswerPassages passages={[ref]} body={ref.claim} bookId="one" />);
  click("Show passage");
  await screen.findByText(scene.name);
  click("Open scene");
  await screen.findByText(/isn’t available/);
  expect(fetch).toHaveBeenCalledTimes(2);
  expect(screen.queryByText(scene.name)).toBeNull();
});

test("an embedded heading is separate in the preview and unchanged in the source", async () => {
  const name = "VOLUME I CHAPTER I Emma Woodhouse smiled.";
  const chapter = { ...scene, name, quote: name, prefix: "", before: "" };
  vi.spyOn(api, "answerPassage").mockResolvedValue({ scene: chapter });
  render(<AnswerPassages passages={[ref]} body={ref.claim} bookId="one" />);
  click("Show passage");
  const line = await screen.findByText(name);
  expect(line.textContent).toBe("VOLUME I CHAPTER I\n\nEmma Woodhouse smiled.");
  expect(chapter.name).toBe(name);
});
