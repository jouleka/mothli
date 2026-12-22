import "@fontsource/eb-garamond/400.css";
import "@fontsource/eb-garamond/400-italic.css";
import "@fontsource/eb-garamond/500.css";
import "@fontsource-variable/inter/index.css";
import "@fontsource-variable/cormorant-garamond/index.css";
import "@fontsource-variable/cormorant-garamond/wght-italic.css";
import "@fontsource-variable/caveat/index.css";
import "@fontsource-variable/literata/index.css";
import "@fontsource-variable/literata/wght-italic.css";
import "./styles.css";

import React, { Suspense, lazy, useEffect, useState } from "react";
import ReactDOM from "react-dom/client";
import { initializeOfflineSupport, offersChat, offersHistory, type OfflineSession } from "./pwa/offline";
// The signed-in views' styles stay here, where their modules used to be imported, though their code
// now loads later (below): the cascade must keep exactly the order it had, so the theme files at
// the end still win over them. A test checks that every stylesheet those views import is listed.
import "./ui/errand.css";
import "./ui/Moth.css";
import "./ui/MothliMark.css";
import "./library/free-library.css";
import "./shelf/home-chat.css";
import "./shelf/account.css";
import "./ui/mothli-plan.css";
import "./shelf/shelf-redesign.css";
import "./public/public.css";
import "./public/site.css";
import "./public/apps.css";
import "./public/guides/guides.css";
import "./public/landing/landing.css";
import "./history/reading-history.css";
import { routedPublicPage } from "./public/pages";
import { PublicPage, preloadSite } from "./public/PublicPage";
import { arrival } from "./public/landing/arrival";
import "./reader/mothli-conversation.css";
import "./reader/companion.css";
import "./reader/moth-corner.css";
import "./reader/reader.css";
import "./reader/panels.css";
import "./reader/reading-tools-redesign.css";
import "./reader/notebook.css";
import "./reader/name-card.css";
import "./reader/connections.css";
import "./reader/answer-passages.css";
import { SignInGate } from "./shelf/SignIn";
import type { Arrival } from "./ui/firstSession";
import { Icon } from "./ui/Icon";
import { Button } from "./ui/Button";
import { AiRuntimeProvider } from "./ui/AiStatus";
import { setMothliStanding } from "./ui/mothliStanding";
import { setAiConsent } from "./ui/aiConsent";
import "./experience.css";
import "./theme/mothli.css";
import "./theme/bookish.css";
import "./series/series.css";
import "./reader/recap-audio.css";
import "./reader/return-note.css";

// Light or dark, remembered per device; the reader keeps it in sync with its theme preference.
// With nothing remembered the device's own setting decides (public/site.js has usually set it
// already, before the first paint; this repeats it for pages without that script).
try {
  const savedTheme = localStorage.getItem("mothli.theme");
  const deviceDark = window.matchMedia?.("(prefers-color-scheme: dark)").matches ?? false;
  document.documentElement.dataset.theme =
    savedTheme === "dark" || savedTheme === "light" ? savedTheme : deviceDark ? "dark" : "light";
} catch {
  document.documentElement.dataset.theme = "light";
}

// The signed-in views load on their own, after the page: someone reading the front page or a public
// page never downloads the reader, the shelf, the free library or the history. A signed-in reader
// gets them before the first draw (below), so nothing flashes for them either.
const loadReader = () => import("./reader/ReaderPage");
const loadShelf = () => import("./shelf/Shelf");
const loadLibrary = () => import("./library/FreeLibrary");
const loadSeries = () => import("./series/SeriesPage");
const loadHistory = () => import("./history/ReadingHistory");
const ReaderPage = lazy(() => loadReader().then((module) => ({ default: module.ReaderPage })));
const Shelf = lazy(() => loadShelf().then((module) => ({ default: module.Shelf })));
const FreeLibrary = lazy(() => loadLibrary().then((module) => ({ default: module.FreeLibrary })));
const SeriesPage = lazy(() => loadSeries().then((module) => ({ default: module.SeriesPage })));
const ReadingHistory = lazy(() => loadHistory().then((module) => ({ default: module.ReadingHistory })));

