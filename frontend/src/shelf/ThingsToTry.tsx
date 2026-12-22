/** Home's small list for a new reader (ADR 0069): what they can do here, ticked as they do it. An
 * open row leads to where it is done. What shows and when is `thingsToTry`. */
import type { Deed, thingsToTry } from "../companion/firstSession";
import { TRY, TRY_HIDE, TRY_TITLE } from "../companion/lines";
import { Icon } from "../ui/Icon";

export function ThingsToTry({ rows, onTry, onHide }: {
  rows: ReturnType<typeof thingsToTry>;
  onTry: (deed: Deed) => void;
  onHide: () => void;
}) {
  return (
    <section className="ml-try" aria-labelledby="ml-try-title">
      <header>
        <h2 id="ml-try-title">{TRY_TITLE}</h2>
        <span>{rows.filter(({ done }) => done).length} of {rows.length}</span>
        <button type="button" aria-label={`${TRY_HIDE} ${TRY_TITLE}`} onClick={onHide}>{TRY_HIDE}</button>
      </header>
      <ul>
        {rows.map(({ deed, done }) => (
          <li key={deed}>
            {done
              ? <p><span className="ml-try-tick" role="img" aria-label="Done"><Icon name="check" size={14} /></span>{TRY[deed]}</p>
              : <button type="button" onClick={() => onTry(deed)}>
                  <span className="ml-try-tick" aria-hidden="true" />{TRY[deed]}<Icon name="arrowRight" size={18} />
                </button>}
          </li>
        ))}
      </ul>
    </section>
  );
}
