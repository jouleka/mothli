/** The words of the public pages (ADR 0045 step 8): the terms, the privacy notice, the refunds
 * page and the contact page. Plain, short sentences, true to what the code does; ADR 0045's
 * "Step 8 built" lists every statement that is a legal choice for the owner or a lawyer, and every
 * one that could not be checked against the code. The operator's details come from the server's
 * settings, never from here. */
import { createContext, type ReactNode, useContext } from "react";
import { anchorOf } from "./guides/contents";
import { APP_QUERY, PAGE_PATHS, type PublicPageName } from "./pages";
import type { Operator } from "./site";

export const UPDATED = "25 December 2026";

export const POLAR_LINKS = {
  buyerTerms: "https://polar.sh/legal/checkout-buyer-terms",
  privacy: "https://polar.sh/legal/privacy-policy",
  help: "mailto:support@polar.sh",
} as const;

/** The stores' own pages, for a plan bought in the Mothli app. */
export const STORE_LINKS = {
  appleEula: "https://www.apple.com/legal/internet-services/itunes/dev/stdeula/",
  appleSubscriptions: "https://apps.apple.com/account/subscriptions",
  appleRefund: "https://reportaproblem.apple.com",
  googleSubscriptions: "https://play.google.com/store/account/subscriptions",
  googleRefund: "https://support.google.com/googleplay/answer/15574897",
} as const;

/** True where the pages are drawn as the apps open them (`?app=1`, pages.ts): links between the
 * pages keep the query, the terms say only that the price is shown before paying, and nothing is
 * said of any way to buy the plan but the app's own store. */
export const InApp = createContext(false);

/** The sentence ADR 0044 wrote for these pages, word for word. */
export const SHARED_NOTES =
  "Mothli’s notes on a book’s story (who’s who and what has happened, chapter by chapter) are made once for each exact book file and used for everyone who has that same file, whether they uploaded it or took it from the free library. Each reader is shown them only up to where they have read. Nothing of yours is shared: not your highlights, notes, conversations or reading position, and not your copy of the book. When nobody has the file any more, its notes are deleted 30 days later.";

/** The sentence ADR 0060 wrote for these pages (the passage index), word for word; it follows
 * SHARED_NOTES wherever that is said. */
export const SHARED_INDEX =
  "To find the right pages when you ask Mothli something, Mothli also works out, once for each exact book file, a summary of each passage’s meaning in numbers. It is used for everyone who has that file, and each reader is offered only passages they have read. It holds no text of the book and no list of its words, and it is deleted 30 days after nobody has the file any more.";

/** The plan's daily rhythm (the owner's soft brake, 27 November 2026), in words, never numbers:
 * on the terms and wherever the plan is described. */
export const DAILY_RHYTHM =
  "Mothli keeps a gentle daily rhythm, so on a very busy day it may ask to pick up again tomorrow.";

/** What each page is given: who runs Mothli, and the AI company this server's chat uses
 * (`writer`, a name from the server's settings), or null where the chat is not open here. */
export type PageProps = { operator: Operator; writer?: string | null };

export const CHAT_NOT_OPEN =
  "Mothli’s chat isn’t open on this server yet, so no AI company receives anything from your reading here.";

function Out({ href, children }: { href: string; children: ReactNode }) {
  return <a href={href} rel="noopener noreferrer">{children}</a>;
}

/** A link to another of these pages, which stays as the apps open it when this one is. */
function Page({ name, children }: { name: PublicPageName; children: ReactNode }) {
  const app = useContext(InApp);
  return <a href={app ? `${PAGE_PATHS[name]}?${APP_QUERY}` : PAGE_PATHS[name]}>{children}</a>;
}

/** Where the prices are: the web's front page and checkout on the web; in the apps, which may
 * not point to the web's prices or checkout, only that the price comes before paying. */
export const PRICE_IN_APP = "The price is shown before you pay.";
function WherePrices() {
  return useContext(InApp) ? <>{PRICE_IN_APP}</> : <>The prices are on our <a href="/">front page</a> and in the checkout.</>;
}

