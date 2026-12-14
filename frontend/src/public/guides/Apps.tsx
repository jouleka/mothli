import { Part } from "./GuidePage";
import { ANDROID_STATUS, APPS_PATH, APP_STORE } from "../platforms";
import type { Guide } from "./model";

export const APPS: Guide = {
  path: APPS_PATH,
  section: "guides",
  title: "Take your shelf with you.",
  searchTitle: "Mothli App for iPhone & iPad | Read on Android and the Web",
  description: "Download Mothli for iPhone and iPad or read in your browser on Android and desktop. Sync your books, reading progress, highlights and notes.",
  lede: "Start a book on your laptop and pick it up on your phone. Sign in with the same account to bring your place, highlights and notes with you.",
  updated: "2026-12-14",
  body: () => (
    <>
      <Part title="On iPhone or iPad">
        <p>Get <a href={APP_STORE}>Mothli on the App Store</a> for iOS or iPadOS 17.4 or later. Sign in, open your shelf and tap the book you were reading. There’s no need to import it again.</p>
        <p>Starting a new book? Open the Library to pick a free classic or import a DRM-free EPUB from Files.</p>
      </Part>
      <Part title="On Android">
        <p>{ANDROID_STATUS} You can <a href="/">open Mothli in your browser</a> today. For a shortcut, open Chrome’s menu and look for <strong>Install and create shortcut</strong> or <strong>Add to Home screen</strong>.</p>
      </Part>
      <Part title="On your computer">
        <p>Open <a href="/">mothli.com</a> on your Mac, Windows PC, Chromebook or Linux computer. You can add a DRM-free EPUB, MOBI, FB2 or AZW3 file here and read it on your phone later.</p>
      </Part>
    </>
  ),
  faq: [
    { question: "Do I need a second plan?", answer: "No. Your plan follows your Mothli account. If you already subscribe, sign in with the account you used to buy it. Manage billing where you subscribed." },
    { question: "What can I do for free?", answer: "Reading, syncing, highlights, bookmarks, notes and Read Aloud are free. The optional paid plan adds chat, Cast and Story so far. Daily limits apply. Mothli is for adults 18 and over." },
    { question: "Why is my shelf empty on a new device?", answer: "Check the account you used on your first device. If you signed in with Apple and hid your email address, use the same Apple sign-in again. Connect both devices to the internet so your shelf can sync." },
  ],
  related: ["/guides/read-epub-online", "/guides/free-book-finder", "/guides/get-back-into-a-book"],
};
