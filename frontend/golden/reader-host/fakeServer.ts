/** The golden runner's server, shared by both paths: the web's `ReaderPage` (bundled into the web
 * harness, where it replaces the reader's routes on the `api` object) and the host path's
 * `ReaderSession` (in Node, as its `ReaderApi` port). The same code answers the same calls, and
 * records each as the request `api.ts` would send for it (method, path, body), so the two request
 * lists can be compared line by line (reader-webview.md 7.4 suite 2). No DOM, no Node. */

export type GoldenAtom = { ordinal: number; href: string; title: string; part_label: string; char_len: number };
export type ServerConfig = {
  bookId: string;
  title: string;
  atoms: GoldenAtom[];
  bookmark: number;
  cfi: string | null;
};
type Anchor = { atom: number; quote: string; prefix: string; cfi: string; position_epoch: number };

/** How a failure is thrown on this side: the web's `ApiError`, or a plain error with a status. */
export type Fail = (message: string, status: number) => Error;

export const READER_ROUTES = [
  "manifest", "books", "position", "readerPreferences", "putReaderPreferences", "readerMarks", "createHighlight",
  "createAnnotation", "createBookmark", "deleteReaderMark", "putPosition", "resetPosition", "readFrontier",
  "readMap", "readPage", "readChapters", "readOffer",
] as const;

export class GoldenServer {
  /** Every request, in the order the reader made it, as `METHOD path body`. */
  readonly log: string[] = [];
  private bookmark: number;
  private cfi: string | null;
  private epoch = 0;
  private version = 1;
  private frontier: { id: string; atom: number; offset: number; position_epoch: number; available_chapter: number } | null = null;
  private frontierCount = 0;
  private readonly map: number[];
  private readonly delays = new Map<string, number>();
  private readonly holds = new Map<string, { arrived: boolean; released: Promise<void>; release: () => void }>();

  constructor(private readonly config: ServerConfig, private readonly fail: Fail, private readonly sleep: (ms: number) => Promise<void>) {
    this.bookmark = config.bookmark;
    this.cfi = config.cfi;
    this.map = config.atoms.map((_, index) => (index < config.bookmark ? 1 : 0));
  }

  /** Hold the next answer of a route for `ms` (W0 B3 delays `PUT position` 600 ms). */
  delayNext(route: string, ms: number): void {
    this.delays.set(route, ms);
  }

  /** Hold the next answer of a route until `release()` (a race gated on what the reader sent, not
   * on wall-clock time). `arrived` turns true once the request is in. */
  holdNext(route: string): { readonly arrived: boolean; release(): void } {
    let release!: () => void;
    const released = new Promise<void>((resolve) => { release = resolve; });
    const gate = { arrived: false, released, release };
    this.holds.set(route, gate);
    return { get arrived() { return gate.arrived; }, release: () => gate.release() };
  }

  note(line: string): void {
    this.log.push(line);
  }

  private async answer<T>(route: string, line: string, value: () => T): Promise<T> {
    this.log.push(line);
    const gate = this.holds.get(route);
    if (gate) {
      this.holds.delete(route);
      gate.arrived = true;
      await gate.released;
    }
    const ms = this.delays.get(route);
    if (ms) {
      this.delays.delete(route);
      await this.sleep(ms);
    }
    return value();
  }

  private position() {
    return {
      bookmark: this.bookmark, cfi: this.cfi, position_epoch: this.epoch, position_version: this.version,
      current_chapter: this.bookmark + 1, chapter_progress: 0, ingest_progress: 1, atoms: this.config.atoms.length,
    };
  }

  private nextFrontier(atom: number) {
    this.frontierCount += 1;
    this.frontier = { id: `f${this.frontierCount}`, atom, offset: this.frontierCount, position_epoch: this.epoch, available_chapter: this.bookmark + 1 };
    return this.frontier;
  }