function Mail({ operator }: { operator: Operator }) {
  return <a href={`mailto:${operator.contact_email}`}>{operator.contact_email}</a>;
}

function Section({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section className="pp-section">
      <h2 id={anchorOf(title)}>{title}</h2>
      {children}
    </section>
  );
}

/** Each page's headings, in order: its contents, shown beside the words (PublicPage.tsx). The
 * same on the web and in the apps (AppPages.test.tsx). */
export const CONTENTS: Record<PublicPageName, string[]> = {
  terms: [
    "Who runs Mothli",
    "What Mothli is",
    "Your account",
    "Your books",
    "Free reading, and the plan",
    "Paying for the plan",
    "Cancelling",
    "Using Mothli fairly",
    "Mothli’s answers come from AI",
    "Changes",
    "Ending your account",
    "Our responsibility",
    "The law",
    "Contact",
  ],
  privacy: [
    "Who is responsible",
    "What we keep, and why",
    "Who else handles it",
    "What other readers can see",
    "How long we keep it",
    "Your copy, and your choices",
    "Cookies, and what stays on your device",
    "Children",
    "Changes",
  ],
  refunds: [
    "Cancel any time",
    "Asking for a refund",
    "After a refund",
    "Your rights under the law",
    "Something not working?",
  ],
  contact: [
    "Who runs Mothli",
    "Payments and receipts",
  ],
};

