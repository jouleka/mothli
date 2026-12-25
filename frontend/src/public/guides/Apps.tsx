import { Part } from "./GuidePage";
import { APPS_PATH, APP_STORE, GOOGLE_PLAY } from "../platforms";
import type { Guide } from "./model";

export const APPS: Guide = {
  path: APPS_PATH,
  section: "guides",
  title: "Take your shelf with you.",
  searchTitle: "Download Mothli for iPhone, iPad & Android | Read on the Web",
  description: "Download Mothli for iPhone, iPad or Android, or read in your browser. Sync your books, reading progress, highlights and notes.",
  lede: "Start a book on your laptop and pick it up on your phone. Sign in with the same account to bring your place, highlights and notes with you.",
  updated: "2026-12-21",
  body: () => (
    <>
      <Part title="On iPhone or iPad">
        <p>Get <a href={APP_STORE}>Mothli on the App Store</a> for iOS or iPadOS 17.4 or later. Sign in, open your shelf and tap the book you were reading. There’s no need to import it again.</p>
        <p>Starting a new book? Open the Library to pick a free classic or import a DRM-free EPUB from Files.</p>
      </Part>
      <Part title="On Android">
        <p>Get <a href={GOOGLE_PLAY}>Mothli on Google Play</a>. Sign in with the same account you use on your other devices, then tap a book on your shelf to pick up where you left off.</p>
        <p>Prefer to read without installing the app? <a href="/">Open Mothli in your browser</a>.</p>
      </Part>
      <Part title="On your computer">
        <p>Open <a href="/">mothli.com</a> on your Mac, Windows PC, Chromebook or Linux computer. You can add a DRM-free EPUB, MOBI, FB2 or AZW3 file here and read it on your phone later.</p>
      </Part>
    </>
  ),
  faq: [
    { question: "Do I need a second plan?", answer: "No. Your plan follows your Mothli account. If you already subscribe, sign in with the account you used to buy it. Manage billing where you subscribed." },
    { question: "What can I do for free?", answer: "Reading, syncing, highlights, bookmarks, notes and Read Aloud are free. New readers can also try Cast and Story so far in the first three chapters of one book. The optional paid plan adds chat and keeps all three going in every book. Daily limits apply. Mothli is for adults 18 and over." },
    { question: "Why is my shelf empty on a new device?", answer: "Check the account you used on your first device. If you signed in with Apple and hid your email address, use the same Apple sign-in again. Connect both devices to the internet so your shelf can sync." },
  ],
  related: ["/guides/read-epub-online", "/guides/free-book-finder", "/guides/get-back-into-a-book"],
};
