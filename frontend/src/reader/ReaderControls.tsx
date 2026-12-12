import { useState } from "react";
import { Icon } from "../ui/Icon";
import { Button } from "../ui/Button";
import { useReaderPopover } from "../ui/useReaderPopover";
import "./reading-tools-redesign.css";
import type {
  PreferenceSaveStatus,
  ReaderPreferences,
} from "./readerPreferences";

type Choice = { value: string; label: string };
type PreferenceKey = Exclude<keyof ReaderPreferences, "preference_version">;
const GROUPS: Array<{ key: PreferenceKey; label: string; choices: Choice[] }> =
  [
    {
      key: "font_size",
      label: "Text size",
      choices: [
        { value: "small", label: "Small" },
        { value: "book", label: "Book" },
        { value: "large", label: "Large" },
        { value: "x-large", label: "Extra large" },
      ],
    },
    {
      key: "line_height",
      label: "Line spacing",
      choices: [
        { value: "compact", label: "Compact" },
        { value: "comfortable", label: "Comfortable" },
        { value: "relaxed", label: "Relaxed" },
      ],
    },
    {
      key: "measure",
      label: "Line length",
      choices: [
        { value: "narrow", label: "Narrow" },
        { value: "balanced", label: "Balanced" },
        { value: "wide", label: "Wide" },
      ],
    },
    {
      key: "theme",
      label: "Theme",
      choices: [
        { value: "paper", label: "Paper" },
        { value: "sepia", label: "Sepia" },
        { value: "night", label: "Night" },
        { value: "system", label: "System" },
      ],
    },
    {
      key: "margins",
      label: "Margins",
      choices: [
        { value: "compact", label: "Compact" },
        { value: "balanced", label: "Balanced" },
        { value: "generous", label: "Generous" },
      ],
    },
    {
      key: "typeface",
      label: "Typeface",
      choices: [
        { value: "publisher", label: "Publisher" },
        { value: "serif", label: "Serif" },
        { value: "sans", label: "Sans serif" },
      ],
    },
  ];

export function ReaderControls({
  preferences,
  onChange,
  status,
  nameTaps,
  onNameTapsChange,
  onStartOver,
}: {
  preferences: ReaderPreferences;
  onChange: (preferences: ReaderPreferences) => void;
  status: PreferenceSaveStatus;
  /** Whether names Mothli knows are underlined and tappable. Kept per device, not synced. */
  nameTaps?: boolean;
  onStartOver?: () => void;
  onNameTapsChange?: (on: boolean) => void;
}) {
  const { open, closing, id, triggerRef, panelRef, toggle, close } =
    useReaderPopover();
  const [customizing, setCustomizing] = useState(false);
  const statusLabel =
    status === "error"
      ? "appearance not synced"
      : status === "saved"
        ? "appearance saved"
        : "saving appearance";
  const renderGroup = (group: (typeof GROUPS)[number]) => (
    <fieldset
      key={group.key}
      className={`appearance-group appearance-group--${group.key}`}
    >
      <legend>{group.label}</legend>
      <div className="preset-row">
        {group.choices.map((choice) => (
          <label key={choice.value}>
            <input
              type="radio"
              name={`${id}-${group.key}`}
              value={choice.value}
              checked={preferences[group.key] === choice.value}
              onChange={() =>
                onChange({ ...preferences, [group.key]: choice.value })
              }
            />
            <span data-preset={choice.value}>
              {group.key === "theme" && (
                <span className="appearance-theme-sample" aria-hidden="true">
                  Aa
                </span>
              )}
              {choice.label}
            </span>
          </label>
        ))}
      </div>
    </fieldset>
  );

  return (
    <div className="reader-controls">
      <button
        ref={triggerRef}
        type="button"
        className="plain reader-tool appearance-trigger mr-aa"
        title="Reading appearance"
        aria-label="reading appearance"
        aria-expanded={open && !closing}
        aria-controls={id}
        onClick={toggle}
      >
        <span aria-hidden="true">Aa</span>
      </button>
      {open && (
        <section
          id={id}
          className="reader-popover appearance-panel"
          data-closing={closing || undefined}
          aria-hidden={closing || undefined}
          role="region"
          aria-label="Reading appearance"
          tabIndex={-1}
          ref={panelRef}
        >
          <div className="reader-panel-heading appearance-heading">
            <h2>Reading appearance</h2>
            <Button
              variant="ghost"
              className="icon-button"
              aria-label="Close reading appearance"
              onClick={() => close()}
            >
              <Icon name="close" />
            </Button>
          </div>
          <div className="appearance-preview" aria-hidden="true"
            data-preview-theme={preferences.theme}
            data-preview-size={preferences.font_size}
            data-preview-spacing={preferences.line_height}
            data-preview-typeface={preferences.typeface}
            data-preview-margins={preferences.margins}
            data-preview-measure={preferences.measure}>
            <p>A moth settled on the edge of the page.</p>
          </div>
          <div className="appearance-groups appearance-essentials">
            {renderGroup(GROUPS.find((group) => group.key === "theme")!)}
            {renderGroup(GROUPS.find((group) => group.key === "font_size")!)}
            {onNameTapsChange && (
              <fieldset className="appearance-group appearance-group--names">
                <legend>Names in the text</legend>
                <div className="preset-row">
                  {(
                    [
                      [true, "Tappable"],
                      [false, "Plain"],
                    ] as const
                  ).map(([value, label]) => (
                    <label key={label}>
                      <input
                        type="radio"
                        name={`${id}-names`}
                        checked={(nameTaps ?? true) === value}
                        onChange={() => onNameTapsChange(value)}
                      />
                      <span>{label}</span>
                    </label>
                  ))}
                </div>
              </fieldset>
            )}
          </div>
          <div className="appearance-customize">
            <button
              type="button"
              className="appearance-customize-toggle"
              aria-expanded={customizing}
              aria-controls={`${id}-customize`}
              onClick={() => setCustomizing((value) => !value)}
            >
              <span><strong>Customize</strong><small>Font, spacing &amp; layout</small></span>
              <Icon name="chevronDown" size={16} />
            </button>
            <div id={`${id}-customize`} className="appearance-groups appearance-advanced" hidden={!customizing}>
              {GROUPS.filter((group) => group.key !== "theme" && group.key !== "font_size").map(renderGroup)}
            </div>
          </div>
          {onStartOver && (
            <button type="button" className="plain reader-reset" onClick={onStartOver}>
              <Icon name="refresh" size={16} /> Start over
            </button>
          )}
          <p
            className={`preference-status ${status}`}
            role="status"
            aria-live="polite"
          >
            {statusLabel}
          </p>
        </section>
      )}
    </div>
  );
}