export function Terms({ operator }: PageProps) {
  const app = useContext(InApp);
  return (
    <>
      <p className="pp-lede">
        These are the rules for using Mothli. We’ve kept them short and plain. By using Mothli, you
        agree to them.
      </p>
      <Section title="Who runs Mothli">
        <p>
          Mothli is run by {operator.legal_name}, based in {operator.country} (“we” and “us” on this
          page). You can write to us at <Mail operator={operator} />.
        </p>
      </Section>
      <Section title="What Mothli is">
        <p>
          Mothli is a reading app. You read your books in it, and Mothli, a reading companion, talks
          with you about them. Mothli only uses the pages you have read so far, so it is built not to
          tell you what happens next.
        </p>
        <p>
          You can use Mothli on the web and in the Mothli apps for iPhone, iPad and Android. The
          Mothli app for iPhone and iPad is licensed to you under{" "}
          <Out href={STORE_LINKS.appleEula}>Apple’s standard End User License Agreement</Out>, and
          these terms apply to your use of Mothli as well.
        </p>
      </Section>
      <Section title="Your account">
        <p>
          You sign in through a separate sign-in service. We never see your password. Please keep
          your way of signing in safe, and use one account for yourself only.
        </p>
        <p>
          You must be at least 18 years old to use Mothli. This applies to new and existing
          accounts, including the free reader and the paid reading companion. If you’re under
          18, you may not create an account or continue using Mothli.
        </p>
      </Section>
      <Section title="Your books">
        <p>
          You can upload your own books as EPUB files, or add free classics from our free library.
          Only upload books you have the right to use.
        </p>
        <p>
          Your books stay yours. Your copy of a book is kept private to your account, and we never
          give your files to other readers. {SHARED_NOTES} {SHARED_INDEX}
        </p>
        <p>If someone tells us that a file breaks their rights, we may remove it.</p>
      </Section>
      <Section title="Free reading, and the plan">
        <p>
          Reading in Mothli is free: your books, your place in them, your highlights, notes and
          bookmarks, and the free library.
        </p>
        <p>
          Talking with Mothli is the plan: in your books and on your home page, along with who’s
          who and the story so far. The plan is paid every month or every year. <WherePrices />
        </p>
        <p>
          If you’ve never had the plan, you can see who’s who and the story so far free for the
          first three chapters of one book.
        </p>
        <p>
          {DAILY_RHYTHM} The plan also has fair-use limits for each day and each month, so Mothli
          can keep running well for everyone. If you reach one, Mothli takes a rest until the next day or the next month
          and tells you so. Your books stay open the whole time.
        </p>
        <p>
          If you don’t join, you keep reading for free, and your conversations, notes and what Mothli
          remembers stay in your account for when you come back.
        </p>
      </Section>
      <Section title="Paying for the plan">
        {app ? (
          <p>
            It’s one plan: it works wherever you sign in to Mothli. Before you pay, you’re shown its
            price and whether it renews every month or every year.
          </p>
        ) : (
          <>
            <p>
              You can buy the plan on the web, in the Mothli app for iPhone and iPad, or in the Mothli
              app for Android. It’s one plan: wherever you buy it, it works wherever you sign in to
              Mothli. Before you pay, you’re shown its price and whether it renews every month or every
              year.
            </p>
            <p>
              On the web, Polar sells the plan to you on our behalf. When you pay, you buy from Polar, which is the
              seller. <Out href={POLAR_LINKS.buyerTerms}>Polar’s buyer terms</Out> apply to your
              payment, your tax and your receipts. Polar handles your card details, and we never see
              them.
            </p>
          </>
        )}
        <p>
          In the iPhone and iPad app, you buy the plan through the App Store, and Apple bills it to
          your Apple Account. In the Android app, you buy it through Google Play, and Google Play
          bills you. Apple and Google handle your payment details, and we never see them.
        </p>
        <p>Your plan renews by itself at the end of each month or year until you cancel it.</p>
      </Section>
      <Section title="Cancelling">
        <p>
          A plan is changed and cancelled where you bought it.{" "}
          {!app && <>If you bought it on the web, you can cancel it any time in Your account. </>}
          If you bought it in the iPhone or iPad app, cancel it in your{" "}
          <Out href={STORE_LINKS.appleSubscriptions}>App Store subscriptions</Out>. If you bought it
          in the Android app, cancel it in your{" "}
          <Out href={STORE_LINKS.googleSubscriptions}>Google Play subscriptions</Out>. We can’t
          cancel a plan bought from Apple or Google for you.
        </p>
        <p>
          You keep Mothli until the end of the month or year you have paid for, and you won’t be
          charged again. Refunds are explained on our <Page name="refunds">refunds page</Page>.
        </p>
      </Section>
      <Section title="Using Mothli fairly">
        <p>Please don’t:</p>
        <ul>
          <li>upload anything you don’t have the right to use, or anything illegal;</li>
          <li>try to get into anyone else’s account or anything that is theirs;</li>
          <li>overload, probe or break Mothli, or use it with bots or scripts;</li>
          <li>use Mothli to make anything illegal or harmful;</li>
          <li>sell or share your account.</li>
        </ul>
        <p>If you do, we may pause or close your account.</p>
      </Section>
      <Section title="Mothli’s answers come from AI">
        <p>
          Mothli’s replies and notes are written by AI models. They can be wrong, leave things out
          or misread the book. Please don’t rely on them for anything important. The book itself is
          always the one to trust.
        </p>
      </Section>
      <Section title="Changes">
        <p>
          Mothli will change over time: we may add, change or remove things in it. We may also update
          these terms. When we do, we’ll put the new terms on this page with the date they start.
          If you don’t agree with them, you can stop using Mothli and cancel your plan.
        </p>
      </Section>
      <Section title="Ending your account">
        <p>
          You can delete your account any time in Your account. We keep it for 30 days in case you
          change your mind, then erase it, as our <Page name="privacy">privacy page</Page>{" "}
          explains.
        </p>
        {!app && (
          <p>
            If you bought the plan on the web, asking to delete your account stops it from renewing, so you won’t
            be charged again. You keep Mothli until the end of the month or year you have paid for,
            or until your account is erased, whichever comes first. If you come back within the 30
            days, your plan still ends unless you choose “Keep my plan”.
          </p>
        )}
        <p>
          If you bought the plan from Apple or Google, deleting your account doesn’t cancel it: it
          keeps renewing until you cancel it in your App Store or Google Play subscriptions.
        </p>
        <p>We may close an account that breaks these terms.</p>
      </Section>
      <Section title="Our responsibility">
        <p>
          We work hard to keep Mothli running and your things safe, but we can’t promise it will
          always be available or free of mistakes. As far as the law allows, we are not responsible
          for indirect losses, and our total responsibility to you is limited to what you paid for
          the plan in the 12 months before your claim.
        </p>
        <p>Nothing in these terms takes away rights you have by law as a consumer.</p>
      </Section>
      <Section title="The law">
        <p>
          These terms are governed by the law of {operator.country}. If you are a consumer, you also
          keep the protection of the law where you live, and you can bring a claim in your local
          courts.
        </p>
      </Section>
      <Section title="Contact">
        <p>
          Questions about these terms? Write to us at <Mail operator={operator} />.
        </p>
      </Section>
    </>
  );
}

