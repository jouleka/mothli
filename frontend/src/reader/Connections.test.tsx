import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { expect, test, vi } from "vitest";
import type { Atlas, EntityId, PencilMark } from "../api";
import { blank, indexAtlas } from "./atlasModel";
import { Connections } from "./Connections";
import { useAtlas } from "./atlasModel";
import type { SceneLookup } from "./LastScene";

const person = (entity_id: EntityId, name: string) =>
  ({ entity_id, name, note: null, aliases: [], type: "character", first_seen: 1 });
const latest: Atlas = {
  max_chapter: 10, as_of_chapter: 10,
  entities: [person(1, "Emma"), person(2, "Frank Churchill"), person(3, "Jane")],
  relationships: [
    { src_entity: 2, dst_entity: 1, label: "visits", rel_type: "social", revealed_at: 3, invalid_at: 8 },
    { src_entity: 2, dst_entity: 1, label: "confides in", shared_event: "Frank explains the letter.", rel_type: "other", revealed_at: 8, invalid_at: null },
  ],
  personal: [{ ...blank(2, 1, 19), note: "Did he hide the letter?" }],
};
const earlier: Atlas = {
  max_chapter: 10, as_of_chapter: 4, entities: [person(1, "Emma"), person(2, "Frank")],
  relationships: [{ ...latest.relationships[0], invalid_at: null }], personal: [],
};
function Page({ scope = "reader", position = scope, load, history }: { scope?: string; position?: string; history?: SceneLookup["history"]; load: NonNullable<SceneLookup["atlas"]> }) {
  const lookup: SceneLookup = {
    scope: position, atlas: load, find: vi.fn(), open: vi.fn(), locate: vi.fn(),
    history: history ?? (async () => ({ chapters: [], next: null, first: null })),
  };
  const current = useAtlas(lookup);
  return <Connections key={scope} current={current} start={1} chapterName={n => "Chapter " + n}
    lookup={lookup} editing={false} exit={vi.fn()} />;
}
const press = (name: string | RegExp) => fireEvent.click(screen.getByRole("button", { name }));
const through = (n: number) => fireEvent.change(screen.getByRole("slider"), { target: { value: n } });

test("scrubbing keeps the pair, drops names, counts, notes and aliases immediately and ignores late responses", async () => {
  let finish!: (a: Atlas) => void;
  const load = vi.fn(async (_signal: AbortSignal, at?: number) => {
    if (at === 6) return new Promise<Atlas>(resolve => { finish = resolve; });
    return at ? earlier : latest;
  });
  render(<Page load={load} />);
  await screen.findByText("2 moments");
  press(/Connection details/);
  expect(screen.getByText(/hide the letter/)).toBeTruthy();
  expect(screen.getByText("Frank explains the letter.")).toBeTruthy();
  through(6);
  expect(screen.queryByText("Frank explains the letter.")).toBeNull();
  expect(document.body.innerHTML).not.toMatch(/Churchill|confides|hide the letter|2 moments/);
  await waitFor(() => expect(load).toHaveBeenCalledTimes(2));
  through(4);
  await screen.findByText("Emma & Frank");
  await act(async () => finish(latest));
  expect(document.body.innerHTML).not.toMatch(/Churchill|confides|hide the letter|2 moments|My take/);
  expect(screen.getByText("visits")).toBeTruthy();
  press("Now");
  expect(screen.getByText("Emma & Frank Churchill")).toBeTruthy();
  press("Explore Frank Churchill");
  press("Back");
  expect(screen.getByText("Emma & Frank Churchill")).toBeTruthy();
});

test("a changed reader clears the map even while the new request is pending", async () => {
  const page = render(<Page load={async () => latest} />);
  await screen.findByText("2 moments");
  press(/Connection details/);
  page.rerender(<Page scope="another" load={() => new Promise(() => {})} />);
  expect(document.body.innerHTML).not.toMatch(/Churchill|hide the letter|2 moments/);
});

test("edits stay personal and reversible even when selected from the other end", async () => {
  const load = vi.fn(async (_s: AbortSignal, _b?: number, edit?: PencilMark) =>
    edit ? { ...latest, personal: [{ ...edit, revision: 20 }] } : latest);
  render(<Page load={load} />);
  await screen.findByText("2 moments");
  press(/Connection details/);
  press("My take");
  fireEvent.click(screen.getByLabelText("Hide this connection"));
  press("Save");
  await screen.findByText("Saved privately");
  expect(load.mock.lastCall?.[2]).toMatchObject({ entity_id: 2, together: 1, revision: 19, hidden: true });
  press("Back");
  expect(screen.queryByText("2 moments")).toBeNull();
  press("Hidden (1)");
  press("Frank Churchill");
  press("Edit or restore");
  press("Delete my edits");
  await screen.findByText("Saved privately");
  expect(load.mock.lastCall?.[2]).toEqual(blank(2, 1, 20));
  expect(screen.getByText("confides in")).toBeTruthy();
});

test("notes and nicknames do not create canonical connections or change printed aliases", () => {
  const world = indexAtlas({ ...latest, personal: [
    { ...blank(1, null), nickname: "Jane" }, { ...blank(1, 3), note: "I suspect…" },
  ] });
  expect(world.searchable(latest.entities[0]).aliases).toEqual(["Jane"]);
  expect(latest.entities[0].aliases).toEqual([]);
  const b = world.neighborhood(3)[0];
  expect(b.mark?.note).toBe("I suspect…");
  expect(b.current).toBeUndefined();
  expect(b.history).toEqual([]);
});