/** The views a signed-in reader (or the local app) will draw first: the shelf, or the book or
 * library the address names. Fetched before the first draw, so they arrive with the page. */
function preloadSignedIn(session: OfflineSession | null | undefined): Promise<unknown> {
  if (session === null) return Promise.resolve();
  const search = new URLSearchParams(window.location.search);
  const first = search.get("book") ? loadReader() : search.has("library") ? loadLibrary()
    : search.has("history") ? loadHistory() : search.get("series") ? loadSeries() : loadShelf();
  // Only the web app needs this layer. Keep the public pages and embedded reader independent.
  return Promise.allSettled([first, import("./theme/reading-room.css")]);
}

// Router-less view switch for the shelf, the free library and the reader.
const currentBookId = () =>
  new URLSearchParams(window.location.search).get("book");
const inLibrary = () => new URLSearchParams(window.location.search).has("library");
const currentSeriesId = () => new URLSearchParams(window.location.search).get("series");
const inHistory = () => new URLSearchParams(window.location.search).has("history");

function App({ session }: { session?: OfflineSession | null }) {
  const [bookId, setBookId] = useState<string | null>(currentBookId);
  const [arrive, setArrive] = useState<Arrival>();
  const [browsing, setBrowsing] = useState(inLibrary);
  const [recalling, setRecalling] = useState(inHistory);
  const [seriesId, setSeriesId] = useState(currentSeriesId);
  // Back from a series, the shelf stands where it was left, and says what became of the series.
  const [left, setLeft] = useState<{ top?: number; said?: string }>({});
  useEffect(() => {
    const restoreLocation = () => {
      setBookId(currentBookId());
      setArrive(undefined);
      setBrowsing(inLibrary());
      setRecalling(inHistory());
      setSeriesId(currentSeriesId());
    };
    window.addEventListener("popstate", restoreLocation);
    return () => window.removeEventListener("popstate", restoreLocation);
  }, []);
  const open = (id: string, how?: Arrival) => {
    setLeft({});
    history.pushState(null, "", `/?book=${encodeURIComponent(id)}`);
    setBookId(id);
    setArrive(how);
  };
  const back = () => {
    history.pushState(null, "", "/");
    setBookId(null);
    setBrowsing(false);
    setRecalling(false);
    setSeriesId(null);
  };
  const gather = (id: string) => {
    setLeft({ top: window.scrollY });
    history.pushState(null, "", `/?series=${encodeURIComponent(id)}`);
    setSeriesId(id);
    window.scrollTo(0, 0);
  };
  const recall = () => {
    setLeft({});
    history.pushState(null, "", "/?history=1");
    setRecalling(true);
    window.scrollTo(0, 0);
  };
  const browse = () => {
    setLeft({});
    history.pushState(null, "", "/?library=1");
    setBrowsing(true);
    window.scrollTo(0, 0);
  };
  // Reading history from other apps: local always; hosted only when the server says so (ADR 0059).
  const withHistory = offersHistory(session);
  // key: a book->book transition must fully unmount the old reader (its view/reporter must never
  // route a stale offset into ANOTHER book's permanent bookmark ratchet — pass-2 F4)
  const view = bookId ? (
    <ReaderPage key={bookId} bookId={bookId} onBack={back} hosted={session !== undefined}
      chat={offersChat(session)} arrive={arrive} />
  ) : recalling && withHistory ? (
    <ReadingHistory onBack={back} onOpen={open} hosted={session !== undefined}
      maxUploadBytes={session?.history_max_upload_bytes} />
  ) : browsing ? (
    <FreeLibrary onBack={back} onOpen={open} />
  ) : seriesId ? (
    <SeriesPage key={seriesId} seriesId={seriesId} onBack={back} onOpen={open}
      onDissolved={() => { setLeft({ ...left, said: "Taken apart. Your books are all still here." }); back(); }} />
  ) : (
    <Shelf onOpen={open} onBrowse={browse} onHistory={recall} onSeries={gather} left={left} session={session} />
  );
  return <Suspense fallback={<Opening />}>{view}</Suspense>;
}