export function Privacy({ operator, writer = null }: PageProps) {
  const app = useContext(InApp);
  return (
    <>
      <p className="pp-lede">
        This page says what Mothli keeps about you, why, who else handles it, and how to take it
        with you or have it erased.
      </p>
      <Section title="Who is responsible">
        <p>
          {operator.legal_name}, based in {operator.country}, runs Mothli and is responsible for
          your data. Write to us at <Mail operator={operator} /> about anything on this page.
        </p>
      </Section>
      <Section title="What we keep, and why">
        <ul>
          <li>
            <strong>Your account.</strong> From the sign-in service, for each way you sign in (with
            Google, with Apple, or with a code sent to your email, where this server offers them):
            your name, your email address, whether that address was checked, and the id it gives
            you. We use them to sign you in and to know which account is yours. We also use your
            email address to connect a new way of signing in to your account when it proves the
            same address, to email you a notice when a way of signing in is added to your account,
            and, if you ask us to delete or keep your account when you can’t sign in, to email you
            a code that shows the request is yours. Of that code we keep only a scrambled
            fingerprint, and of the addresses it went to, for 72 hours.
          </li>
          <li>
            <strong>Keeping your sign-in safe.</strong> When you signed in, and a scrambled
            fingerprint of your browser and of the network you connect from, which can’t be turned
            back into either. We also keep a short record of what happened in your account and when
            (signing in and out, adding or removing a book, bringing in or forgetting your reading
            history, taking a copy of your data, asking to delete it), with nothing you wrote in it.
          </li>
          <li>
            <strong>Your books.</strong> The files you upload, stored encrypted, and their text,
            kept in our database so you can search your books. The free classics you add. Where
            you are in each book, and how much of it you have read.
          </li>
          <li>
            <strong>What you make while reading.</strong> Your highlights, notes and bookmarks, and
            how you like the page to look.
          </li>
          <li>
            <strong>Your reading history from other apps</strong>, if you bring it in from a file
            you exported (from Goodreads, StoryGraph, Kindle, Readwise, Libby or a list of your
            own): each book’s title, author and ISBN; whether you have read it, are reading it, want
            to read it or set it aside; your rating; when you added it and finished it; your review;
            your highlights and notes, with where they are and when you made them; and which app
            each came from. We keep only these. The file itself isn’t kept: we read it once, keep
            what’s listed here, and let it go. A reading list can say a lot about you, such as your
            beliefs or your health, so we use yours only to give you Mothli, and nobody else sees it.
          </li>
          <li>
            <strong>Your conversations with Mothli</strong>, in your books and on your home page.
          </li>
          <li>
            <strong>What Mothli remembers about you</strong>: small things you have told it in
            conversation. You can see them, and forget any of them, in Your account.
          </li>
          <li>
            <strong>Mothli’s notes on the chapters you have finished</strong>, made for you.
          </li>
          <li>
            <strong>Your plan.</strong>{" "}
            {app ? <>Any gift of Mothli. </> : (
              <>
                Any gift of Mothli, and your plan’s status and dates as Polar reports them, with
                Polar’s ids for your plan and for you as its customer.{" "}
              </>
            )}
            If you buy the plan in the Mothli app, your purchase and your plan’s status as Apple or
            Google reports them: the ids of the purchase and of the plan bought, its dates, and
            whether it will renew. We keep the store’s reference for your purchase to confirm your
            plan and its renewals. We never see or keep your card details.
          </li>
          <li>
            <strong>What Mothli’s replies cost us</strong>, so we can keep spending within limits.
            It is never shown to anyone.
          </li>
        </ul>
        <p>
          We keep all of this to give you the app you signed up for, and for no other reason. We
          don’t sell it, and we don’t use it for advertising.
        </p>
      </Section>
      <Section title="Who else handles it">
        <ul>
          <li>
            <strong>The sign-in service</strong> signs you in, and tells us your name and email
            address.
          </li>
          <li>
            <strong>Apple</strong>, if you sign in with Apple. Apple tells the sign-in service your
            name and your email address, or an address of Apple’s that forwards to yours if you
            choose to hide it.
          </li>
          <li>
            <strong>Resend</strong>, our email provider. If you sign in with a code sent to your
            email, it sends you the code; if a way of signing in is added to your account, it
            sends you our notice; if you ask us to delete or keep your account when you can’t
            sign in, it sends you the code that confirms it. It handles your email address to do
            so, and keeps the messages it sends for 30 days.
          </li>
          {writer ? (
            <li>
              <strong>{writer}</strong>, whose AI model writes Mothli’s replies and notes, and{" "}
              <strong>TypeSafe</strong>, which checks every sentence Mothli writes against what you
              have read before you see it. To answer you, both receive passages from pages you have
              read, your question, recent messages of your conversation, Mothli’s notes on the book
              up to where you are, and, on your home page, the books on your shelf and where you are
              in each, what Mothli remembers about you, and the books you’ve brought in from other
              apps that aren’t on your shelf: each one’s title and author, whether and when you
              finished it, and your rating. To make notes on a book, they receive the text of its
              chapters as readers reach them. They never receive your name, your email address, your
              book files or the files you bring in, or the reviews, highlights and notes from your
              other apps.
            </li>
          ) : (
            <li>{CHAT_NOT_OPEN}</li>
          )}
          {!app && (
            <li>
              <strong>Polar</strong>, when you join the plan. You buy the plan from Polar, and
              Polar collects what it needs for the payment (such as your email address, your country
              and your card) under{" "}
              <Out href={POLAR_LINKS.privacy}>Polar’s privacy policy</Out>. We give Polar your
              account ID and a checkout reference so we can match your payment to your account. Polar tells us your plan’s status and dates.
              Polar’s checkout opens from Polar’s own site, and may use cookies of its own there.
            </li>
          )}
          <li>
            <strong>Apple or Google</strong>, when you buy the plan in the Mothli app. Apple (through
            your Apple Account) or Google Play takes the payment, under its own privacy policy, and
            we never see your card. With each purchase, the app gives Apple or Google a random code
            that ties it to your Mothli account; it isn’t your account’s id, your name or your email
            address. They tell us about your purchase and your plan: the ids of the purchase and of
            the plan bought, its dates, and whether it will renew.
          </li>
          <li>
            <strong>Where Mothli runs.</strong> Our server, which we rent, holds the database and
            your book files. <strong>Cloudflare</strong> carries every connection to Mothli (so it
            sees the address you connect from) and stores our nightly backups. The backups are
            encrypted before they leave our server, with a key only we hold.
          </li>
        </ul>
        <p>
          Some of these companies may handle your data outside your country, including in the
          United States.
        </p>
      </Section>
      <Section title="What other readers can see">
        <p>
          Nothing of yours. Other readers never see your books, your place, your reading history,
          your questions or your conversations. {SHARED_NOTES} {SHARED_INDEX}
        </p>
      </Section>
      <Section title="How long we keep it">
        <p>
          As long as you have your account. When you delete it, you’re signed out everywhere at
          once, and we keep everything for 30 days in case you change your mind (signing in again
          lets you keep it). After that we erase your books and everything that is yours. What’s
          left is your account’s bare number, with no name and no email, and the few lines of that
          record about the account itself, such as when you asked for it to be erased and when it
          was.
        </p>
        <p>
          Each nightly backup is kept for two weeks. So your data stays in backups made before it
          was erased for up to two weeks after that, and then it’s gone from them too.
        </p>
        {!app && (
          <p>
            If you bought the plan on the web, deleting your account stops it from renewing. After the
            30 days we erase your plan’s details with everything else. Polar is the seller of the
            plan on the web, so it keeps its own records of your purchases and payments, even after
            we erase your account. We don’t ask Polar to delete them.
          </p>
        )}
        <p>
          If you bought the plan in the Mothli app, deleting your account doesn’t stop it from
          renewing. A plan from Apple or Google keeps renewing until you cancel it in your App Store
          or Google Play subscriptions. After the 30 days we erase your plan’s details with
          everything else. Apple and Google keep their own records of your purchases.
        </p>
      </Section>
      <Section title="Your copy, and your choices">
        <ul>
          <li>
            <strong>Take a copy of your data</strong> in Your account: one file with your name,
            email address and when you joined; the books on your shelf and where you are in each;
            your highlights, notes and bookmarks; your reading history from other apps, with its
            reviews, highlights and notes; your conversations with Mothli; Mothli’s notes on
            the chapters you finished, and who you have met and the story so far, up to where you
            are; how you like the page to look; what Mothli remembers about you; and your plan (any
            gift, and your plan’s status and dates). The books themselves
            aren’t in it: open a book, press Notebook, and choose “Download the book”.
          </li>
          <li>
            <strong>Forget things</strong>: clear a conversation, forget anything Mothli remembers,
            or forget your reading history from other apps, one book or all of it, whenever you
            like. Forgetting your history doesn’t change conversations you’ve already had; clear
            those too if you want them gone.
          </li>
          <li>
            <strong>Delete your account</strong> in Your account, as above.
          </li>
        </ul>
        <p>
          You may also have rights under the law where you live, such as asking us what we hold
          about you, or asking us to correct it, erase it or stop using it. Write to{" "}
          <Mail operator={operator} /> and we’ll help.
        </p>
      </Section>
      <Section title="Cookies, and what stays on your device">
        <p>
          For your account, Mothli sets only cookies needed for signing in: one keeps you signed
          in, one protects your requests from other websites, and the others are used only while
          you sign in, for at most 15 minutes. There are no advertising cookies.
        </p>
        <p>
          On this website, while you aren’t signed in, we count visits with our own statistics,
          which run on Cloudflare. They set two cookies: one is kept for a year after your last
          visit, so a returning visitor is counted once, and one for 30 minutes after your last
          page, for a single visit. They record the pages you open and for how long, the outside
          links you follow, the page that sent you and any campaign tags in the link you followed,
          your browser, operating system and kind of device, and your approximate location
          (country, region, city and a map position rounded to about a kilometre), worked out from
          the address you connect from; the address itself isn’t saved in the statistics. A browser
          that sends Do Not Track or Global Privacy Control isn’t counted. Once you’re signed in,
          and in the Mothli apps, nothing is counted this way: the statistics never see your
          account, your books or your reading.
        </p>
        <p>
          Your browser also keeps a few things on your device for Mothli, such as light or dark,
          how you like your books to look, and copies of the books you save for reading offline.
          Signing out clears the offline books.
        </p>
      </Section>
      <Section title="Children">
        <p>
          Mothli is for adults aged 18 and over. If you believe someone under 18 is using
          Mothli, please contact us at <Mail operator={operator} />.
        </p>
      </Section>
      <Section title="Changes">
        <p>If we change this page, we’ll put the new version here with the date it starts.</p>
      </Section>
    </>
  );
}