test("a 300-person neighborhood has six branches at a time, plus the list and name search", async () => {
  const others = Array.from({ length: 300 }, (_, i) => person(i + 10, "Visitor " + i));
  const data = { ...latest, entities: [person(1, "Emma"), ...others],
    relationships: others.map(e => ({ ...latest.relationships[1], src_entity: e.entity_id })) };
  render(<Page load={async () => data} />);
  await screen.findByText("1–6 of 300");
  expect(screen.getAllByRole("button", { name: /Connection details/ })).toHaveLength(6);
  press("Next");
  press("List");
  expect(screen.getByText("7–12 of 300")).toBeTruthy();
  press("Find");
  fireEvent.change(screen.getByRole("searchbox"), { target: { value: "Visitor 299" } });
  press(/Visitor 299/);
  expect(screen.getByRole("heading", { name: "Visitor 299" })).toBeTruthy();
});

test("a reflow rechecks access before restoring the same draft and a new reader starts fresh", async () => {
  const page = render(<Page load={async () => latest} />);
  await screen.findByText("2 moments");
  press("My take");
  fireEvent.change(screen.getByLabelText("Nickname"), { target: { value: "My draft" } });
  let finish!: (a: Atlas) => void;
  page.rerender(<Page position="resized" load={() => new Promise(resolve => { finish = resolve; })} />);
  expect(screen.queryByDisplayValue("My draft")).toBeNull();
  await act(async () => finish(latest));
  expect(screen.getByDisplayValue("My draft")).toBeTruthy();
  expect(screen.queryByText("Delete my edits")).toBeNull();
  page.rerender(<Page scope="someone else" load={async () => latest} />);
  await screen.findByText("2 moments");
  press("My take");
  expect(screen.queryByDisplayValue("My draft")).toBeNull();
});

test("a save completing after Back leaves the reader in Find", async () => {
  let finish!: (a: Atlas) => void;
  render(<Page load={async (_, __, edit) => edit ? new Promise(resolve => { finish = resolve; }) : latest} />);
  await screen.findByText("2 moments");
  press("My take");
  press("Save");
  press("Back");
  press("Find");
  await act(async () => finish(latest));
  expect(screen.getByRole("searchbox")).toBeTruthy();
  expect(screen.queryByText("Saved privately")).toBeNull();
});

test("losing the last filtered branch leaves other visible ties reachable", async () => {
  const data = { ...latest, relationships: [...latest.relationships,
    { ...latest.relationships[1], src_entity: 3, rel_type: "family" }] };
  render(<Page load={async (_, __, edit) => edit ? { ...data, personal: [edit] } : data} />);
  await screen.findByText("2 moments");
  fireEvent.change(screen.getByLabelText("Filter connections"), { target: { value: "family" } });
  press(/Connection details/);
  press("My take");
  fireEvent.click(screen.getByLabelText("Hide this connection"));
  press("Save");
  await screen.findByText("Saved privately");
  press("Back");
  expect(screen.getByText("2 moments")).toBeTruthy();
});

test("the visible map, list and screen reader identify both Misters and both Franks", async () => {
  const cast = ["Mr Knightley", "Mr Woodhouse", "Frank Churchill", "Frank Weston"]
    .map((name, i) => person(i + 2, name));
  const data = { ...latest, entities: [person(1, "Emma"), ...cast], personal: [],
    relationships: cast.map((p, i) => ({ ...latest.relationships[1], src_entity: p.entity_id,
      label: ["advises", "father of", "visits", "visits"][i] })) };
  render(<Page load={async () => data} />);
  await screen.findByText("Mr Knightley");
  for (const mode of ["List", "Map"]) {
    for (const [i, p] of cast.entries()) {
      const label = data.relationships[i].label;
      const button = screen.getByRole("button", { name: `Connection details: ${p.name} → ${label} → Emma` });
      expect(button.textContent?.replace(/\s+/g, " ")).toBe(`${p.name} · ${label} · Emma`);
    }
    press(mode);
  }
});

test("a chapter match is presented as nearby names, never as the source of a relationship", async () => {
  const scene = { atom: 8, quote: "Frank passed Emma.", prefix: "", name: "Frank", href: "c8",
    files: [], full_page: false, before: "", after: " passed Emma." };
  render(<Page load={async () => latest} history={async () => ({ first: null, next: null, chapters: [
    { atom: 8, label: "Chapter 8", scenes: [scene], mentions: 1 },
  ] })} />);
  await screen.findByText("2 moments");
  press(/Connection details/);
  await screen.findByText("See nearby names");
  expect(screen.getByText("Nearby names alone don’t establish a relationship.")).toBeTruthy();
  expect(screen.queryByText("Read passage")).toBeNull();
});

test("Escape, which closes the panel, is kept from it only while words are being written", async () => {
  const closes = vi.fn((event: KeyboardEvent) => event.key);
  document.addEventListener("keydown", closes);
  render(<Page load={async () => latest} />);
  await screen.findByText("2 moments");
  press("My take");
  const box = screen.getByLabelText("Note or theory");
  fireEvent.keyDown(box, { key: "Escape" });
  expect(closes).toHaveBeenCalledTimes(1);
  fireEvent.change(box, { target: { value: "I suspect him" } });
  fireEvent.keyDown(box, { key: "Escape" });
  expect(closes).toHaveBeenCalledTimes(1);
  document.removeEventListener("keydown", closes);
});
