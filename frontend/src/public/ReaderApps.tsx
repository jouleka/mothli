import { GOOGLE_PLAY, APPS_PATH, APP_STORE } from "./platforms";

const screenSizes = "(max-width: 760px) min(40vw, 158px), min(18vw, 207px)";

/** Shared by the welcome page and the static download guide, which also works when signed in. */
export function ReaderApps({ title, intro, guide = false }: { title: string; intro: string; guide?: boolean }) {
  const Heading = guide ? "h1" : "h2";
  return (
    <section className="reader-apps" id="apps" aria-labelledby="apps-title">
      <div className="ra-copy">
        <p className="ra-kicker">Mothli for iPhone, iPad &amp; Android</p>
        <Heading id="apps-title">{title}</Heading>
        <p className="ra-intro">{intro}</p>
        <div className="ra-download">
          <a href={APP_STORE} className="ra-store">
            <img className="ra-scan" width="88" height="88" src="/apps/ios-qr.png" loading="lazy" alt="" />
            <img className="ra-badge" width="168" height="56" src="/apps/app-store.svg" alt="Download Mothli on the App Store" />
          </a>
          <a href={GOOGLE_PLAY} className="ra-store">
            <img className="ra-scan" width="88" height="88" src="/apps/android-qr.png" loading="lazy" alt="" />
            <span className="ra-play-badge">
              <img width="646" height="250" src="/apps/google-play.png" alt="Get Mothli on Google Play" />
            </span>
          </a>
        </div>
        {!guide && <a className="ra-link" href={APPS_PATH}>How to switch devices <span aria-hidden="true">→</span></a>}
      </div>
      <div className="ra-screens">
        <img width="576" height="1253" src="/apps/lib.webp"
          srcSet="/apps/lib-small.webp 384w, /apps/lib.webp 576w" sizes={screenSizes}
          loading={guide ? "eager" : "lazy"}
          {...(guide ? { fetchpriority: "high" } : {})}
          alt="The Mothli library on iPhone with a selection of free classics" />
        <img width="576" height="1253" src="/apps/detail.webp"
          srcSet="/apps/detail-small.webp 384w, /apps/detail.webp 576w" sizes={screenSizes}
          loading={guide ? "eager" : "lazy"}
          alt="Cast open beside Frankenstein, with a shortcut to Margaret’s last scene" />
      </div>
    </section>
  );
}