  /** The reader's routes (`ports.ts` `ReaderApi`), each recorded as `api.ts` sends it. */
  routes() {
    const id = this.config.bookId;
    const base = `/api/books/${id}`;
    const body = (value: unknown) => JSON.stringify(value);
    return {
      manifest: () => this.answer("manifest", `GET ${base}/manifest`, () => ({
        book_id: id, atom_set_version: "golden", mode: "file-driven", content_language: "en",
        book_profile: { book_type: "novel" }, atoms: this.config.atoms,
      })),
      books: () => this.answer("books", "GET /api/books", () => [{ book_id: id, title: this.config.title, author: null }]),
      position: () => this.answer("position", `GET ${base}/position`, () => this.position()),
      readerPreferences: () => this.answer("readerPreferences", `GET ${base}/preferences`, () => ({
        font_size: "book", line_height: "comfortable", measure: "balanced", theme: "paper", margins: "balanced",
        typeface: "publisher", preference_version: 1,
      })),
      putReaderPreferences: (_id: string, value: unknown) => this.answer("putReaderPreferences", `PUT ${base}/preferences ${body(value)}`, () => ({ ...(value as object), preference_version: 2 })),
      readerMarks: () => this.answer("readerMarks", `GET ${base}/marks`, () => ({ as_of_chapter: this.bookmark, marks: [] })),
      createHighlight: () => Promise.reject(this.fail("not in these scripts", 404)),
      createAnnotation: () => Promise.reject(this.fail("not in these scripts", 404)),
      createBookmark: () => Promise.reject(this.fail("not in these scripts", 404)),
      deleteReaderMark: () => Promise.reject(this.fail("not in these scripts", 404)),
      putPosition: (_id: string, cfi: string, offset: number, completed: number, epoch: number, baseVersion: number, clientId: string, clientSequence: number) =>
        this.answer("putPosition", `PUT ${base}/position ${body({ cfi, offset, completed_chapter: completed, position_epoch: epoch, base_version: baseVersion, client_id: clientId, client_sequence: clientSequence })}`, () => {
          if (epoch !== this.epoch) throw this.fail("reading position version is ahead of the server; reload before continuing", 409);
          this.version += 1;
          this.bookmark = Math.max(this.bookmark, completed);
          this.cfi = cfi;
          return { ...this.position(), applied: true };
        }),
      resetPosition: (_id: string, epoch: number, fresh = false) => this.answer("resetPosition", `POST ${base}/position/reset ${body({ position_epoch: epoch, ...(fresh ? { fresh: true } : {}) })}`, () => {
        this.epoch += 1; this.version += 1; this.bookmark = 0; this.cfi = null; this.frontier = null;
        return this.position();
      }),
      readFrontier: (_id: string, anchor?: Anchor) => anchor
        ? this.answer("readFrontier", `PUT ${base}/read-frontier ${body(anchor)}`, () => this.nextFrontier(anchor.atom))
        : this.answer("readFrontier", `GET ${base}/read-frontier`, () => {
          if (!this.frontier) throw this.fail("nothing read yet", 404);
          return this.frontier;
        }),
      readMap: () => this.answer("readMap", `GET ${base}/read-map`, () => ({ chapters: this.map.map((read, index) => ({ atom: index + 1, read })) })),
      readPage: (_id: string, start: Anchor, end: Anchor, skimmed = false) =>
        this.answer("readPage", `PUT ${base}/read-page ${body(skimmed ? { start, end, skimmed } : { start, end })}`, () => {
          if (!skimmed) for (const atom of new Set([start.atom, end.atom])) if (this.map[atom - 1] === 0) this.map[atom - 1] = 0.25;
          return { ...this.nextFrontier(end.atom), skipped: null };
        }),
      readChapters: (_id: string, atoms: number[], read: boolean, source = "told") =>
        this.answer("readChapters", `PUT ${base}/read-chapters ${body({ atoms, read, source })}`, () => this.nextFrontier(Math.max(...atoms))),
      readOffer: () => this.answer("readOffer", `GET ${base}/read-offer`, () => ({ offer: null })),
    };
  }
}

/** The device's writer id, the same on both paths (`positionClient.ts` keeps it in the store). */
export const GOLDEN_CLIENT_ID = "00000000-0000-4000-8000-00000000c0de";
export const CLIENT_ID_KEY = "litlet.position.client-id";