export function Refunds({ operator }: PageProps) {
  const app = useContext(InApp);
  return (
    <>
      {app ? (
        <p className="pp-lede">
          A plan bought in the Mothli app is paid through the App Store or Google Play. So refunds
          go through Apple or Google Play. Here’s how it works.
        </p>
      ) : (
        <p className="pp-lede">
          On the web, Polar handles payments for Mothli and sells the plan on our behalf. So refunds
          are handled by Polar, under Polar’s own terms. For a plan bought in the Mothli app,
          refunds go through Apple or Google Play. Here’s how it works.
        </p>
      )}
      <Section title="Cancel any time">
        <p>
          {app ? (
            <>
              You can cancel your plan whenever you like, in your App Store or Google Play
              subscriptions.
            </>
          ) : (
            <>
              You can cancel your plan whenever you like: in Your account if you bought it on the web, or
              in your App Store or Google Play subscriptions if you bought it in the app.
            </>
          )}{" "}
          You keep Mothli until the end of the month or year you have paid for, and you won’t be
          charged again. Reading in Mothli stays free either way.
        </p>
      </Section>
      <Section title="Asking for a refund">
        {!app && (
          <p>
            For a plan bought on the web, refunds are decided by Polar, under{" "}
            <Out href={POLAR_LINKS.buyerTerms}>Polar’s buyer terms</Out>. To ask for one, use the contact address on your receipt or email{" "}
            <Out href={POLAR_LINKS.help}>support@polar.sh</Out>.
          </p>
        )}
        <p>
          For a plan bought in the iPhone or iPad app, refunds are decided by Apple. To ask for one,
          go to <Out href={STORE_LINKS.appleRefund}>reportaproblem.apple.com</Out>.
        </p>
        <p>
          For a plan bought in the Android app, Google Play decides refunds in the first 48 hours
          after a payment. To ask for one, use{" "}
          <Out href={STORE_LINKS.googleRefund}>Google Play’s refund request</Out>. After 48 hours,
          write to us at <Mail operator={operator} /> and we decide.
        </p>
      </Section>
      <Section title="After a refund">
        <p>
          When a payment for your plan is refunded in full, the plan it paid for ends, and Mothli
          takes a rest until you join again. Your books, your place in them and your highlights
          stay, free.
        </p>
      </Section>
      <Section title="Your rights under the law">
        <p>
          Where the law gives you a right to cancel a purchase and be refunded, such as the right of
          withdrawal for buyers in the European Union and the United Kingdom,{" "}
          {app ? (
            <>Apple’s or Google’s terms explain how it applies to you and how to use it.</>
          ) : (
            <>
              Polar’s terms explain how it applies to you and how to use it. For a plan bought in
              the app, Apple’s or Google’s terms do.
            </>
          )}
        </p>
      </Section>
      <Section title="Something not working?">
        <p>
          If Mothli isn’t working as it should, please tell us at <Mail operator={operator} />. We’d
          love the chance to fix it.
        </p>
      </Section>
    </>
  );
}

export function Contact({ operator }: PageProps) {
  const app = useContext(InApp);
  return (
    <>
      <p className="pp-lede">
        Write to us at <Mail operator={operator} />. We read every message, and we’ll answer as soon
        as we can.
      </p>
      <Section title="Who runs Mothli">
        <p>
          {operator.legal_name}, based in {operator.country}.
        </p>
      </Section>
      <Section title="Payments and receipts">
        {!app && (
          <p>
            Polar sells the plan on our behalf. For a receipt, a payment or a refund, Polar can also
            help you directly at <Out href={POLAR_LINKS.help}>support@polar.sh</Out>.
          </p>
        )}
        <p>
          If you bought the plan in the Mothli app, your receipt comes from Apple or Google, and they
          help with its payments. Our <Page name="refunds">refunds page</Page> explains who decides
          a refund and how to ask for one.
        </p>
      </Section>
    </>
  );
}