/** What shows while a view's code is still on its way: the same as the boot screen. */
function Opening() {
  return (
    <main className="app-boot" aria-busy="true">
      <Icon name="book" size={34} />
      <header>
        <p className="smallcaps">Mothli</p>
        <h1>Your next chapter.</h1>
      </header>
      <p className="quiet" role="status">Opening your reading space…</p>
    </main>
  );
}

type Initialization =
  | { ready: false; failed: boolean }
  | { ready: true; session?: OfflineSession | null };

async function initialize(): Promise<OfflineSession | null | undefined> {
  const session = await initializeOfflineSupport();
  // Where the reader stands with Mothli; every chat, the cast and "Story so far" follow it.
  setMothliStanding(session?.mothli ?? null);
  // Whether Mothli waits for the reader's OK about AI companies (a no given in an app).
  setAiConsent(session?.ai_consent ?? null);
  await preloadSignedIn(session);
  return session;
}

function Boot({ initial }: { initial?: Initialization }) {
  const [initialization, setInitialization] = useState<Initialization>(
    initial ?? { ready: false, failed: false },
  );
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    // Already done before the first draw (a page the server wrote out, below).
    if (initial && attempt === 0) return;
    let active = true;
    setInitialization({ ready: false, failed: false });
    void initialize()
      .then((session) => {
        if (!active) return;
        setInitialization({ ready: true, session });
      })
      .catch(() => {
        if (active) setInitialization({ ready: false, failed: true });
      });
    return () => {
      active = false;
    };
  }, [attempt, initial]);

  // Session resolution establishes the offline owner. Keep book requests behind that boundary,
  // while painting an account-neutral shell immediately on slow connections.
  if (!initialization.ready) {
    return (
      <main className="app-boot" aria-busy={!initialization.failed}>
        <Icon name="book" size={34} />
        <header>
          <p className="smallcaps">Mothli</p>
          <h1>Your next chapter.</h1>
        </header>
        <p className="quiet" role={initialization.failed ? "alert" : "status"}>
          {initialization.failed
            ? "Your reading space could not be opened."
            : "Opening your reading space…"}
        </p>
        {initialization.failed && (
          <Button
            variant="primary"
            onClick={() => setAttempt((value) => value + 1)}
          >
            Try again
          </Button>
        )}
      </main>
    );
  }
  // Hosted: the public pages (ADR 0045 step 8) at their own addresses, signed in or not.
  const page = routedPublicPage(initialization.session, window.location.pathname);
  if (page) {
    return (
      <React.StrictMode>
        <PublicPage page={page} />
      </React.StrictMode>
    );
  }
  return (
    <React.StrictMode>
      <AiRuntimeProvider enabled={initialization.session === undefined}>
        {/* Hosted: the welcome until someone is signed in, and again if a request says they no
            longer are. Local: the app as it is. */}
        <SignInGate session={initialization.session}>
          <App session={initialization.session} />
        </SignInGate>
      </AiRuntimeProvider>
    </React.StrictMode>
  );
}

const container = document.getElementById("root")!;
const root = ReactDOM.createRoot(container);
// An isolated bookmark. Even a signed-in visitor opens the same prepared
// book without initializing a session, offline library, plan or AI runtime.
if (location.pathname === "/" && location.search === "?sample=pride") {
  const SampleReader = lazy(() => import("./public/SampleReader").catch(() => ({
    default: () => <main className="app-boot"><p role="alert">The sample book couldn’t open.</p>
      <a href="/?sample=pride">Try again</a><a href="/">Back to Mothli</a></main>,
  })));
  root.render(<Suspense fallback={<Opening />}><SampleReader /></Suspense>);
} else if (container.firstElementChild) {
  arrival.prerendered = true;
  // A public page the server wrote out to be read without JavaScript (ADR 0045 step 8;
  // public/prerender.tsx). It stays on screen until the app can draw the same page, prices and
  // all, and the app's first draw then replaces it with the same thing: nothing flashes.
  void Promise.all([initialize(), preloadSite(2_500)]).then(
    ([session]) => root.render(<Boot initial={{ ready: true, session }} />),
    () => root.render(<Boot initial={{ ready: false, failed: true }} />),
  );
} else {
  root.render(<Boot />);
}
